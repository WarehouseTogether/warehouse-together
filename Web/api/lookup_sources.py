import time
import re

import marshmallow as ma
from flask import request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from flask_security import current_user, roles_required
from marshmallow import fields, validate
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from werkzeug.exceptions import HTTPException

from Web.api.schemas import PaginationParameters, wrap_schema_data, wrap_schema_list
from Web.database import db
from Web.models import LookupSources
from .auth_utils import require_session_or_api_key
from .sql_rule_common import normalize_rule_sql, normalize_timeout_ms, wrap_rule_sql_for_execution


lookup_sources_engine_blp = Blueprint(
    'lookup_sources_engine',
    'lookup_sources_engine',
    url_prefix='/api/engine/lookup-sources',
    description='Lookup source management (engine/admin)',
)

lookups_blp = Blueprint(
    'lookups',
    'lookups',
    url_prefix='/api/lookups',
    description='Runtime lookup source search and option resolution',
)


class LookupSourcePaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key='filter[active]')
    q = fields.String(data_key='filter[q]')
    sort = fields.String()


class LookupSourceSchema(ma.Schema):
    id = fields.Int(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=200))
    description = fields.String(allow_none=True)
    sql_query = fields.String(required=True)
    is_active = fields.Boolean(load_default=True)
    min_term_length = fields.Int(load_default=0, validate=validate.Range(min=0))
    default_limit = fields.Int(load_default=20, validate=validate.Range(min=1, max=1000))
    max_limit = fields.Int(load_default=100, validate=validate.Range(min=1, max=1000))
    timeout_ms = fields.Int(load_default=1500, validate=validate.Range(min=100, max=10000))
    created_at = fields.String(dump_only=True)
    updated_at = fields.String(dump_only=True)


class LookupSourceUpdateSchema(ma.Schema):
    description = fields.String(allow_none=True)
    sql_query = fields.String()
    is_active = fields.Boolean()
    min_term_length = fields.Int(validate=validate.Range(min=0))
    default_limit = fields.Int(validate=validate.Range(min=1, max=1000))
    max_limit = fields.Int(validate=validate.Range(min=1, max=1000))
    timeout_ms = fields.Int(validate=validate.Range(min=100, max=10000))

    class Meta:
        unknown = ma.EXCLUDE


class LookupSourcePreviewSchema(ma.Schema):
    term = fields.String(load_default='')
    value = fields.Raw(load_default=None, allow_none=True)
    limit = fields.Int(load_default=None, allow_none=True, validate=validate.Range(min=1, max=1000))
    params = fields.Dict(keys=fields.String(), values=fields.Raw(), load_default=dict)


class LookupItemSchema(ma.Schema):
    id = fields.Raw(required=True)
    name = fields.String(required=True)


class LookupOptionsResponseSchema(ma.Schema):
    options = fields.List(fields.Dict(keys=fields.String(), values=fields.Raw()), required=True)
    count = fields.Int(required=True)


class LookupSourcePreviewResponseSchema(ma.Schema):
    code = fields.String(required=True)
    items = fields.List(fields.Nested(LookupItemSchema), required=True)
    elapsed_ms = fields.Int(required=True)


LookupSourceEnvelope = wrap_schema_data(LookupSourceSchema)
LookupSourceListEnvelope = wrap_schema_list(LookupSourceSchema)
LookupSourcePreviewEnvelope = wrap_schema_data(LookupSourcePreviewResponseSchema)

_PARAM_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_RESERVED_SQL_PARAMS = {'term', 'term_prefix', 'term_like', 'value', 'limit'}


def wrap_data(data):
    return {'data': data}


def wrap_list(data, meta):
    return {'data': data, 'meta': meta}


def _normalize_code(value):
    code = (value or '').strip()
    if not code:
        raise ValueError('code is required')
    return code


def _normalize_limit(raw_limit, source: LookupSources) -> int:
    default_limit = int(source.default_limit or 20)
    max_limit = int(source.max_limit or 100)
    try:
        requested = int(raw_limit) if raw_limit is not None else default_limit
    except (TypeError, ValueError):
        requested = default_limit
    if requested < 1:
        requested = default_limit
    return min(requested, max_limit)


def _normalize_lookup_params(params):
    normalized = {}
    for name, value in (params or {}).items():
        clean_name = str(name or '').strip()
        if not clean_name:
            continue
        if clean_name in _RESERVED_SQL_PARAMS:
            raise ValueError(f"Lookup parameter '{clean_name}' is reserved")
        if not _PARAM_NAME_RE.match(clean_name):
            raise ValueError(
                f"Lookup parameter '{clean_name}' is invalid. Use letters, numbers and underscores, starting with a letter or underscore."
            )
        normalized[clean_name] = value
    return normalized


def _lookup_params_from_request():
    params = {}
    for arg_name, value in request.args.items():
        if not (arg_name.startswith('param[') and arg_name.endswith(']')):
            continue
        param_name = arg_name[len('param['):-1]
        params[param_name] = value
    return _normalize_lookup_params(params)


def _validate_source_limits(source: LookupSources) -> None:
    if int(source.min_term_length or 0) < 0:
        raise ValueError('min_term_length must be >= 0')
    if int(source.max_limit or 0) < 1 or int(source.max_limit or 0) > 1000:
        raise ValueError('max_limit must be between 1 and 1000')
    if int(source.default_limit or 0) < 1 or int(source.default_limit or 0) > int(source.max_limit or 0):
        raise ValueError('default_limit must be between 1 and max_limit')
    normalize_timeout_ms(source.timeout_ms)


def _lookup_source_or_404(code: str) -> LookupSources:
    source = LookupSources.query.filter_by(code=code).first()
    if not source:
        abort(404, message=f"Lookup source '{code}' not found")
    return source


def _column_value(row, columns, name, index):
    mapping = row._mapping
    if name in mapping:
        return mapping.get(name)
    if index < len(columns):
        return mapping.get(columns[index])
    return None


def _items_from_rows(rows, columns):
    items = []
    value_name = 'value' if 'value' in columns else 'id' if 'id' in columns else None
    label_name = 'label' if 'label' in columns else 'name' if 'name' in columns else None

    for row in rows:
        if len(columns) == 0:
            continue

        value = _column_value(row, columns, value_name, 0) if value_name else _column_value(row, columns, None, 0)
        if label_name:
            label = _column_value(row, columns, label_name, 1)
        elif len(columns) > 1:
            label = _column_value(row, columns, None, 1)
        else:
            label = value

        if value is None or label is None:
            continue
        items.append({'id': value, 'name': str(label)})

    return items


def _execute_lookup(source: LookupSources, *, term='', value=None, limit=None, params=None, enforce_min_term=True):
    # User-directory suggestions belong to user administration, including when
    # resolving saved form values. Runtime reference keys cannot enumerate them.
    if source.code == 'users_active' and not (
        getattr(current_user, 'is_authenticated', False)
        and getattr(current_user, 'has_role', lambda _role: False)('admin')
    ):
        abort(403, message='Administrator access is required for this lookup')
    page_needed = {'planning_employees': 'planning_employees', 'planning_shifts': 'planning_shifts',
                   'task_people': 'task_assign'}.get(source.code)
    if page_needed:
        from Web.page_system.access import check_page_access

        if not getattr(current_user, 'is_authenticated', False):
            abort(403, message='You do not have access to this list of people')
        _, denied = check_page_access(page_needed)
        if denied:
            abort(403, message='You do not have access to this list of people')
    if not source.is_active:
        abort(409, message=f"Lookup source '{source.code}' is inactive")

    term = term or ''
    if enforce_min_term and len(term) < int(source.min_term_length or 0):
        return [], 0

    bounded_limit = _normalize_limit(limit, source)
    sql_query = normalize_rule_sql(source.sql_query)
    timeout_ms = normalize_timeout_ms(source.timeout_ms)
    execution_sql = wrap_rule_sql_for_execution(sql_query, bounded_limit, alias='lookup_result')
    sql_params = {
        'term': term,
        'term_prefix': f'{term}%',
        'term_like': f'%{term}%',
        'value': value,
        'limit': bounded_limit,
    }
    sql_params.update(_normalize_lookup_params(params))
    statement = text(execution_sql)
    # A context parameter is unset until the field it maps from has a value
    # (for example before a form's owner loads). Bind it as NULL rather than
    # failing the whole lookup on a missing bind.
    for name in statement._bindparams:
        sql_params.setdefault(name, None)

    start = time.perf_counter()
    try:
        db.session.execute(text(f'SET LOCAL statement_timeout = {timeout_ms}'))
        result = db.session.execute(statement, sql_params)
        columns = list(result.keys())
        rows = result.fetchall()
        result.close()
        return _items_from_rows(rows, columns), int((time.perf_counter() - start) * 1000)
    except ValueError:
        raise
    except DBAPIError as error:
        raise ValueError(f"Lookup source execution failed: {str(getattr(error, 'orig', error))}") from error
    finally:
        try:
            db.session.rollback()
        except Exception:
            pass


@lookup_sources_engine_blp.route('')
class LookupSourceListView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @lookup_sources_engine_blp.arguments(LookupSourcePaginationParameters, location='query')
    @lookup_sources_engine_blp.response(200, LookupSourceListEnvelope)
    def get(self, args):
        """List lookup sources"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active_filter = args.get('active')
        search_query = args.get('q')
        sort = args.get('sort', 'code')

        query = LookupSources.query
        if active_filter is not None:
            query = query.filter(LookupSources.is_active == active_filter)
        if search_query:
            search_pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    LookupSources.code.ilike(search_pattern),
                    LookupSources.description.ilike(search_pattern),
                )
            )

        allowed_sort_fields = {
            'code': LookupSources.code,
            '-code': LookupSources.code.desc(),
            'created_at': LookupSources.created_at,
            '-created_at': LookupSources.created_at.desc(),
            'updated_at': LookupSources.updated_at,
            '-updated_at': LookupSources.updated_at.desc(),
            'is_active': LookupSources.is_active,
            '-is_active': LookupSources.is_active.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, LookupSources.code))

        total = query.count()
        sources = query.offset((page_number - 1) * page_size).limit(page_size).all()
        meta = {
            'page_number': page_number,
            'page_size': page_size,
            'total': total,
            'total_pages': (total + page_size - 1) // page_size,
        }
        return wrap_list([source.to_dict() for source in sources], meta)

    @require_session_or_api_key
    @roles_required('admin')
    @lookup_sources_engine_blp.arguments(LookupSourceSchema)
    @lookup_sources_engine_blp.response(201, LookupSourceEnvelope)
    def post(self, source_data):
        """Create a lookup source"""
        try:
            code = _normalize_code(source_data.get('code'))
            if LookupSources.query.filter_by(code=code).first():
                abort(409, message=f"Lookup source '{code}' already exists")

            source = LookupSources(
                code=code,
                description=source_data.get('description'),
                sql_query=normalize_rule_sql(source_data.get('sql_query')),
                is_active=source_data.get('is_active', True),
                min_term_length=source_data.get('min_term_length', 0),
                default_limit=source_data.get('default_limit', 20),
                max_limit=source_data.get('max_limit', 100),
                timeout_ms=normalize_timeout_ms(source_data.get('timeout_ms')),
            )
            _validate_source_limits(source)
            db.session.add(source)
            db.session.commit()
            return wrap_data(source.to_dict()), 201
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except IntegrityError:
            db.session.rollback()
            abort(409, message=f"Lookup source '{source_data.get('code')}' already exists")
        except HTTPException:
            db.session.rollback()
            raise
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to create lookup source: {str(error)}")


@lookup_sources_engine_blp.route('/<string:code>')
class LookupSourceView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @lookup_sources_engine_blp.response(200, LookupSourceEnvelope)
    def get(self, code):
        """Get lookup source by code"""
        source = _lookup_source_or_404(code)
        return wrap_data(source.to_dict())

    @require_session_or_api_key
    @roles_required('admin')
    @lookup_sources_engine_blp.arguments(LookupSourceUpdateSchema)
    @lookup_sources_engine_blp.response(200, LookupSourceEnvelope)
    def patch(self, update_data, code):
        """Update lookup source"""
        source = _lookup_source_or_404(code)

        try:
            if 'description' in update_data:
                source.description = update_data.get('description')
            if 'sql_query' in update_data:
                source.sql_query = normalize_rule_sql(update_data.get('sql_query'))
            if 'is_active' in update_data:
                source.is_active = bool(update_data.get('is_active'))
            if 'min_term_length' in update_data:
                source.min_term_length = update_data.get('min_term_length')
            if 'default_limit' in update_data:
                source.default_limit = update_data.get('default_limit')
            if 'max_limit' in update_data:
                source.max_limit = update_data.get('max_limit')
            if 'timeout_ms' in update_data:
                source.timeout_ms = normalize_timeout_ms(update_data.get('timeout_ms'))

            _validate_source_limits(source)
            db.session.commit()
            return wrap_data(source.to_dict())
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to update lookup source: {str(error)}")

    @require_session_or_api_key
    @roles_required('admin')
    @lookup_sources_engine_blp.response(204)
    def delete(self, code):
        """Deactivate lookup source"""
        source = _lookup_source_or_404(code)
        source.is_active = False
        try:
            db.session.commit()
            return '', 204
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to deactivate lookup source: {str(error)}")


@lookup_sources_engine_blp.route('/<string:code>/preview')
class LookupSourcePreviewView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @lookup_sources_engine_blp.arguments(LookupSourcePreviewSchema)
    @lookup_sources_engine_blp.response(200, LookupSourcePreviewEnvelope)
    def post(self, request_data, code):
        """Preview lookup source results"""
        source = _lookup_source_or_404(code)
        try:
            items, elapsed_ms = _execute_lookup(
                source,
                term=request_data.get('term') or '',
                value=request_data.get('value'),
                limit=request_data.get('limit'),
                params=request_data.get('params') or {},
                enforce_min_term=False,
            )
            return wrap_data({'code': source.code, 'items': items, 'elapsed_ms': elapsed_ms})
        except ValueError as error:
            abort(422, message=str(error))


class LookupResultSchema(ma.Schema):
    data = fields.List(fields.Nested(LookupItemSchema), required=True)
    meta = fields.Dict(required=True)


@lookups_blp.route('/<string:code>')
class LookupItemsView(MethodView):
    @require_session_or_api_key
    @lookups_blp.response(200, LookupResultSchema)
    def get(self, code):
        """Read bounded lookup items with one shape for search, lists and resolution.

        Omit term for initial options; provide term for the configured minimum
        search length, or value to resolve a stored value. Source limits and SQL
        timeout apply to every mode.
        """
        source = _lookup_source_or_404(code)
        if 'value' in request.args and 'term' in request.args:
            abort(422, message='Provide term or value, not both')
        try:
            items, _elapsed_ms = _execute_lookup(
                source,
                term=request.args.get('term', ''),
                value=request.args.get('value'),
                limit=1 if 'value' in request.args else request.args.get('limit', type=int),
                params=_lookup_params_from_request(),
                enforce_min_term='term' in request.args,
            )
            if 'value' in request.args:
                items = items[:1]
            return {'data': items, 'meta': {'count': len(items)}}
        except ValueError as error:
            abort(422, message=str(error))
