import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from marshmallow import fields, validate
from sqlalchemy.exc import IntegrityError

from Web.api.schemas import PaginationParameters, wrap_schema_data, wrap_schema_list
from Web.database import db
from Web.models import AllocationSearchRules, AllocationTemplateSequences, AllocationTemplates
from .auth_utils import require_session_or_api_key, require_operational_access


blp = Blueprint(
    'allocation_templates_engine', 'allocation_templates_engine',
    url_prefix='/api/engine/allocation-templates',
    description='Allocation template management (engine/admin)'
)

PROGRESSION_MODES = ['CONTINUE_IF_REMAINING', 'CONTINUE_IF_NO_MATCH', 'STOP_ON_MATCH']


class AllocationTemplatePaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key='filter[active]')
    q = fields.String(data_key='filter[q]')
    usage_type = fields.String(data_key='filter[usage_type]')
    sort = fields.String()


class AllocationTemplateSequenceSchema(ma.Schema):
    id = fields.Int(dump_only=True)
    sequence = fields.Int(required=True, validate=validate.Range(min=1))
    step_name = fields.String(allow_none=True)
    allocation_search_rule_id = fields.Int(required=True)
    allocation_search_rule_code = fields.String(dump_only=True)
    allocation_search_rule_description = fields.String(dump_only=True, allow_none=True)
    progression_mode = fields.String(
        load_default='CONTINUE_IF_REMAINING',
        validate=validate.OneOf(PROGRESSION_MODES),
    )
    must_fully_allocate = fields.Boolean(load_default=False)


class AllocationTemplateSchema(ma.Schema):
    id = fields.Int(dump_only=True)
    code = fields.String(required=True, validate=validate.Length(min=1, max=200))
    description = fields.String(allow_none=True)
    usage_type = fields.String(load_default='ANY', validate=validate.Length(min=1, max=100))
    is_active = fields.Boolean(load_default=True)
    sequences = fields.List(fields.Nested(AllocationTemplateSequenceSchema), load_default=list)
    created_at = fields.String(dump_only=True)
    updated_at = fields.String(dump_only=True)


class AllocationTemplateUpdateSchema(ma.Schema):
    description = fields.String(allow_none=True)
    usage_type = fields.String(validate=validate.Length(min=1, max=100))
    is_active = fields.Boolean()
    sequences = fields.List(fields.Nested(AllocationTemplateSequenceSchema))


AllocationTemplateEnvelope = wrap_schema_data(AllocationTemplateSchema)
AllocationTemplateListEnvelope = wrap_schema_list(AllocationTemplateSchema)


def wrap_data(data):
    return {'data': data}


def wrap_list(data, meta):
    return {'data': data, 'meta': meta}


def _normalize_usage_type(value):
    normalized = str(value or 'ANY').strip()
    if not normalized:
        raise ValueError('usage_type is required')
    return normalized


def _normalize_step_name(value):
    normalized = str(value or '').strip()
    return normalized or None


def _validate_sequences(sequence_payloads):
    normalized_sequences = []
    seen_sequence_numbers = set()

    for raw_sequence in sequence_payloads or []:
        sequence_number = int(raw_sequence.get('sequence'))
        if sequence_number in seen_sequence_numbers:
            raise ValueError(f"Duplicate template step sequence '{sequence_number}'")
        seen_sequence_numbers.add(sequence_number)

        search_rule_id = int(raw_sequence.get('allocation_search_rule_id'))
        search_rule = AllocationSearchRules.query.get(search_rule_id)
        if not search_rule:
            raise ValueError(f"Allocation search rule id '{search_rule_id}' not found")

        progression_mode = str(raw_sequence.get('progression_mode') or 'CONTINUE_IF_REMAINING').strip().upper()
        if progression_mode not in PROGRESSION_MODES:
            raise ValueError(f"Unsupported progression_mode '{progression_mode}'")

        normalized_sequences.append({
            'sequence': sequence_number,
            'step_name': _normalize_step_name(raw_sequence.get('step_name')),
            'allocation_search_rule_id': search_rule_id,
            'progression_mode': progression_mode,
            'must_fully_allocate': bool(raw_sequence.get('must_fully_allocate', False)),
        })

    normalized_sequences.sort(key=lambda item: item['sequence'])
    return normalized_sequences


def _replace_template_sequences(template: AllocationTemplates, sequence_payloads):
    template.sequences[:] = []
    for sequence_payload in _validate_sequences(sequence_payloads):
        template.sequences.append(AllocationTemplateSequences(**sequence_payload))


def apply_allocation_template_update(template: AllocationTemplates, payload, template_id=None) -> None:
    """Apply an update payload (the PATCH body) to a template; the caller commits.

    Raises ``ValueError`` for invalid values. Shared by the PATCH endpoint and
    the admin page operations that edit a template's steps.
    """
    if template_id is None:
        template_id = template.id
    if 'description' in payload:
        template.description = payload.get('description')
    if 'usage_type' in payload:
        template.usage_type = _normalize_usage_type(payload.get('usage_type'))
    if 'is_active' in payload:
        template.is_active = bool(payload.get('is_active'))
    if 'sequences' in payload:
        _replace_template_sequences(template, payload.get('sequences') or [])
    # Its FAILED and ERROR requests get another go with the new rules.
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(
        db.session, f"Allocation template {getattr(template, 'code', None) or template_id} edited",
        template_id=template_id,
    )


@blp.route('')
class AllocationTemplateListView(MethodView):

    @require_session_or_api_key
    @blp.arguments(AllocationTemplatePaginationParameters, location='query')
    @blp.response(200, AllocationTemplateListEnvelope)
    def get(self, args):
        """List allocation templates"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active_filter = args.get('active')
        search_query = args.get('q')
        usage_type = args.get('usage_type')
        sort = args.get('sort', 'code')

        query = AllocationTemplates.query

        if active_filter is not None:
            query = query.filter(AllocationTemplates.is_active == active_filter)
        if usage_type:
            query = query.filter(AllocationTemplates.usage_type == usage_type)
        if search_query:
            search_pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    AllocationTemplates.code.ilike(search_pattern),
                    AllocationTemplates.description.ilike(search_pattern),
                    AllocationTemplates.usage_type.ilike(search_pattern),
                )
            )

        allowed_sort_fields = {
            'code': AllocationTemplates.code,
            '-code': AllocationTemplates.code.desc(),
            'created_at': AllocationTemplates.created_at,
            '-created_at': AllocationTemplates.created_at.desc(),
            'updated_at': AllocationTemplates.updated_at,
            '-updated_at': AllocationTemplates.updated_at.desc(),
            'usage_type': AllocationTemplates.usage_type,
            '-usage_type': AllocationTemplates.usage_type.desc(),
            'is_active': AllocationTemplates.is_active,
            '-is_active': AllocationTemplates.is_active.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, AllocationTemplates.code))

        total = query.count()
        templates = query.offset((page_number - 1) * page_size).limit(page_size).all()
        meta = {
            'page_number': page_number,
            'page_size': page_size,
            'total': total,
            'total_pages': (total + page_size - 1) // page_size,
        }
        return wrap_list([template.to_dict() for template in templates], meta)

    @require_operational_access('configurator', 'supervisor', allow_api_key=False)
    @blp.arguments(AllocationTemplateSchema)
    @blp.response(201, AllocationTemplateEnvelope)
    def post(self, payload):
        """Create allocation template"""
        code = str(payload.get('code') or '').strip()
        if not code:
            abort(422, message='code is required')

        existing = AllocationTemplates.query.filter_by(code=code).first()
        if existing:
            abort(409, message=f"Allocation template '{code}' already exists")

        try:
            template = AllocationTemplates(
                code=code,
                description=payload.get('description'),
                usage_type=_normalize_usage_type(payload.get('usage_type')),
                is_active=bool(payload.get('is_active', True)),
            )
            db.session.add(template)
            db.session.flush()
            _replace_template_sequences(template, payload.get('sequences') or [])
            db.session.commit()
            return wrap_data(template.to_dict()), 201
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except IntegrityError:
            db.session.rollback()
            abort(409, message=f"Allocation template '{code}' already exists")
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to create allocation template: {str(error)}")


@blp.route('/<int:template_id>')
class AllocationTemplateView(MethodView):

    @require_session_or_api_key
    @blp.response(200, AllocationTemplateEnvelope)
    def get(self, template_id):
        """Get allocation template by id"""
        template = AllocationTemplates.query.get(template_id)
        if not template:
            abort(404, message=f"Allocation template id '{template_id}' not found")
        return wrap_data(template.to_dict())

    @require_operational_access('configurator', 'supervisor', allow_api_key=False)
    @blp.arguments(AllocationTemplateUpdateSchema)
    @blp.response(200, AllocationTemplateEnvelope)
    def patch(self, payload, template_id):
        """Update allocation template"""
        template = AllocationTemplates.query.get(template_id)
        if not template:
            abort(404, message=f"Allocation template id '{template_id}' not found")

        try:
            apply_allocation_template_update(template, payload, template_id)
            db.session.commit()
            return wrap_data(template.to_dict())
        except ValueError as error:
            db.session.rollback()
            abort(422, message=str(error))
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to update allocation template: {str(error)}")

    @require_operational_access('configurator', 'supervisor', allow_api_key=False)
    @blp.response(204)
    def delete(self, template_id):
        """Deactivate allocation template"""
        template = AllocationTemplates.query.get(template_id)
        if not template:
            abort(404, message=f"Allocation template id '{template_id}' not found")

        template.is_active = False
        try:
            db.session.commit()
            return '', 204
        except Exception as error:
            db.session.rollback()
            abort(500, message=f"Failed to deactivate allocation template: {str(error)}")
