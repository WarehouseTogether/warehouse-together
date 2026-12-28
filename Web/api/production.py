"""Shared BOM and work-order API for configured pages and integrations."""

from functools import wraps

from flask import g, request
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate, ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError

from Web.api.serials import serial_abort_kwargs

from Web.api.auth_utils import require_operational_access
from Web.api.fields import WholeQuantity
from Web.api.schemas import PaginationParameters
from Web.database import db
from Web.engine.production import service
from Web.models import BOM, Products, WorkOrder, WorkOrderCompletion

boms_blp = Blueprint('boms', __name__, url_prefix='/api/boms', description='Versioned bills of materials')
work_orders_blp = Blueprint(
    'work_orders', __name__, url_prefix='/api/work-orders', description='Work orders and production completions'
)


class LineSchema(Schema):
    product_id = fields.String(required=True, validate=validate.Length(min=1, max=255))
    quantity = WholeQuantity(required=True)


class BOMCreate(Schema):
    code = fields.String()
    product_id = fields.String()
    output_quantity = WholeQuantity()
    instructions = fields.String()
    copy_from_id = WholeQuantity()
    lines = fields.List(fields.Nested(LineSchema))


class BOMEdit(Schema):
    expected_version = WholeQuantity(required=True)
    output_quantity = WholeQuantity()
    instructions = fields.String()
    status = fields.String(validate=validate.OneOf(['DRAFT', 'RELEASED', 'RETIRED']))


class LineEdit(Schema):
    expected_version = WholeQuantity(required=True)
    quantity = WholeQuantity(required=True)


class LineAdd(LineSchema):
    expected_version = WholeQuantity(required=True)


class Version(Schema):
    expected_version = WholeQuantity(required=True)


class OrderCreate(Schema):
    id = fields.String(required=True, validate=validate.Length(min=1, max=255))
    bom_id = WholeQuantity(required=True)
    owner_id = fields.String(required=True)
    location_id = fields.String(required=True)
    quantity = WholeQuantity(required=True)
    due_date = fields.Date(allow_none=True)
    notes = fields.String()
    external_source = fields.String(allow_none=True)
    external_reference = fields.String(allow_none=True)
    release = fields.Boolean(load_default=False)


class OrderEdit(Schema):
    expected_version = WholeQuantity(required=True)
    bom_id = WholeQuantity()
    owner_id = fields.String()
    location_id = fields.String()
    quantity = WholeQuantity()
    due_date = fields.Date(allow_none=True)
    notes = fields.String()
    status = fields.String(validate=validate.OneOf(['RELEASED', 'CANCELLED', 'CLOSED_SHORT']))
    reason = fields.String()


class Completion(Schema):
    request_id = fields.String(required=True, validate=validate.Length(min=1, max=128))
    expected_version = WholeQuantity(required=True)
    quantity = WholeQuantity(required=True)
    output_container_id = fields.String(allow_none=True)
    expiry_date = fields.Date(allow_none=True)
    lot = fields.Dict(allow_none=True)
    # Flat alternatives let ordinary dynamic forms collect traceability without
    # embedding a bespoke form or teaching the page mapper a new JSON syntax.
    lot_code = fields.String(allow_none=True)
    lot_attributes = fields.Dict(allow_none=True)
    # Serials follow the receipt rules for finished goods (IN, IN_OUT, FULL:
    # one per unit; FULL makes one line per serial) and the write-off rules for
    # components (IN_OUT, FULL: one per unit consumed).
    serial_numbers = fields.List(
        fields.String(validate=validate.Length(min=1, max=500)), validate=validate.Length(max=10000),
    )
    component_serials = fields.Dict(
        keys=fields.String(),
        values=fields.List(fields.String(validate=validate.Length(min=1, max=500)), validate=validate.Length(max=10000)),
    )


class BOMFilters(PaginationParameters):
    status = fields.String(data_key='filter[status]')
    product_id = fields.String(data_key='filter[product_id]')
    client_id = fields.String(data_key='filter[client_id]')
    code = fields.String(data_key='filter[code]')


class OrderFilters(PaginationParameters):
    status = fields.String(data_key='filter[status]')
    owner_id = fields.String(data_key='filter[owner_id]')
    product_id = fields.String(data_key='filter[product_id]')
    external_reference = fields.String(data_key='filter[external_reference]')


def command(*, master=False):
    roles = ('configurator', 'supervisor') if master else ('inventory_controller', 'supervisor')

    def decorate(fn):
        @wraps(fn)
        @require_operational_access(*roles)
        def wrapped(*args, **kwargs):
            actor = getattr(g, 'audit_actor', {})
            g.production_actor = str(actor.get('username') or actor.get('user_id') or 'integration')
            try:
                result = fn(*args, **kwargs)
                db.session.commit()
                return result
            except ValidationError as exc:
                db.session.rollback()
                abort(400, message='Invalid production request', errors=exc.messages)
            except service.Conflict as exc:
                db.session.rollback()
                abort(409, message=str(exc), **serial_abort_kwargs(exc))
            except LookupError as exc:
                db.session.rollback()
                abort(404, message=str(exc))
            except ValueError as exc:
                db.session.rollback()
                abort(400, message=str(exc), **serial_abort_kwargs(exc))
            except IntegrityError:
                db.session.rollback()
                abort(
                    409, message='Duplicate reference or invalid related record; refresh and check the supplied values'
                )
            except OperationalError as exc:
                db.session.rollback()
                if getattr(exc.orig, 'pgcode', None) in {'55P03', '40P01', '40001'}:
                    abort(409, message='Stock is being changed by another operation; retry the same request')
                raise
            except Exception:
                db.session.rollback()
                raise

        return wrapped

    return decorate


def body(schema):
    payload = request.get_json()
    if not isinstance(payload, dict):
        raise ValueError('A JSON object is required')
    parser = schema()
    # Standard dynamic date controls submit an empty string when left blank.
    for name, field in parser.fields.items():
        if isinstance(field, fields.Date) and field.allow_none and payload.get(name) == '':
            payload[name] = None
    for name in ('notes', 'instructions', 'reason'):
        if name in parser.fields and name in payload and payload[name] is None:
            payload[name] = ''
    return parser.load(payload)


def collection(query, params, serialize, sort_columns, default):
    sort = params.get('sort') or default
    for value in sort.split(','):
        column = sort_columns.get(value.lstrip('-'))
        if column is None:
            raise ValueError(f'Unsupported sort field: {value}')
        query = query.order_by(column.desc() if value.startswith('-') else column.asc())
    total = query.order_by(None).count()
    page, size = params['page_number'], params['page_size']
    return dict(
        data=[serialize(row) for row in query.limit(size).offset((page - 1) * size)],
        meta={'page': {'number': page, 'size': size, 'total': total, 'total_pages': (total + size - 1) // size}},
    )


@boms_blp.route('', methods=['GET'])
@command(master=True)
def list_boms():
    params = BOMFilters().load(request.args)
    query = db.session.query(BOM)
    for field in ('status', 'product_id', 'code'):
        if field in params:
            query = query.filter(getattr(BOM, field) == params[field])
    if 'client_id' in params:
        query = query.join(Products).filter(Products.client_id == params['client_id'])
    return collection(
        query, params, service.bom_data, {'id': BOM.id, 'code': BOM.code, 'revision': BOM.revision}, '-id'
    )


@boms_blp.route('', methods=['POST'])
@command(master=True)
def create_bom():
    """Create a draft bill of materials (BOM), or a new revision by copying one with copy_from_id."""
    return {'data': service.create_bom(body(BOMCreate), g.production_actor)}, 201


@boms_blp.route('/<int:bom_id>', methods=['GET'])
@command(master=True)
def get_bom(bom_id):
    return {'data': service.bom_data(service._get(BOM, bom_id))}


@boms_blp.route('/<int:bom_id>', methods=['PATCH'])
@command(master=True)
def edit_bom(bom_id):
    """Change a draft BOM, release it, or retire a released one."""
    return {'data': service.update_bom(bom_id, body(BOMEdit), g.production_actor)}


@boms_blp.route('/<int:bom_id>/lines', methods=['POST'])
@command(master=True)
def add_line(bom_id):
    """Add a component line to a draft BOM."""
    return {'data': service.change_line(bom_id, body(LineAdd))}, 201


@boms_blp.route('/<int:bom_id>/lines/<path:product_id>', methods=['PATCH', 'DELETE'])
@command(master=True)
def edit_line(bom_id, product_id):
    """Change or remove a component line on a draft BOM."""
    deleting = request.method == 'DELETE'
    data = Version().load(request.args) if deleting else body(LineEdit)
    return {'data': service.change_line(bom_id, data, product_id=product_id, delete=deleting)}


@work_orders_blp.route('', methods=['GET'])
@command()
def list_orders():
    params = OrderFilters().load(request.args)
    query = db.session.query(WorkOrder)
    for field in ('status', 'owner_id', 'external_reference'):
        if field in params:
            query = query.filter(getattr(WorkOrder, field) == params[field])
    if 'product_id' in params:
        query = query.join(BOM).filter(BOM.product_id == params['product_id'])
    return collection(
        query,
        params,
        service.order_data,
        {'id': WorkOrder.id, 'due_date': WorkOrder.due_date, 'created_at': WorkOrder.created_at},
        '-created_at',
    )


@work_orders_blp.route('', methods=['POST'])
@command()
def create_order():
    """Create a draft work order to make a product from a released BOM."""
    return {'data': service.create_order(body(OrderCreate), g.production_actor)}, 201


@work_orders_blp.route('/<string:order_id>', methods=['GET'])
@command()
def get_order(order_id):
    return {'data': service.order_data(service._get(WorkOrder, order_id), availability=True)}


@work_orders_blp.route('/<string:order_id>', methods=['PATCH'])
@command()
def edit_order(order_id):
    """Change a work order's details or status. Recipe, owner, location and quantity are fixed once it is released."""
    return {'data': service.update_order(order_id, body(OrderEdit), g.production_actor)}


@work_orders_blp.route('/<string:order_id>/completions', methods=['POST'])
@command()
def complete_order(order_id):
    """Record finished quantity against a work order, in part or in full."""
    data = body(Completion)
    code, attributes = data.pop('lot_code', None), data.pop('lot_attributes', None)
    if code or attributes:
        if data.get('lot'):
            raise ValueError('Supply lot or flat lot fields, not both')
        data['lot'] = {'lot_code': code, 'attributes': attributes or {}}
    return {'data': service.complete_order(order_id, data, g.production_actor)}, 201


@work_orders_blp.route('/<string:order_id>/completions', methods=['GET'])
@command()
def list_completions(order_id):
    service._get(WorkOrder, order_id)
    return collection(
        db.session.query(WorkOrderCompletion).filter_by(work_order_id=order_id),
        PaginationParameters().load(request.args),
        service.completion_data,
        {'id': WorkOrderCompletion.id, 'completed_at': WorkOrderCompletion.completed_at},
        '-id',
    )


@work_orders_blp.route('/<string:order_id>/completions/<int:completion_id>', methods=['GET'])
@command()
def get_completion(order_id, completion_id):
    completion = service._get(WorkOrderCompletion, completion_id)
    if completion.work_order_id != order_id:
        raise LookupError('Completion not found on this work order')
    return {'data': service.completion_data(completion, history=True)}
