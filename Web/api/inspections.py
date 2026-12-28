"""Shared inspection interface for desktop sessions and authenticated handsets."""

from functools import wraps
from flask import request, g, jsonify
from flask_smorest import Blueprint, abort
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from marshmallow import Schema, fields, validate
from Web.api.schemas import PaginationParameters, wrap_schema_list
from Web.database import db
from Web.models import (
    InspectionProfiles,
    InspectionTypes,
    ProductInspectionProfiles,
    Inspections,
    Inventory,
    Products,
    Locations,
)
from Web.engine.inspection import service
from Web.engine.inspection.definition import validate_profile, evaluate, answer_value, code
from .auth_utils import require_session_or_api_key, check_operational_access

blp = Blueprint(
    'inspections', __name__, url_prefix='/api/inspections', description='Inspection configuration and execution'
)


def access(admin=False, collection=False):
    def decorate(fn):
        @wraps(fn)
        @require_session_or_api_key
        def wrapped(*args, **kwargs):
            actor = getattr(g, 'audit_actor', {})
            if admin and actor.get('user_id') is None:
                abort(403, message='You do not have permission for this inspection operation')
            if admin:
                check_operational_access('configurator', 'supervisor')
            else:
                check_operational_access(
                    'inventory_controller', 'supervisor', 'configurator',
                    process_scripts=('Inspection/inspect_stock.py',),
                )
            g.inspection_actor = actor.get('user_id')
            try:
                result = fn(*args, **kwargs)
                db.session.commit()
                return jsonify(result if collection else {'data': result})
            except service.InspectionConflict as exc:
                db.session.rollback()
                abort(409, message=str(exc))
            except LookupError as exc:
                db.session.rollback()
                abort(404, message=str(exc))
            except (ValueError, TypeError, KeyError) as exc:
                db.session.rollback()
                abort(400, message=str(exc))
            except IntegrityError:
                db.session.rollback()
                abort(409, message='The record changed or a referenced value is invalid. Reload and try again.')

        return wrapped

    return decorate


def body():
    data = request.get_json()
    if not isinstance(data, dict):
        raise ValueError('A JSON object is required')
    return data


class InspectionCollectionParameters(PaginationParameters):
    receipt_id = fields.String(data_key='filter[receipt_id]')
    inventory_id = fields.Integer(data_key='filter[inventory_id]')
    product_id = fields.String(data_key='filter[product_id]')
    owner_id = fields.String(data_key='filter[owner_id]')
    inspection_type = fields.String(data_key='filter[inspection_type]')
    status = fields.String(data_key='filter[status]', validate=validate.OneOf([
        'PENDING', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED',
    ]))
    created_at_from = fields.DateTime(data_key='filter[created_at_from]')
    created_at_to = fields.DateTime(data_key='filter[created_at_to]')


class InspectionConfigurationParameters(PaginationParameters):
    id = fields.String(data_key='filter[id]')
    active = fields.Boolean(data_key='filter[active]')
    product_id = fields.String(data_key='filter[product_id]')
    inspection_type_id = fields.String(data_key='filter[inspection_type_id]')
    inspection_profile_id = fields.String(data_key='filter[inspection_profile_id]')


class InspectionSummarySchema(Schema):
    id = fields.Integer()
    status = fields.String()
    revision = fields.Integer()
    inspection_type = fields.String()
    inspection_profile_id = fields.String()
    inventory_id = fields.Integer(allow_none=True)
    product_id = fields.String()
    owner_id = fields.String()
    receipt_id = fields.String(allow_none=True)
    quantity = fields.Integer()
    outcome = fields.String(allow_none=True)
    created_at = fields.DateTime()
    completed_at = fields.DateTime(allow_none=True)


class InspectionProfileSchema(Schema):
    id = fields.String()
    name = fields.String()
    description = fields.String(allow_none=True)
    active = fields.Boolean()
    steps = fields.List(fields.Dict())


class InspectionTypeSchema(Schema):
    id = fields.String()
    name = fields.String()
    active = fields.Boolean()
    default_inspection_profile_id = fields.String(allow_none=True)


class InspectionAssignmentSchema(Schema):
    product_id = fields.String()
    inspection_type_id = fields.String()
    inspection_profile_id = fields.String()


def _collection_page(query, args, columns, serialize):
    sort = args.get('sort') or next(iter(columns))
    if sort.lstrip('-') not in columns:
        raise ValueError('Unsupported sort field')
    column = columns[sort.lstrip('-')]
    total = query.count()
    number, size = args['page_number'], args['page_size']
    query = query.order_by(column.desc() if sort.startswith('-') else column.asc(), *columns.values())
    return {
        'data': [serialize(row) for row in query.limit(size).offset((number - 1) * size)],
        'meta': {'page': {'number': number, 'size': size, 'total': total, 'total_pages': (total + size - 1) // size}},
    }


def _inspection_query(args):
    query = db.session.query(Inspections)
    for name in ('receipt_id', 'inventory_id', 'product_id', 'owner_id', 'status'):
        if name in args:
            query = query.filter(getattr(Inspections, name) == args[name])
    if args.get('inspection_type'):
        query = query.filter(Inspections.context == args['inspection_type'])
    if args.get('created_at_from'):
        query = query.filter(Inspections.created_at >= args['created_at_from'])
    if args.get('created_at_to'):
        query = query.filter(Inspections.created_at <= args['created_at_to'])
    return query


def _inspection_summary(row):
    return {
        'id': row.id, 'status': row.status, 'revision': row.revision,
        'inspection_type': row.context, 'inspection_profile_id': row.inspection_profile_id,
        'inventory_id': row.inventory_id, 'product_id': row.product_id, 'owner_id': row.owner_id,
        'receipt_id': row.receipt_id, 'quantity': row.quantity, 'outcome': row.outcome,
        'created_at': row.created_at.isoformat(),
        'completed_at': row.completed_at.isoformat() if row.completed_at else None,
    }


@blp.route('', methods=['GET'])
@blp.response(200, wrap_schema_list(InspectionSummarySchema))
@access(collection=True)
@blp.arguments(InspectionCollectionParameters, location='query')
def list_inspections(args):
    """List inspections by stock, receipt, owner, type or outcome status."""
    return _collection_page(_inspection_query(args), args,
                            {'id': Inspections.id, 'created_at': Inspections.created_at}, _inspection_summary)


@blp.route('/profiles', methods=['GET'])
@blp.response(200, wrap_schema_list(InspectionProfileSchema))
@access(collection=True)
@blp.arguments(InspectionConfigurationParameters, location='query')
def list_profiles(args):
    query = db.session.query(InspectionProfiles)
    for name in ('id', 'active'):
        if name in args:
            query = query.filter(getattr(InspectionProfiles, name) == args[name])
    return _collection_page(query, args, {'id': InspectionProfiles.id}, service.profile_data)


def _type_data(row):
    return {'id': row.id, 'name': row.name, 'active': row.active,
            'default_inspection_profile_id': row.default_inspection_profile_id}


@blp.route('/types', methods=['GET'])
@blp.response(200, wrap_schema_list(InspectionTypeSchema))
@access(collection=True)
@blp.arguments(InspectionConfigurationParameters, location='query')
def list_types(args):
    query = db.session.query(InspectionTypes)
    for name in ('id', 'active'):
        if name in args:
            query = query.filter(getattr(InspectionTypes, name) == args[name])
    return _collection_page(query, args, {'id': InspectionTypes.id}, _type_data)


@blp.route('/assignments', methods=['GET'])
@blp.response(200, wrap_schema_list(InspectionAssignmentSchema))
@access(collection=True)
@blp.arguments(InspectionConfigurationParameters, location='query')
def list_assignments(args):
    query = db.session.query(ProductInspectionProfiles)
    names = ('product_id', 'inspection_type_id', 'inspection_profile_id')
    for name in names:
        if name in args:
            query = query.filter(getattr(ProductInspectionProfiles, name) == args[name])
    return _collection_page(query, args, {
        'product_id': ProductInspectionProfiles.product_id,
        'inspection_type_id': ProductInspectionProfiles.inspection_type_id,
    }, lambda row: {name: getattr(row, name) for name in names})


@blp.route('/configuration', methods=['GET'])
@access()
def configuration():
    return {
        'profiles': [
            service.profile_data(p) for p in db.session.query(InspectionProfiles).order_by(InspectionProfiles.id)
        ],
        'types': [
            {
                'id': t.id,
                'name': t.name,
                'active': t.active,
                'default_inspection_profile_id': t.default_inspection_profile_id,
            }
            for t in db.session.query(InspectionTypes).order_by(InspectionTypes.id)
        ],
        'assignments': [
            {
                'product_id': a.product_id,
                'inspection_type_id': a.inspection_type_id,
                'inspection_profile_id': a.inspection_profile_id,
            }
            for a in db.session.query(ProductInspectionProfiles).order_by(ProductInspectionProfiles.product_id)
        ],
        'locations': [r.id for r in db.session.query(Locations).order_by(Locations.id)],
    }


@blp.route('/profiles', methods=['POST'])
@access(admin=True)
def save_profile():
    """Create or change an inspection profile: its questions and outcomes."""
    return service.save_profile(body(), g.inspection_actor)


@blp.route('/types', methods=['POST'])
@access(admin=True)
def save_type():
    """Create or change an inspection type."""
    data = body()
    kind = code(data.get('id'), 'Inspection type')
    if not isinstance(data.get('name'), str) or not data['name'].strip() or len(data['name']) > 255:
        raise ValueError('A name is required (maximum 255 characters)')
    default = data.get('default_inspection_profile_id') or None
    if default:
        profile = db.session.get(InspectionProfiles, default)
        if not profile or not profile.active:
            raise ValueError('Choose an active default profile')
    row = db.session.get(InspectionTypes, kind)
    if row is None:
        row = InspectionTypes(id=kind)
        db.session.add(row)
    row.name, row.default_inspection_profile_id = data['name'].strip(), default
    if not isinstance(data.get('active', True), bool):
        raise ValueError('Active must be true or false')
    row.active = data.get('active', True)
    return {'id': kind}


@blp.route('/assignments', methods=['POST'])
@access(admin=True)
def save_assignment():
    """Choose the inspection profile a product uses for a type of inspection. Leave the profile empty to remove it."""
    data = body()
    product_id, type_id = data.get('product_id'), data.get('inspection_type_id')
    if not db.session.get(Products, product_id) or not db.session.get(InspectionTypes, type_id):
        raise ValueError('Choose an existing product and inspection type')
    row = db.session.get(ProductInspectionProfiles, (product_id, type_id))
    profile_id = data.get('inspection_profile_id')
    if not profile_id:
        if row:
            db.session.delete(row)
    else:
        profile = db.session.get(InspectionProfiles, profile_id)
        if not profile or not profile.active:
            raise ValueError('Choose an active profile')
        if row is None:
            row = ProductInspectionProfiles(product_id=product_id, inspection_type_id=type_id)
            db.session.add(row)
        row.inspection_profile_id = profile_id
    return {'saved': True}


@blp.route('/preview', methods=['POST'])
@access(admin=True)
def preview():
    """Try an inspection profile with sample answers. Nothing is saved."""
    data = body()
    profile = validate_profile(data.get('profile'))
    answers = data.get('answers', {})
    if not isinstance(answers, dict):
        raise ValueError('Answers must be an object')
    results, trace = {}, []
    while True:
        progress = evaluate(profile['steps'], results)
        step = progress['current_step']
        if step is None:
            return {
                **progress,
                'trace': trace,
                'warning': None if progress['complete'] else 'This branch has no outcome',
            }
        key, cfg = step['step_code'], step['configuration']
        if step['step_type'] == 'QUESTION':
            if key not in answers:
                return {**progress, 'trace': trace}
            results[key] = {'answer': answer_value(cfg, answers[key])}
        else:
            results[key] = {}
            trace.append({'label': step['label'], 'configuration': cfg})


@blp.route('/stock', methods=['GET'])
@access()
def stock():
    query = db.session.query(Inventory).filter(Inventory.quantity > 0)
    if request.args.get('location_id'):
        query = query.filter(Inventory.location_id == request.args['location_id'])
    if request.args.get('q'):
        q = '%' + request.args['q'] + '%'
        query = query.filter(or_(Inventory.product_id.ilike(q), Inventory.container_id.ilike(q)))
    return [service.stock_snapshot(i) for i in query.order_by(Inventory.id).limit(100)]


@blp.route('', methods=['POST'])
@access()
def start():
    """Start an inspection of one stock record."""
    data = body()
    if isinstance(data.get('inventory_id'), bool) or not isinstance(data.get('inventory_id'), int):
        raise ValueError('Inventory ID must be an integer')
    return service.start(data['inventory_id'], data.get('inspection_type'), data.get('request_key'), g.inspection_actor)


@blp.route('/<int:inspection_id>', methods=['GET'])
@access()
def get_inspection(inspection_id):
    return service.state(inspection_id)


@blp.route('/<int:inspection_id>/steps', methods=['POST'])
@access()
def submit(inspection_id):
    """Answer the current step of an inspection."""
    channel = (
        'HANDSET' if getattr(g, 'handset_user', None) else ('SYSTEM' if getattr(g, 'api_key_name', None) else 'DESKTOP')
    )
    return service.submit(inspection_id, body(), g.inspection_actor, channel)


@blp.route('/<int:inspection_id>/cancel', methods=['POST'])
@access()
def cancel(inspection_id):
    """Cancel an inspection that is in progress."""
    data = body()
    return service.cancel(inspection_id, data.get('revision'), data.get('reason'))


@blp.route('/receipt/<string:receipt_id>', methods=['GET'])
@access()
def receipt_inspections(receipt_id):
    return [
        {'id': r.id, 'status': r.status}
        for r in _inspection_query({'receipt_id': receipt_id}).order_by(Inspections.id)
    ]
