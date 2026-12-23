"""Transactional outbound document mutations shared by API and page actions.

Services flush but do not commit: the caller owns the transaction and retry record.
Order and line IDs are stable external identifiers; lifecycle state is engine-owned.
"""
import re
from uuid import uuid4

from Web.database import db
from Web.engine.ownership import resolve_client, resolve_owner, ensure_product_belongs_to_client
from Web.models import (
    ACTIVE_QUEUE_STATUSES, HOLDING_QUEUE_STATUSES,
    Orders, Orderlines, Products, CarrierServices, Allocations, AllocationQueue, QueueStatus,
    TaskDetail, TaskHeader, WaveOrderlines, Waves, OutboundShipmentLines, utc_now,
)

ADDRESS_FIELDS = (
    'delivery_address_1', 'delivery_address_2', 'delivery_city', 'delivery_region',
    'delivery_postcode', 'delivery_country',
)
DELIVERY_FIELDS = ('delivery_name', *ADDRESS_FIELDS, 'delivery_phone', 'delivery_email', 'delivery_instructions')
# What can still be put right after picking starts, until the order goes on a shipment.
LATE_FIELDS = frozenset((*DELIVERY_FIELDS, 'shipping_address', 'customer_reference', 'carrier_service_id'))


class OrderConflict(ValueError):
    pass


def get_order(order_id):
    order = Orders.query.filter_by(id=order_id).with_for_update().populate_existing().first()
    if order is None:
        raise LookupError("Order not found")
    return order


def ensure_editable(order, *, expected_status=None):
    if expected_status is not None and expected_status != order.status:
        raise OrderConflict("Order status has changed; reload before editing")
    if order.cancelled_at is not None or str(order.status or 'NEW').upper() != 'NEW':
        raise OrderConflict("Order cannot be changed after processing starts")
    line_ids = db.session.query(Orderlines.id).filter(Orderlines.order_id == order.id)
    for model in (Allocations, AllocationQueue, OutboundShipmentLines):
        if db.session.query(model.id).filter(model.orderline_id.in_(line_ids)).first() is not None:
            raise OrderConflict("Order has allocation or shipment history and cannot be changed")
    if db.session.query(WaveOrderlines.id).filter(WaveOrderlines.orderline_id.in_(line_ids)).first() is not None:
        raise OrderConflict("Remove the order from its wave before changing it")
    if any(line.is_shipped for line in order.orderlines):
        raise OrderConflict("Shipped order lines cannot be changed")


def _header_values(data, *, existing=None):
    values = dict(data)
    if existing is not None:
        if 'client_id' in values and values['client_id'] != existing.client_id:
            raise ValueError("Changing the order client is not allowed")
        if 'id' in values and values['id'] != existing.id:
            raise ValueError("Changing the order ID is not allowed")
    client = resolve_client(client_id=values.get('client_id', getattr(existing, 'client_id', None)))
    values['client_id'] = client.id
    carrier_id = values.get('carrier_service_id', getattr(existing, 'carrier_service_id', None))
    if carrier_id is not None:
        carrier = db.session.get(CarrierServices, carrier_id)
        if carrier is None or carrier.client_id != client.id or not carrier.active:
            raise ValueError("Carrier service must be active and belong to the order client")
    for key in ('id', 'alias', 'customer', 'shipping_address', 'order_type'):
        if key in values and isinstance(values[key], str):
            values[key] = values[key].strip()
    for key in ('customer_reference', *DELIVERY_FIELDS):
        if key in values:
            values[key] = str(values[key] or '').strip() or None
    if values.get('delivery_country'):
        values['delivery_country'] = values['delivery_country'].upper()
        if not re.fullmatch('[A-Z]{2}', values['delivery_country']):
            raise ValueError("Enter the country as its two-letter code, such as GB")
    if values.get('delivery_email') and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', values['delivery_email']):
        raise ValueError("Enter a full email address")
    if any(key in values for key in ADDRESS_FIELDS):
        address = {key: values.get(key, getattr(existing, key, None)) for key in ADDRESS_FIELDS}
        # A country alone is only the form's default, not an address.
        if any(address[key] for key in ADDRESS_FIELDS if key != 'delivery_country'):
            values['shipping_address'] = ', '.join(address[key] for key in ADDRESS_FIELDS if address[key])
        elif existing is not None and any(getattr(existing, key, None) for key in ADDRESS_FIELDS):
            values.setdefault('shipping_address', None)
    if 'id' in values and not values['id']:
        raise ValueError("Order ID must not be blank")
    return values


def _line_values(order, data, *, existing=None):
    values = dict(data)
    if existing is not None and 'id' in values and values['id'] != existing.id:
        raise ValueError("Changing the order line ID is not allowed")
    product_id = values.get('product_id', getattr(existing, 'product_id', None))
    product = db.session.get(Products, product_id)
    if product is None or not product.active:
        raise ValueError(f"Product {product_id} must exist and be active")
    ensure_product_belongs_to_client(product, order.client_id)
    owner = resolve_owner(client_id=order.client_id, owner_id=values.get('owner_id', getattr(existing, 'owner_id', None)))
    quantity = values.get('ordered_quantity', getattr(existing, 'ordered_quantity', None))
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
        raise ValueError("ordered_quantity must be a positive whole number")
    # Before processing begins both demand measures change together.
    values.update(product_id=product.id, owner_id=owner.id, ordered_quantity=quantity, fulfilment_quantity=quantity)
    if existing is None:
        values.setdefault('id', str(uuid4()))
        values.update(order_id=order.id, is_shipped=False)
    if not str(values.get('id', getattr(existing, 'id', ''))).strip():
        raise ValueError("Order line ID must not be blank")
    return values


def create_order(data):
    values = dict(data)
    lines = values.pop('lines', [])
    values.pop('expected_status', None)
    values = _header_values(values)
    if db.session.get(Orders, values['id']) is not None:
        raise OrderConflict("Order ID already exists; use Idempotency-Key to retry creation")
    order = Orders(**values, status='NEW')
    prepared = [_line_values(order, line) for line in lines]
    ids = [line['id'] for line in prepared]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate order line ID")
    order.orderlines = [Orderlines(**line) for line in prepared]
    db.session.add(order)
    db.session.flush()
    return order


def _ensure_delivery_editable(order):
    if order.cancelled_at is not None or str(order.status or '').upper() in ('SHIPPED', 'CANCELLED'):
        raise OrderConflict(f"Order {order.id} is already {str(order.status).lower()}")
    line_ids = db.session.query(Orderlines.id).filter(Orderlines.order_id == order.id)
    shipped = db.session.query(OutboundShipmentLines.id).filter(OutboundShipmentLines.orderline_id.in_(line_ids)).first()
    if order.planned_outbound_shipment_id is not None or shipped is not None:
        raise OrderConflict("Take the order off its shipment before changing its delivery details")


def update_order(order_id, data):
    order = get_order(order_id)
    values = dict(data)
    expected_status = values.pop('expected_status', None)
    if 'lines' in values:
        raise ValueError("Use order line endpoints to amend lines")
    if values and set(values) <= LATE_FIELDS:
        if expected_status is not None and expected_status != order.status:
            raise OrderConflict("Order status has changed; reload before editing")
        _ensure_delivery_editable(order)
    else:
        ensure_editable(order, expected_status=expected_status)
    for key, value in _header_values(values, existing=order).items():
        setattr(order, key, value)
    db.session.flush()
    return order


def create_line(order_id, data):
    order = get_order(order_id)
    ensure_editable(order)
    line = Orderlines(**_line_values(order, data))
    db.session.add(line)
    db.session.flush()
    return line


def update_line(order_id, line_id, data=None, *, delete=False):
    order = get_order(order_id)
    ensure_editable(order)
    line = Orderlines.query.filter_by(order_id=order_id, id=line_id).first()
    if line is None:
        raise LookupError("Order line not found")
    if delete:
        db.session.delete(line)
    else:
        for key, value in _line_values(order, data, existing=line).items():
            setattr(line, key, value)
    db.session.flush()
    return line


def cancel_order(order_id, reason=None):
    """Cancel an order at any point before its stock is picked.

    Takes it out of its waves, gives reserved stock back and cancels pick work
    nobody has started. Picked stock has to be put back first (Unpick Stock).
    """
    from Web.engine.inventory.service import release_allocations
    from Web.engine.lifecycle.service import recompute_for_orders
    from Web.engine.waves.commands import WaveOperationError, defer_remainder, locked_wave

    order = get_order(order_id)
    if order.cancelled_at is not None:
        return order
    if str(order.status or '').upper() == 'SHIPPED' or any(line.is_shipped for line in order.orderlines):
        raise OrderConflict("Shipped orders cannot be cancelled")
    line_ids = sorted(line.id for line in order.orderlines)
    if db.session.query(OutboundShipmentLines.id).filter(OutboundShipmentLines.orderline_id.in_(line_ids)).first():
        raise OrderConflict("Stock for this order is on a shipment. Take it off the shipment before cancelling")
    allocations = Allocations.query.filter(Allocations.orderline_id.in_(line_ids))
    if allocations.filter(Allocations.status == 'COMMITTED').first():
        raise OrderConflict(
            "Stock has already been picked for this order. Put it back with Unpick Stock on the handset, then cancel")
    working = (
        db.session.query(TaskDetail.id).join(TaskHeader, TaskHeader.id == TaskDetail.task_header_id)
        .filter(TaskDetail.orderline_id.in_(line_ids), TaskHeader.task_type == 'PICK',
                TaskHeader.status.in_(['IN_PROGRESS', 'IN PROGRESS']),
                TaskDetail.status.notin_(['COMPLETE', 'CANCELLED', 'SHORT']))
        .first()
    )
    if working:
        raise OrderConflict("Someone is picking this order now. Ask them to leave the task, then cancel")
    by_wave = {}
    for assignment_id, wave_id in (
        db.session.query(WaveOrderlines.id, WaveOrderlines.wave_id).join(Waves, Waves.id == WaveOrderlines.wave_id)
        .filter(WaveOrderlines.orderline_id.in_(line_ids), WaveOrderlines.quantity > 0,
                Waves.cancelled_at.is_(None), Waves.closed_at.is_(None))
    ):
        by_wave.setdefault(wave_id, []).append(assignment_id)
    try:
        for wave_id, assignment_ids in sorted(by_wave.items()):
            defer_remainder(locked_wave(wave_id), assignment_ids=assignment_ids, reason='Order cancelled',
                            release_reserved=True)
    except WaveOperationError as error:
        raise OrderConflict(str(error)) from error
    # Reservations made outside a wave.
    left = allocations.filter(Allocations.status == 'ALLOCATED').order_by(Allocations.id).with_for_update().all()
    release_allocations(db.session, [(allocation, None) for allocation in left], status='CANCELLED', requeue=False)
    for row in AllocationQueue.query.filter(
        AllocationQueue.orderline_id.in_(line_ids),
        AllocationQueue.status.in_([*ACTIVE_QUEUE_STATUSES, *HOLDING_QUEUE_STATUSES]),
    ).order_by(AllocationQueue.id).with_for_update().all():
        row.status = QueueStatus.COMPLETED
        row.log = '\n'.join(part for part in (row.log, 'Order cancelled') if part)
    order.planned_outbound_shipment_id = None
    order.held_at = order.held_by = order.hold_reason = None
    order.cancel_reason = str(reason or '').strip() or None
    order.cancelled_at = utc_now()
    db.session.flush()
    recompute_for_orders([order.id])
    db.session.flush()
    return order
