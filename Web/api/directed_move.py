import time

from flask import g
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from flask_security import current_user
import marshmallow as ma
from marshmallow import fields, validate
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from Web.database import db
from Web.models import DirectedMoveRules
from Web.logging_config import get_engine_logger
from .auth_utils import require_session_or_api_key
from .directed_move_common import (
    validate_move_subject,
    enforce_rule_subject_type,
    normalize_rule_sql,
    wrap_rule_sql_for_execution,
    normalize_timeout_ms,
)
from Web.api.schemas import wrap_schema_data


logger = get_engine_logger(__name__)

blp = Blueprint(
    'directed_move', 'directed_move',
    url_prefix='/api/directed-move',
    description='Directed move location resolution (wms/runtime)'
)


class DirectedMoveResolveRequestSchema(ma.Schema):
    search_rule = fields.String(required=True, data_key='searchRule')
    container_id = fields.String(load_default=None, allow_none=True)
    inventory_id = fields.Int(load_default=None, allow_none=True)
    allow_multiple = fields.Boolean(load_default=False, data_key='allowMultiple')
    max_results = fields.Int(load_default=20, data_key='maxResults', validate=validate.Range(min=1, max=200))


class DirectedMoveResolveResponseSchema(ma.Schema):
    search_rule = fields.String(required=True, data_key='searchRule')
    status = fields.String(required=True, validate=validate.OneOf(['MATCHED', 'NO_MATCH']))
    location_id = fields.String(allow_none=True)
    location_ids = fields.List(fields.String(), allow_none=True)
    subject_type = fields.String(required=True, validate=validate.OneOf(['container', 'inventory']))
    subject_id = fields.String(required=True)
    elapsed_ms = fields.Int(required=True)


DirectedMoveResolveEnvelope = wrap_schema_data(DirectedMoveResolveResponseSchema)


class ResolveError(Exception):
    def __init__(self, message: str, error_code: str, http_status: int):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.http_status = http_status


def wrap_data(data):
    return {'data': data}


def _format_execution_error_message(exc: Exception) -> str:
    """
    Return a concise, operator-friendly SQL execution error.
    Prefer DBAPI root cause, strip whitespace, and keep only the first line.
    """
    root = getattr(exc, 'orig', None) or exc
    raw = str(root or '').strip()
    if not raw:
        raw = str(exc or '').strip()
    first_line = raw.splitlines()[0].strip() if raw else ''
    if not first_line:
        return 'Rule execution failed due to an unexpected database error'
    if len(first_line) > 300:
        first_line = first_line[:297].rstrip() + '...'
    return f'Rule execution failed: {first_line}'


def _build_auth_context():
    auth_type = 'unknown'
    user_id = None

    try:
        if hasattr(current_user, 'is_authenticated') and current_user.is_authenticated:
            auth_type = 'session'
            user_id = getattr(current_user, 'id', None)
    except Exception:
        pass

    handset_user = getattr(g, 'handset_user', None)
    if handset_user is not None:
        auth_type = 'handset_token'
        user_id = getattr(handset_user, 'id', user_id)

    api_key_name = getattr(g, 'api_key_name', None)
    if api_key_name:
        auth_type = 'api_key'

    return {
        'auth_type': auth_type,
        'user_id': user_id,
        'api_key_name': api_key_name,
    }


@blp.route('/resolve', methods=['POST'])
class DirectedMoveResolveView(MethodView):

    @require_session_or_api_key
    @blp.arguments(DirectedMoveResolveRequestSchema)
    @blp.response(200, DirectedMoveResolveEnvelope)
    def post(self, req_data):
        """Resolve a proposed destination location for a directed move."""
        search_rule = (req_data.get('search_rule') or '').strip()
        container_id = req_data.get('container_id')
        if isinstance(container_id, str):
            container_id = container_id.strip() or None
        inventory_id = req_data.get('inventory_id')
        allow_multiple = bool(req_data.get('allow_multiple', False))
        max_results = int(req_data.get('max_results', 20))
        execution_limit = max_results if allow_multiple else 1

        sql_query = None
        executed_sql = None
        sql_params = {
            'container_id': container_id,
            'inventory_id': inventory_id,
        }
        result_snapshot = {
            'status': 'ERROR',
            'location_id': None,
            'location_ids': None,
            'error_code': None,
            'message': None,
        }

        error = None
        response_data = None
        start = time.perf_counter()

        try:
            if not search_rule:
                raise ResolveError('searchRule is required', 'INVALID_REQUEST', 422)

            try:
                request_subject_type, request_subject_id = validate_move_subject(container_id, inventory_id)
            except ValueError as e:
                raise ResolveError(str(e), 'INVALID_REQUEST', 422)

            rule = DirectedMoveRules.query.filter_by(code=search_rule).first()
            if not rule:
                raise ResolveError(f"Directed move rule '{search_rule}' not found", 'RULE_NOT_FOUND', 404)

            if not rule.is_active:
                raise ResolveError(f"Directed move rule '{search_rule}' is inactive", 'RULE_INACTIVE', 409)

            try:
                enforce_rule_subject_type(rule.subject_type, request_subject_type)
            except ValueError as e:
                raise ResolveError(str(e), 'SUBJECT_TYPE_MISMATCH', 409)

            try:
                sql_query = normalize_rule_sql(rule.sql_query)
            except ValueError as e:
                raise ResolveError(f'Rule SQL is invalid: {str(e)}', 'INVALID_RULE_SQL', 422)

            try:
                timeout_ms = normalize_timeout_ms(rule.timeout_ms)
            except ValueError as e:
                raise ResolveError(f'Rule timeout is invalid: {str(e)}', 'INVALID_RULE_TIMEOUT', 422)

            # Enforce a per-call statement timeout to avoid runaway user SQL.
            db.session.execute(text(f'SET LOCAL statement_timeout = {timeout_ms}'))

            executed_sql = wrap_rule_sql_for_execution(sql_query, execution_limit)
            result = db.session.execute(text(executed_sql), sql_params)
            columns = list(result.keys())
            rows = result.fetchall()
            result.close()

            if len(rows) == 0:
                status = 'NO_MATCH'
                location_id = None
                location_ids = None
            else:
                if 'location_id' not in columns:
                    raise ResolveError(
                        "Directed move rule must return a 'location_id' column",
                        'INVALID_RESULT_SHAPE',
                        422
                    )

                collected_location_ids = []
                for row in rows:
                    location_value = row._mapping.get('location_id')
                    if location_value is None or not str(location_value).strip():
                        raise ResolveError(
                            "Directed move rule returned an empty 'location_id'",
                            'INVALID_RESULT_SHAPE',
                            422
                        )
                    collected_location_ids.append(str(location_value).strip())

                status = 'MATCHED'
                location_id = collected_location_ids[0]
                location_ids = collected_location_ids if allow_multiple else None

            response_data = {
                'search_rule': search_rule,
                'status': status,
                'location_id': location_id,
                'location_ids': location_ids,
                'subject_type': request_subject_type,
                'subject_id': request_subject_id,
                'elapsed_ms': 0,
            }

            result_snapshot['status'] = status
            result_snapshot['location_id'] = location_id
            result_snapshot['location_ids'] = location_ids

        except ResolveError as e:
            error = e
            result_snapshot['error_code'] = e.error_code
            result_snapshot['message'] = e.message
        except DBAPIError as e:
            # Most DBAPI errors here are user-SQL/runtime shape issues; return
            # a detailed, actionable message instead of a generic 500 page.
            error = ResolveError(
                _format_execution_error_message(e),
                'RULE_SQL_EXECUTION_ERROR',
                422,
            )
            result_snapshot['error_code'] = error.error_code
            result_snapshot['message'] = error.message
            result_snapshot['exception'] = str(e)
        except Exception as e:
            error = ResolveError(
                _format_execution_error_message(e),
                'RESOLVE_EXECUTION_FAILED',
                500,
            )
            result_snapshot['error_code'] = error.error_code
            result_snapshot['message'] = error.message
            result_snapshot['exception'] = str(e)
        finally:
            elapsed_ms = int((time.perf_counter() - start) * 1000)

            if response_data is not None:
                response_data['elapsed_ms'] = elapsed_ms

            logger.info(
                'directed_move.resolve',
                extra={
                    'event_type': 'directed_move.resolve',
                    'search_rule': search_rule,
                    'request': {
                        'searchRule': search_rule,
                        'container_id': container_id,
                        'inventory_id': inventory_id,
                        'allowMultiple': allow_multiple,
                        'maxResults': max_results,
                    },
                    'sql': sql_query,
                    'executed_sql': executed_sql,
                    'sql_params': sql_params,
                    'result': result_snapshot,
                    'elapsed_ms': elapsed_ms,
                    'auth_context': _build_auth_context(),
                },
            )

            # Close any open transaction for this read-only flow.
            try:
                db.session.rollback()
            except Exception:
                pass

        if error:
            abort(error.http_status, message=error.message, error_code=error.error_code)

        return wrap_data(response_data), 200
