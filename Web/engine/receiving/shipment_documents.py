"""Inbound shipment ingestion and guarded planning changes.

The caller commits the transaction. Lock ordering is shipment then linked order
line; the order-line lock serializes capacity checks across different shipments.
"""
from uuid import uuid4
from Web.database import db
from Web.models import InboundShipments, InboundShipmentLine, InboundOrderLines, InboundOrders, Products, Receipts
from Web.engine.ownership import resolve_client, resolve_owner, ensure_product_belongs_to_client
from Web.engine.receiving.scheduling import validate_booking
from Web.engine.receiving.order_validation import committed_order_line_quantity


class ShipmentConflict(ValueError):
    pass


def get_shipment(shipment_id):
    row = InboundShipments.query.filter_by(id=shipment_id).with_for_update().populate_existing().first()
    if row is None:
        raise LookupError('Inbound shipment not found')
    return row


def ensure_open(shipment):
    if str(shipment.status or 'OPEN').upper() in {'CLOSED', 'CANCELLED', 'RECEIVED'}:
        raise ShipmentConflict('Closed or cancelled shipments cannot be amended')


def _line_values(shipment, data, *, existing=None):
    values = dict(data)
    if existing is not None:
        if 'id' in values and values['id'] != existing.id:
            raise ValueError('Changing the shipment line ID is not allowed')
        if db.session.query(Receipts.id).filter_by(inbound_shipment_line_id=existing.id).first() is not None:
            raise ShipmentConflict('A shipment line with receipt history cannot be amended')
    link_id = values.get('inbound_order_line_id', getattr(existing, 'inbound_order_line_id', None))
    linked = None
    if link_id:
        linked = db.session.get(InboundOrderLines, link_id)
        if linked is None:
            raise ValueError('Inbound order line not found')
        parent = InboundOrders.query.filter_by(id=linked.inbound_order_id).with_for_update().populate_existing().first()
        linked = InboundOrderLines.query.filter_by(id=link_id).with_for_update().populate_existing().first()
        if parent is None or linked is None:
            raise ValueError('Inbound order line not found')
        if str(parent.status or 'OPEN').upper() in {'CANCELLED', 'CLOSED', 'RECEIVED'}:
            raise ShipmentConflict('Inbound order is closed or cancelled')
        if str(linked.status or 'OPEN').upper() in {'CANCELLED', 'CLOSED', 'RECEIVED'}:
            raise ShipmentConflict('Inbound order line is closed or cancelled')
    product_id = values.get('product_id', getattr(existing, 'product_id', None)) or (linked.product_id if linked else None)
    owner_id = values.get('owner_id', getattr(existing, 'owner_id', None)) or (parent.owner_id if linked else None)
    product = db.session.get(Products, product_id)
    if product is None or not product.active:
        raise ValueError('Product must exist and be active')
    ensure_product_belongs_to_client(product, shipment.client_id)
    owner = resolve_owner(client_id=shipment.client_id, owner_id=owner_id)
    if linked and (linked.product_id != product.id or parent.owner_id != owner.id):
        raise ValueError('Shipment line product and owner must match the linked inbound order')
    quantity = values.get('expected_quantity', getattr(existing, 'expected_quantity', None))
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError('expected_quantity must be a positive whole number')
    if linked:
        committed = committed_order_line_quantity(linked.id, exclude_shipment_line_id=existing.id if existing else None)
        if committed + quantity > int(linked.expected_quantity or 0):
            raise ShipmentConflict('Quantity exceeds remaining inbound order line quantity')
    values.update(product_id=product.id, owner_id=owner.id, expected_quantity=quantity)
    if 'container_number' in values:
        values['container_number'] = str(values['container_number'] or '').strip().upper() or None
    if existing is None:
        values.setdefault('id', str(uuid4()))
        values.update(inbound_shipment_id=shipment.id, status='OPEN')
    if not str(values.get('id', getattr(existing, 'id', ''))).strip():
        raise ValueError('Shipment line ID must not be blank')
    return values


def create_shipment(data):
    values = dict(data)
    lines = values.pop('lines', [])
    values.setdefault('id', str(uuid4()))
    values['id'] = values['id'].strip()
    if not values['id']:
        raise ValueError('Shipment ID must not be blank')
    client = resolve_client(client_id=values.get('client_id'))
    values['client_id'] = client.id
    values['status'] = str(values.get('status') or 'OPEN').upper()
    if values['status'] != 'OPEN':
        raise ValueError('New shipments must have OPEN status')
    values['reference'] = str(values.get('reference') or '').strip() or None
    if db.session.get(InboundShipments, values['id']) is not None:
        raise ShipmentConflict('Shipment ID already exists; use Idempotency-Key to retry creation')
    shipment = InboundShipments(**values)
    validate_booking(receiving_slot_id=shipment.receiving_slot_id,
                     planned_start_at=shipment.planned_start_at, planned_end_at=shipment.planned_end_at,
                     status=shipment.status, shipment_id=shipment.id)
    db.session.add(shipment)
    db.session.flush()
    linked_ids = sorted({row['inbound_order_line_id'] for row in lines if row.get('inbound_order_line_id')})
    if linked_ids:
        parent_ids = db.session.query(InboundOrderLines.inbound_order_id).filter(InboundOrderLines.id.in_(linked_ids))
        InboundOrders.query.filter(InboundOrders.id.in_(parent_ids)).order_by(InboundOrders.id).with_for_update().all()
    # Stable order reduces deadlocks for concurrent multi-order-line ASNs.
    for line in sorted(lines, key=lambda row: str(row.get('inbound_order_line_id') or '')):
        prepared = InboundShipmentLine(**_line_values(shipment, line))
        db.session.add(prepared)
        db.session.flush()
    return shipment


def create_line(shipment_id, data):
    shipment = get_shipment(shipment_id)
    ensure_open(shipment)
    line = InboundShipmentLine(**_line_values(shipment, data))
    db.session.add(line)
    db.session.flush()
    return line


def update_line(shipment_id, line_id, data=None, *, delete=False):
    shipment = get_shipment(shipment_id)
    ensure_open(shipment)
    line = InboundShipmentLine.query.filter_by(id=line_id, inbound_shipment_id=shipment.id).first()
    if line is None:
        raise LookupError('Inbound shipment line not found')
    if delete:
        if db.session.query(Receipts.id).filter_by(inbound_shipment_line_id=line.id).first() is not None:
            raise ShipmentConflict('A shipment line with receipt history cannot be deleted')
        db.session.delete(line)
    else:
        for key, value in _line_values(shipment, data, existing=line).items():
            setattr(line, key, value)
    db.session.flush()
    return line
