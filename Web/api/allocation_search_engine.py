import time

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from flask_security import roles_required
from marshmallow import fields, validate
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from Web.api.schemas import PaginationParameters, wrap_schema_data, wrap_schema_list
from Web.database import db
from Web.models import AllocationQueue, AllocationSearchRules
from .auth_utils import require_session_or_api_key
from .sql_rule_common import normalize_rule_sql, normalize_timeout_ms, wrap_rule_sql_for_execution


blp = Blueprint(
    'allocation_search_engine', 'allocation_search_engine',
    url_prefix='/api/engine/allocation-search-rules',
    description='Allocation search rule management (engine/admin)'
)


class AllocationSearchRulePaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key='filter[active]')
    q = fields.String(data_key='filter[q]')
    usage_type = fields.String(data_key='filter[usage_type]')
    sort = fields.String()


class AllocationSearchRuleSchema(ma.Schema):
    id = fields.Int(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=200))
    description = fields.String(allow_none=True)
    usage_type = fields.String(load_default='ANY', validate=validate.Length(min=1, max=100))
    sql_query = fields.String(required=True)
    is_active = fields.Boolean(load_default=True)
    timeout_ms = fields.Int(load_default=1500, validate=validate.Range(min=100, max=10000))
    created_at = fields.String(dump_only=True)
    updated_at = fields.String(dump_only=True)


class AllocationSearchRuleUpdateSchema(ma.Schema):
    description = fields.String(allow_none=True)
    usage_type = fields.String(validate=validate.Length(min=1, max=100))
    sql_query = fields.String()
    is_active = fields.Boolean()
    timeout_ms = fields.Int(validate=validate.Range(min=100, max=10000))

    class Meta:
        unknown = ma.EXCLUDE


class AllocationSearchRulePreviewSchema(ma.Schema):
    allocation_queue_id = fields.Int(required=True)
    max_results = fields.Int(load_default=50, validate=validate.Range(min=1, max=200))


class AllocationSearchRulePreviewResponseSchema(ma.Schema):
    code = fields.String(required=True)
    allocation_queue_id = fields.Int(required=True)
    status = fields.String(required=True, validate=validate.OneOf(['MATCHED', 'NO_MATCH']))
    inventory_ids = fields.List(fields.Int(), allow_none=True)
    rows = fields.List(fields.Dict(keys=fields.String(), values=fields.Raw()), allow_none=True)
    elapsed_ms = fields.Int(required=True)


AllocationSearchRuleEnvelope = wrap_schema_data(AllocationSearchRuleSchema)
AllocationSearchRuleListEnvelope = wrap_schema_list(AllocationSearchRuleSchema)
AllocationSearchRulePreviewEnvelope = wrap_schema_data(AllocationSearchRulePreviewResponseSchema)


def wrap_data(data):
    return {'data': data}


def wrap_list(data, meta):
    return {'data': data, 'meta': meta}


def _normalize_usage_type(value):
    normalized = str(value or 'ANY').strip()
    if not normalized:
        raise ValueError('usage_type is required')
    return normalized


def _validate_preview_rows(rows):
    inventory_ids = []
    result_rows = []
    for row in rows:
        mapping = dict(row._mapping)
        inventory_id = mapping.get('inventory_id')
        if inventory_id is None:
            raise ValueError("Allocation search rule must return an 'inventory_id' column")
        try:
            inventory_ids.append(int(inventory_id))
        except (TypeError, ValueError):
            raise ValueError("Allocation search rule returned an invalid 'inventory_id' value")
        result_rows.append(mapping)
    return inventory_ids, result_rows


@blp.route('')
class AllocationSearchRuleListView(MethodView):

    @require_session_or_api_key
    @blp.arguments(AllocationSearchRulePaginationParameters, location='query')
    @blp.response(200, AllocationSearchRuleListEnvelope)
    def get(self, args):
        """List allocation search rules"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active_filter = args.get('active')
        search_query = args.get('q')
        usage_type = args.get('usage_type')
        sort = args.get('sort', 'code')

        query = AllocationSearchRules.query

        if active_filter is not None:
            query = query.filter(AllocationSearchRules.is_active == active_filter)
        if usage_type:
            query = query.filter(AllocationSearchRules.usage_type == usage_type)
        if search_query:
            search_pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    AllocationSearchRules.code.ilike(search_pattern),
                    AllocationSearchRules.description.ilike(search_pattern),
                    AllocationSearchRules.usage_type.ilike(search_pattern),
                )
            )

        allowed_sort_fields = {
            'code': AllocationSearchRules.code,
            '-code': AllocationSearchRules.code.desc(),
            'created_at': AllocationSearchRules.created_at,
            '-created_at': AllocationSearchRules.created_at.desc(),
            'updated_at': AllocationSearchRules.updated_at,
            '-updated_at': AllocationSearchRules.updated_at.desc(),
            'is_active': AllocationSearchRules.is_active,
            '-is_active': AllocationSearchRules.is_active.desc(),
            'usage_type': AllocationSearchRules.usage_type,
            '-usage_type': AllocationSearchRules.usage_type.desc(),
            'timeout_ms': AllocationSearchRules.timeout_ms,
            '-timeout_ms': AllocationSearchRules.timeout_ms.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, AllocationSearchRules.code))

        total = query.count()
        rules = query.offset((page_number - 1) * page_size).limit(page_size).all()
        meta = {
            'page_number': page_number,
            'page_size': page_size,
            'total': total,
            'total_pages': (total + page_size - 1) // page_size,
        }
        return wrap_list([rule.to_dict() for rule in rules], meta)

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(AllocationSearchRuleSchema)
    @blp.response(201, AllocationSearchRuleEnvelope)
    def post(self, rule_data):
        """Create an allocation search rule"""
        code = (rule_data.get('code') or '').strip()
        if not code:
            abort(422, message='code is required')

        existing = AllocationSearchRules.query.filter_by(code=code).first()
        if existing:
            abort(409, message=f"Allocation search rule '{code}' already exists")

        try:
            new_rule = AllocationSearchRules(
                code=code,
                description=rule_data.get('description'),
                usage_type=_normalize_usage_type(rule_data.get('usage_type')),
                sql_query=normalize_rule_sql(rule_data.get('sql_query')),
                is_active=rule_data.get('is_active', True),
                timeout_ms=normalize_timeout_ms(rule_data.get('timeout_ms')),
            )
            db.session.add(new_rule)
            db.session.commit()
            return wrap_data(new_rule.to_dict()), 201
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except IntegrityError:
            db.session.rollback()
            abort(409, message=f"Allocation search rule '{code}' already exists")
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to create allocation search rule: {str(error)}")


@blp.route('/<string:code>')
class AllocationSearchRuleView(MethodView):

    @require_session_or_api_key
    @blp.response(200, AllocationSearchRuleEnvelope)
    def get(self, code):
        """Get allocation search rule by code"""
        rule = AllocationSearchRules.query.filter_by(code=code).first()
        if not rule:
            abort(404, message=f"Allocation search rule '{code}' not found")
        return wrap_data(rule.to_dict())

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(AllocationSearchRuleUpdateSchema)
    @blp.response(200, AllocationSearchRuleEnvelope)
    def patch(self, update_data, code):
        """Update allocation search rule"""
        rule = AllocationSearchRules.query.filter_by(code=code).first()
        if not rule:
            abort(404, message=f"Allocation search rule '{code}' not found")

        try:
            if 'description' in update_data:
                rule.description = update_data.get('description')
            if 'usage_type' in update_data:
                rule.usage_type = _normalize_usage_type(update_data.get('usage_type'))
            if 'sql_query' in update_data:
                rule.sql_query = normalize_rule_sql(update_data.get('sql_query'))
            if 'is_active' in update_data:
                rule.is_active = bool(update_data.get('is_active'))
            if 'timeout_ms' in update_data:
                rule.timeout_ms = normalize_timeout_ms(update_data.get('timeout_ms'))
            # Every template using the rule gets another go with it.
            from Web.engine.allocation.opportunities import register_allocation_opportunity
            from Web.models import AllocationTemplateSequences
            for (template_id,) in db.session.query(AllocationTemplateSequences.allocation_template_id).filter(
                AllocationTemplateSequences.allocation_search_rule_id == rule.id
            ).distinct():
                register_allocation_opportunity(
                    db.session, f"Allocation search rule '{rule.code}' edited", template_id=template_id,
                )

            db.session.commit()
            return wrap_data(rule.to_dict())
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to update allocation search rule: {str(error)}")

    @require_session_or_api_key
    @roles_required('admin')
    @blp.response(204)
    def delete(self, code):
        """Deactivate allocation search rule"""
        rule = AllocationSearchRules.query.filter_by(code=code).first()
        if not rule:
            abort(404, message=f"Allocation search rule '{code}' not found")

        rule.is_active = False
        try:
            db.session.commit()
            return '', 204
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to deactivate allocation search rule: {str(error)}")


class AllocationSearchRulePreviewError(Exception):
    """A preview that cannot run, with the HTTP status the endpoint answers."""

    def __init__(self, message, status=422):
        super().__init__(message)
        self.message = message
        self.status = status


def preview_allocation_search_rule(code, allocation_queue_id, max_results=50):
    """Run a saved, active rule against an allocation queue row.

    Shared by ``POST /<code>/preview`` and the admin preview page. Read-only:
    the transaction is always rolled back. Raises
    ``AllocationSearchRulePreviewError`` with the endpoint's status and message.
    """
    rule = AllocationSearchRules.query.filter_by(code=code).first()
    if not rule:
        raise AllocationSearchRulePreviewError(f"Allocation search rule '{code}' not found", 404)
    if not rule.is_active:
        raise AllocationSearchRulePreviewError(f"Allocation search rule '{code}' is inactive", 409)

    allocation_queue_id = int(allocation_queue_id)
    queue_row = AllocationQueue.query.get(allocation_queue_id)
    if not queue_row:
        raise AllocationSearchRulePreviewError(f"Allocation queue row '{allocation_queue_id}' not found", 404)

    start = time.perf_counter()
    try:
        sql_query = normalize_rule_sql(rule.sql_query)
        timeout_ms = normalize_timeout_ms(rule.timeout_ms)
        execution_sql = wrap_rule_sql_for_execution(
            sql_query,
            limit=max_results,
            alias='allocation_search_result',
        )
        db.session.execute(text(f'SET LOCAL statement_timeout = {timeout_ms}'))
        result = db.session.execute(
            text(execution_sql),
            {'allocation_queue_id': allocation_queue_id},
        )
        rows = result.fetchall()
        result.close()
        inventory_ids, result_rows = _validate_preview_rows(rows)
        return {
            'code': rule.code,
            'allocation_queue_id': allocation_queue_id,
            'status': 'MATCHED' if inventory_ids else 'NO_MATCH',
            'inventory_ids': inventory_ids or None,
            'rows': result_rows or None,
            'elapsed_ms': int((time.perf_counter() - start) * 1000),
        }
    except ValueError as error:
        raise AllocationSearchRulePreviewError(str(error), 422) from None
    except DBAPIError as error:
        raise AllocationSearchRulePreviewError(
            f"Rule execution failed: {str(getattr(error, 'orig', error))}", 422
        ) from None
    except Exception as error:
        raise AllocationSearchRulePreviewError(
            f"Failed to preview allocation search rule: {str(error)}", 500
        ) from None
    finally:
        try:
            db.session.rollback()
        except Exception:
            pass


@blp.route('/<string:code>/preview')
class AllocationSearchRulePreviewView(MethodView):

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(AllocationSearchRulePreviewSchema)
    @blp.response(200, AllocationSearchRulePreviewEnvelope)
    def post(self, request_data, code):
        """Preview allocation search rule results for an allocation queue row"""
        try:
            response = preview_allocation_search_rule(
                code,
                int(request_data['allocation_queue_id']),
                request_data.get('max_results', 50),
            )
        except AllocationSearchRulePreviewError as error:
            abort(error.status, message=error.message)
        return wrap_data(response), 200
