from flask.views import MethodView
from flask_smorest import Blueprint, abort
from flask_security import roles_required
import marshmallow as ma
from marshmallow import fields, validate
from sqlalchemy.exc import IntegrityError

from Web.database import db
from Web.models import DirectedMoveRules
from .auth_utils import require_session_or_api_key
from .directed_move_common import (
    normalize_subject_type,
    normalize_rule_sql,
    normalize_timeout_ms,
)
from Web.api.schemas import PaginationParameters, wrap_schema_data, wrap_schema_list


blp = Blueprint(
    'directed_move_engine', 'directed_move_engine',
    url_prefix='/api/engine/directed-move/rules',
    description='Directed move rule management (engine/admin)'
)


class DirectedMoveRulePaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key='filter[active]')
    q = fields.String(data_key='filter[q]')
    sort = fields.String()


class DirectedMoveRuleSchema(ma.Schema):
    id = fields.Int(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=200))
    description = fields.String(allow_none=True)
    subject_type = fields.String(
        load_default='either',
        validate=validate.OneOf(['container', 'inventory', 'either']),
        metadata={'example': 'either'}
    )
    sql_query = fields.String(required=True)
    is_active = fields.Boolean(load_default=True)
    timeout_ms = fields.Int(load_default=1500, validate=validate.Range(min=100, max=10000))
    # Model `to_dict()` emits ISO strings for timestamps.
    created_at = fields.String(dump_only=True)
    updated_at = fields.String(dump_only=True)


class DirectedMoveRuleUpdateSchema(ma.Schema):
    description = fields.String(allow_none=True)
    subject_type = fields.String(
        validate=validate.OneOf(['container', 'inventory', 'either'])
    )
    sql_query = fields.String()
    is_active = fields.Boolean()
    timeout_ms = fields.Int(validate=validate.Range(min=100, max=10000))


DirectedMoveRuleEnvelope = wrap_schema_data(DirectedMoveRuleSchema)
DirectedMoveRuleListEnvelope = wrap_schema_list(DirectedMoveRuleSchema)


def wrap_data(data):
    return {'data': data}


def wrap_list(data, meta):
    return {'data': data, 'meta': meta}


@blp.route('')
class DirectedMoveRuleListView(MethodView):

    @require_session_or_api_key
    @blp.arguments(DirectedMoveRulePaginationParameters, location='query')
    @blp.response(200, DirectedMoveRuleListEnvelope)
    def get(self, args):
        """List directed move rules"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active_filter = args.get('active')
        search_query = args.get('q')
        sort = args.get('sort', 'code')

        query = DirectedMoveRules.query

        if active_filter is not None:
            query = query.filter(DirectedMoveRules.is_active == active_filter)

        if search_query:
            search_pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    DirectedMoveRules.code.ilike(search_pattern),
                    DirectedMoveRules.description.ilike(search_pattern)
                )
            )

        allowed_sort_fields = {
            'code': DirectedMoveRules.code,
            '-code': DirectedMoveRules.code.desc(),
            'created_at': DirectedMoveRules.created_at,
            '-created_at': DirectedMoveRules.created_at.desc(),
            'updated_at': DirectedMoveRules.updated_at,
            '-updated_at': DirectedMoveRules.updated_at.desc(),
            'is_active': DirectedMoveRules.is_active,
            '-is_active': DirectedMoveRules.is_active.desc(),
            'subject_type': DirectedMoveRules.subject_type,
            '-subject_type': DirectedMoveRules.subject_type.desc(),
            'timeout_ms': DirectedMoveRules.timeout_ms,
            '-timeout_ms': DirectedMoveRules.timeout_ms.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, DirectedMoveRules.code))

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
    @blp.arguments(DirectedMoveRuleSchema)
    @blp.response(201, DirectedMoveRuleEnvelope)
    def post(self, rule_data):
        """Create a directed move rule"""
        code = (rule_data.get('code') or '').strip()
        if not code:
            abort(422, message='code is required')

        existing = DirectedMoveRules.query.filter_by(code=code).first()
        if existing:
            abort(409, message=f"Directed move rule '{code}' already exists")

        try:
            normalized_subject_type = normalize_subject_type(rule_data.get('subject_type'))
            normalized_sql = normalize_rule_sql(rule_data.get('sql_query'))
            timeout_ms = normalize_timeout_ms(rule_data.get('timeout_ms'))

            new_rule = DirectedMoveRules(
                code=code,
                description=rule_data.get('description'),
                subject_type=normalized_subject_type,
                sql_query=normalized_sql,
                is_active=rule_data.get('is_active', True),
                timeout_ms=timeout_ms,
            )
            db.session.add(new_rule)
            db.session.commit()
            return wrap_data(new_rule.to_dict()), 201
        except ValueError as e:
            db.session.rollback()
            abort(422, message=str(e))
        except IntegrityError:
            db.session.rollback()
            abort(409, message=f"Directed move rule '{code}' already exists")
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to create directed move rule: {str(e)}")


@blp.route('/<string:code>')
class DirectedMoveRuleView(MethodView):

    @require_session_or_api_key
    @blp.response(200, DirectedMoveRuleEnvelope)
    def get(self, code):
        """Get directed move rule by code"""
        rule = DirectedMoveRules.query.filter_by(code=code).first()
        if not rule:
            abort(404, message=f"Directed move rule '{code}' not found")
        return wrap_data(rule.to_dict())

    @require_session_or_api_key
    @roles_required('admin')
    @blp.arguments(DirectedMoveRuleUpdateSchema)
    @blp.response(200, DirectedMoveRuleEnvelope)
    def patch(self, update_data, code):
        """Update directed move rule"""
        rule = DirectedMoveRules.query.filter_by(code=code).first()
        if not rule:
            abort(404, message=f"Directed move rule '{code}' not found")

        try:
            if 'description' in update_data:
                rule.description = update_data.get('description')

            if 'subject_type' in update_data:
                rule.subject_type = normalize_subject_type(update_data.get('subject_type'))

            if 'sql_query' in update_data:
                rule.sql_query = normalize_rule_sql(update_data.get('sql_query'))

            if 'is_active' in update_data:
                rule.is_active = bool(update_data.get('is_active'))

            if 'timeout_ms' in update_data:
                rule.timeout_ms = normalize_timeout_ms(update_data.get('timeout_ms'))

            db.session.commit()
            return wrap_data(rule.to_dict())
        except ValueError as e:
            db.session.rollback()
            abort(422, message=str(e))
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to update directed move rule: {str(e)}")

    @require_session_or_api_key
    @roles_required('admin')
    @blp.response(204)
    def delete(self, code):
        """Deactivate directed move rule"""
        rule = DirectedMoveRules.query.filter_by(code=code).first()
        if not rule:
            abort(404, message=f"Directed move rule '{code}' not found")

        rule.is_active = False
        try:
            db.session.commit()
            return '', 204
        except Exception as e:
            db.session.rollback()
            abort(500, message=f"Failed to deactivate directed move rule: {str(e)}")
