"""Shared document validation for inbound-order and legacy purchase-order APIs."""
from sqlalchemy.exc import IntegrityError
from sqlalchemy import case, func

from Web.database import db
from Web.models import InboundOrders, InboundOrderLines, Products, Receipts, InboundShipmentLine, InboundShipments, Suppliers, utc_now
from Web.engine.ownership import ensure_product_belongs_to_client

TERMINAL_STATUSES = {"CLOSED", "CANCELLED", "RECEIVED"}


def committed_order_line_quantity(line_id, *, exclude_shipment_line_id=None):
    """Capacity used by direct receipts and physical shipment commitments.

    A live shipment reserves at least its expected or received quantity, while
    cancellation releases only the portion never received. Callers hold the
    inbound order and line locks before checking or changing this capacity.
    """
    committed, _outstanding = _order_line_quantities(line_id, exclude_shipment_line_id=exclude_shipment_line_id)
    return committed


def minimum_expected_order_line_quantity(line_id):
    """Protect open shipment plans without rewriting historical over-receipts.

    Expected demand has always been amendable below actual received stock when
    nothing remains planned. The receipt ledger remains the source of actuals.
    """
    committed, outstanding = _order_line_quantities(line_id)
    return committed if outstanding else 0


def _order_line_quantities(line_id, *, exclude_shipment_line_id=None):
    receipts = db.session.query(
        Receipts.inbound_shipment_line_id.label('line_id'),
        func.sum(Receipts.quantity).label('quantity'),
    ).filter(Receipts.inbound_shipment_line_id.isnot(None)).group_by(Receipts.inbound_shipment_line_id).subquery()
    received = func.coalesce(receipts.c.quantity, 0)
    commitment = case(
        (func.upper(InboundShipments.status) == 'CANCELLED', received),
        else_=func.greatest(InboundShipmentLine.expected_quantity, received),
    )
    outstanding = case(
        (func.upper(InboundShipments.status) == 'CANCELLED', 0),
        else_=func.greatest(InboundShipmentLine.expected_quantity - received, 0),
    )
    planned = db.session.query(
        func.coalesce(func.sum(commitment), 0), func.coalesce(func.sum(outstanding), 0),
    ).select_from(InboundShipmentLine).join(
        InboundShipments, InboundShipments.id == InboundShipmentLine.inbound_shipment_id,
    ).outerjoin(receipts, receipts.c.line_id == InboundShipmentLine.id).filter(
        InboundShipmentLine.inbound_order_line_id == line_id,
    )
    if exclude_shipment_line_id is not None:
        planned = planned.filter(InboundShipmentLine.id != exclude_shipment_line_id)
    direct = db.session.query(func.coalesce(func.sum(Receipts.quantity), 0)).filter(
        Receipts.inbound_order_line_id == line_id, Receipts.inbound_shipment_line_id.is_(None),
    ).scalar()
    committed, pending = planned.one()
    return int(committed or 0) + int(direct or 0), int(pending or 0)


def ensure_order_accepts_lines(order):
    status = str(getattr(order, "status", None) or "OPEN").strip().upper()
    if status in TERMINAL_STATUSES:
        raise ValueError(f"Inbound order is {status.lower()} and cannot accept new lines")


def prepare_order_dates(data, *, existing=None):
    if "status" in data:
        data["status"] = str(data["status"] or "OPEN").strip().upper()
    status = data.get("status", getattr(existing, "status", "OPEN"))
    if str(status).upper() == "CLOSED" and not data.get("closure_date"):
        data["closure_date"] = getattr(existing, "closure_date", None) or utc_now()


def prepare_order_supplier(data, *, client, existing=None):
    """Normalise ``data['supplier']`` and check it is one of the client's suppliers.

    A supplier being assigned must be active. An order keeps its current
    supplier after that supplier is made inactive, unless the order moves to
    another client, where the supplier must exist too.
    """
    if "supplier" in data:
        supplier = str(data["supplier"] or "").strip() or None
        data["supplier"] = supplier
    else:
        supplier = getattr(existing, "supplier", None)
    if supplier is None:
        return
    record = db.session.get(Suppliers, (client.id, supplier))
    if record is None:
        raise ValueError(f"Supplier {supplier} not found for client {client.id}")
    unchanged = existing is not None and supplier == existing.supplier
    if not record.active and not unchanged:
        raise ValueError(f"Supplier {supplier} is inactive")


def validate_owner_change(order, *, owner, client):
    if owner.id == order.owner_id:
        return
    received = (
        db.session.query(Receipts.id)
        .join(InboundOrderLines, Receipts.inbound_order_line_id == InboundOrderLines.id)
        .filter(InboundOrderLines.inbound_order_id == order.id)
        .first()
    )
    if received is not None:
        raise ValueError("Cannot change the owner of an inbound order with receipt history")
    planned = (db.session.query(InboundShipmentLine.id)
               .join(InboundOrderLines, InboundShipmentLine.inbound_order_line_id == InboundOrderLines.id)
               .filter(InboundOrderLines.inbound_order_id == order.id).first())
    if planned is not None:
        raise ValueError("Cannot change the owner of an inbound order with planned shipment lines")
    products = (
        db.session.query(Products)
        .join(InboundOrderLines, InboundOrderLines.product_id == Products.id)
        .filter(InboundOrderLines.inbound_order_id == order.id)
        .all()
    )
    for product in products:
        ensure_product_belongs_to_client(product, client.id)


def validate_product_change(line, product_id):
    if product_id == line.product_id:
        return
    if db.session.query(InboundShipmentLine.id).filter(InboundShipmentLine.inbound_order_line_id == line.id).first() is not None:
        raise ValueError("Cannot change the product of an inbound order line with planned shipment lines")
    if db.session.query(Receipts.id).filter(Receipts.inbound_order_line_id == line.id).first() is not None:
        raise ValueError("Cannot change the product of an inbound order line with receipt history")


def create_order_with_lines(data, *, owner, client, order_type):
    values = dict(data)
    lines = values.pop("lines", [])
    values.pop("client_id", None)
    values.update(owner_id=owner.id, type=order_type)
    prepare_order_dates(values)
    prepare_order_supplier(values, client=client)
    order = InboundOrders(**values)
    if lines:
        ensure_order_accepts_lines(order)
    seen_ids = set()
    prepared = []
    for line in lines:
        values = dict(line)
        legacy_parent = values.pop("purchase_order_id", None)
        if legacy_parent is not None and legacy_parent != order.id:
            raise ValueError("Line parent must match the inbound order")
        legacy_owner = values.pop("owner_id", None)
        if legacy_owner is not None and str(legacy_owner).strip() != owner.id:
            raise ValueError("Line owner must match the inbound order owner")
        if values["id"] in seen_ids:
            raise ValueError("Duplicate inbound order line ID")
        seen_ids.add(values["id"])
        product = Products.query.get(values.get("product_id"))
        if product is None:
            raise ValueError("Product not found")
        ensure_product_belongs_to_client(product, client.id)
        prepared.append(InboundOrderLines(inbound_order_id=order.id, **values))
    # All children are validated before anything is added. Relationship cascade
    # persists the header and its lines in one transaction.
    order.inbound_order_lines = prepared
    db.session.add(order)
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise ValueError("Inbound order or line conflicts with an existing record") from exc
    return order
