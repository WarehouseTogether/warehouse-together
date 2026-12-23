"""Canonical inbound-order operations used by both public resource names."""
from Web.database import db
from Web.models import InboundOrders, InboundOrderLines, Owners, Products, Receipts
from Web.engine.receiving.order_validation import (
    ensure_order_accepts_lines, prepare_order_dates, prepare_order_supplier,
    validate_owner_change, validate_product_change,
    minimum_expected_order_line_quantity,
)
from Web.engine.ownership import ensure_product_belongs_to_client


def list_orders(params, *, order_type=None):
    query = InboundOrders.query
    if order_type or params.get('type'):
        query = query.filter(InboundOrders.type == str(order_type or params['type']).strip().upper())
    if params.get('status'):
        query = query.filter(InboundOrders.status == params['status'])
    if params.get('client_id'):
        query = query.join(InboundOrders.owner).filter(Owners.client_id == params['client_id'])
    if params.get('owner_id'):
        query = query.filter(InboundOrders.owner_id == params['owner_id'])
    if params.get('supplier'):
        query = query.filter(InboundOrders.supplier.ilike(f"%{params['supplier']}%"))
    if params.get('product_id'):
        query = query.filter(InboundOrders.inbound_order_lines.any(InboundOrderLines.product_id == params['product_id']))
    if params.get('expected_from'):
        query = query.filter(InboundOrders.expected_arrival_date >= params['expected_from'])
    if params.get('expected_to'):
        query = query.filter(InboundOrders.expected_arrival_date <= params['expected_to'])
    for key in str(params.get('sort') or '-creation_date').split(','):
        name = key.strip().lstrip('-')
        if name in {'id', 'creation_date', 'expected_arrival_date'}:
            column = getattr(InboundOrders, name)
            query = query.order_by(column.desc() if key.strip().startswith('-') else column)
    total = query.count()
    size, page = params.get('page_size', 50), params.get('page_number', 1)
    return query.limit(size).offset((page - 1) * size).all(), {
        'page': {'number': page, 'size': size, 'total': total, 'total_pages': (total + size - 1) // size}}


def get_order(order_id, *, order_type=None, lock=False):
    filters = {'id': order_id}
    if order_type:
        filters['type'] = order_type
    query = InboundOrders.query.filter_by(**filters)
    if lock:
        query = query.with_for_update().populate_existing()
    order = query.first()
    if order is None:
        raise LookupError('Inbound order not found')
    return order


def detail(order):
    parent_key = 'inbound_order_id'
    lines = InboundOrderLines.query.filter_by(**{parent_key: order.id}).all()
    totals = dict(db.session.query(Receipts.inbound_order_line_id, db.func.coalesce(db.func.sum(Receipts.quantity), 0))
                  .filter(Receipts.inbound_order_line_id.in_([line.id for line in lines]))
                  .group_by(Receipts.inbound_order_line_id).all()) if lines else {}
    return {**order.__dict__, 'lines': [
        {**line.__dict__, parent_key: order.id, 'received_quantity': int(totals.get(line.id, 0) or 0)} for line in lines]}


def update_order(order, data, *, resolve_scope):
    values = dict(data)
    client, owner = resolve_scope(owner_id=values.get('owner_id', order.owner_id), client_id=values.get('client_id'))
    validate_owner_change(order, owner=owner, client=client)
    if 'lines' in values:
        raise ValueError('Update inbound order lines through their line endpoints')
    if 'id' in values and values['id'] != order.id:
        raise ValueError('Updating the inbound order ID is not allowed')
    prepare_order_dates(values, existing=order)
    prepare_order_supplier(values, client=client, existing=order)
    values.pop('client_id', None)
    values['owner_id'] = owner.id
    if 'type' in values:
        values['type'] = str(values['type'] or 'PURCHASE_ORDER').strip().upper()
    for key, value in values.items():
        setattr(order, key, value)
    db.session.commit()
    return order


def write_line(order, data, *, resolve_scope, line_id=None):
    values = dict(data)
    ensure_order_accepts_lines(order)
    parent_key = 'inbound_order_id'
    line = None
    if line_id is not None:
        line = InboundOrderLines.query.filter_by(id=line_id, **{parent_key: order.id}).with_for_update().populate_existing().first()
        if line is None:
            raise LookupError('Inbound order line not found')
    supplied_parent = values.pop('inbound_order_id', None)
    if supplied_parent is not None and supplied_parent != order.id:
        raise ValueError('Line parent must match the inbound order')
    legacy_owner = values.pop('owner_id', None)
    product_id = values.get('product_id', getattr(line, 'product_id', None))
    product = Products.query.get(product_id)
    if product is None:
        raise ValueError('Product not found')
    client, owner = resolve_scope(order)
    if line is not None:
        validate_product_change(line, product_id)
        if 'id' in values and values['id'] != line.id:
            raise ValueError('Changing the inbound order line ID is not allowed')
        if 'expected_quantity' in values:
            if values['expected_quantity'] < minimum_expected_order_line_quantity(line.id):
                raise ValueError('Expected quantity cannot be below received or planned shipment quantity')
    ensure_product_belongs_to_client(product, client.id)
    if legacy_owner is not None and str(legacy_owner).strip() != str(owner.id):
        raise ValueError('Line owner must match the inbound order owner')
    if line is None:
        line = InboundOrderLines(**{parent_key: order.id}, **values)
        db.session.add(line)
    else:
        values.pop('id', None)
        for key, value in values.items():
            setattr(line, key, value)
    db.session.commit()
    return line
