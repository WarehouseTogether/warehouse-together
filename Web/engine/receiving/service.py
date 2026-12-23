from Web.audit import set_inventory_audit_action
from Web.database import db
from Web.models import Products, InboundShipments, InboundOrders, InboundOrderLines, InboundShipmentLine, Receipts, Locations, Inventory, Containers, ContainerTypes
from datetime import datetime, timezone
from uuid import uuid4  # If you're using UUIDs for IDs
from sqlalchemy import or_
from Web.engine.location_lock import assert_location_allows_in
from Web.engine.inventory.traceability import prepare_receipt_traceability
from Web.engine.inventory.service import _lock_container_contents, _validate_container_contents_colocated
from Web.engine.inventory import serials as serial_rules
from Web.engine.inventory.locking import lock_locations
from Web.engine.quantities import whole_quantity
from Web.engine.ownership import (
    ensure_owner_belongs_to_client,
    ensure_product_belongs_to_client,
    ensure_product_owner_alignment,
    ensure_single_owner_per_product_in_location,
    resolve_client,
    resolve_owner,
    resolve_product_scope,
)


RECEIPT_TYPES = {"PO", "SHIPMENT", "ASN", "BLIND"}
RECEIVABLE_SHIPMENT_LINE_STATUSES = {"OPEN", "PARTIALLY_RECEIVED"}
TERMINAL_INBOUND_ORDER_STATUSES = {"CANCELLED", "CLOSED", "RECEIVED"}
TERMINAL_INBOUND_SHIPMENT_STATUSES = {"CANCELLED", "CLOSED", "RECEIVED"}


def _ensure_lpn_type() -> None:
    """
    Ensure the 'LPN' container type exists in the database.
    Creates it if it doesn't exist.
    """
    lpn_type = db.session.query(ContainerTypes).filter(ContainerTypes.id == 'LPN').first()
    if not lpn_type:
        lpn_type = ContainerTypes(
            id='LPN',
            name='License Plate Number (Generic)'
        )
        db.session.add(lpn_type)
        db.session.flush()


def _upsert_container(container_id: str) -> None:
    """
    Upsert a container record when receiving or moving inventory.
    If container exists, touch its updated_at. If not, create it with type 'LPN'.
    """
    if not container_id:
        return
    
    # Ensure LPN type exists
    _ensure_lpn_type()
    
    container = db.session.query(Containers).filter(Containers.id == container_id).first()
    if container:
        container.updated_at = datetime.now(timezone.utc)
    else:
        # Create new container record with type 'LPN'
        new_container = Containers(
            id=container_id,
            type_id='LPN',
            created_at=datetime.now(timezone.utc)
        )
        db.session.add(new_container)


def _normalize_change_value(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_identifier(value):
    normalized = _normalize_change_value(value)
    return normalized.upper() if normalized else None


def _validate_existing_container_for_receipt(container: Containers, *, location_id: str) -> None:
    if (container.inventory_location_count or 0) > 1:
        raise ValueError(
            f"Container {container.id} contains stock in multiple locations and cannot receive more stock"
        )

    container_location_id = _normalize_change_value(container.location_id)
    if container_location_id:
        if _normalize_identifier(container_location_id) != _normalize_identifier(location_id):
            raise ValueError(
                f"Container {container.id} already contains stock in location {container_location_id}. "
                f"Receive into {container_location_id} or use an empty container"
            )
        return

    if not container.is_empty:
        raise ValueError(
            f"Container {container.id} is not empty and does not have a single location. "
            "Use a container already in the receiving location or an empty container"
        )


def _resolve_receipt_container(
    container_id: str,
    *,
    location_id: str,
    allow_create_if_missing: bool = True,
):
    container_id = _normalize_change_value(container_id)
    if not container_id:
        return None

    container = db.session.query(Containers).filter(Containers.id == container_id).first()
    if container is None:
        if not allow_create_if_missing:
            raise ValueError(f"Container {container_id} not found")
        _upsert_container(container_id)
        return container_id

    hierarchies = _lock_container_contents(db.session, [container_id], nowait=True)
    # Refresh derived location columns after taking the hierarchy locks.
    db.session.refresh(container)
    _validate_existing_container_for_receipt(container, location_id=location_id)
    _validate_container_contents_colocated(db.session, hierarchies)
    hierarchy_ids = {cid for ids in hierarchies.values() for cid in ids}
    if db.session.query(Inventory.id).filter(
        Inventory.container_id.in_(hierarchy_ids), Inventory.quantity != 0,
        Inventory.location_id != location_id,
    ).first():
        raise ValueError("Container hierarchy is in another location; move the whole container before receiving")
    container.updated_at = datetime.now(timezone.utc)
    return container_id


def _get_product(product_id: str):
    product = db.session.query(Products).filter(Products.id == product_id).first()
    if product is None:
        raise ValueError("No product found")
    return product


def _get_location(location_id: str):
    location = db.session.query(Locations).filter(Locations.id == location_id).first()
    if location is None:
        raise ValueError("Location not found")
    return location


def _validate_quantity(quantity: int) -> None:
    if not quantity > 0:
        raise ValueError("Quantity to receive must be above 0")


def _get_inbound_order_line(inbound_order_line_id: str, *, product_id: str):
    # Resolve the parent first, then acquire locks in the same header-to-line
    # order used by close/cancel workflows. This prevents receive versus close
    # from deadlocking while still revalidating the line under its own lock.
    inbound_order_line = (
        db.session.query(InboundOrderLines)
        .filter(InboundOrderLines.id == inbound_order_line_id)
        .first()
    )
    if inbound_order_line is None:
        raise ValueError("Inbound order line not found")

    inbound_order = (
        db.session.query(InboundOrders)
        .filter(InboundOrders.id == inbound_order_line.inbound_order_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if inbound_order is None:
        raise ValueError("Inbound order not found")
    inbound_order_status = str(inbound_order.status or "OPEN").strip().upper()
    if inbound_order_status in TERMINAL_INBOUND_ORDER_STATUSES:
        raise ValueError(
            f"Inbound order is {inbound_order_status.lower()} and cannot be received"
        )

    inbound_order_line = (
        db.session.query(InboundOrderLines)
        .filter(
            InboundOrderLines.id == inbound_order_line_id,
            InboundOrderLines.inbound_order_id == inbound_order.id,
        )
        .with_for_update()
        .populate_existing()
        .first()
    )
    if inbound_order_line is None:
        raise ValueError("Inbound order line not found")
    if inbound_order_line.product_id != product_id:
        raise ValueError("Inbound order line does not match product")

    return inbound_order_line


def _get_purchase_order_line(purchase_order_line_id: str, *, product_id: str):
    return _get_inbound_order_line(purchase_order_line_id, product_id=product_id)


def _get_inbound_shipment_line(shipment_line_id: str, *, product_id: str):
    shipment_line = (
        db.session.query(InboundShipmentLine)
        .filter(InboundShipmentLine.id == shipment_line_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if shipment_line is None:
        raise ValueError("Shipment line not found")
    if shipment_line.product_id != product_id:
        raise ValueError("Shipment line does not match product")
    line_status = str(getattr(shipment_line, "status", None) or "OPEN").upper()
    if line_status not in RECEIVABLE_SHIPMENT_LINE_STATUSES:
        raise ValueError(f"Shipment line is {line_status.lower()} and cannot be received")

    shipment = (
        db.session.query(InboundShipments)
        .filter(InboundShipments.id == shipment_line.inbound_shipment_id)
        .with_for_update()
        .populate_existing()
        .first()
    )
    if shipment is None:
        raise ValueError("Inbound shipment not found")
    shipment_status = str(shipment.status or "OPEN").strip().upper()
    if shipment_status in TERMINAL_INBOUND_SHIPMENT_STATUSES:
        raise ValueError(f"Inbound shipment is {shipment_status.lower()} and cannot be received")

    return shipment_line


def _get_total_received_for_inbound_order_line(inbound_order_line_id: str) -> int:
    receipts = (
        db.session.query(Receipts)
        .filter(Receipts.inbound_order_line_id == inbound_order_line_id)
        .all()
    )
    return sum(int(receipt.quantity or 0) for receipt in receipts)


def _get_total_received_for_purchase_order_line(purchase_order_line_id: str) -> int:
    return _get_total_received_for_inbound_order_line(purchase_order_line_id)


def _get_total_received_for_shipment_line(shipment_line_id: str) -> int:
    receipts = (
        db.session.query(Receipts)
        .filter(Receipts.inbound_shipment_line_id == shipment_line_id)
        .all()
    )
    return sum(int(receipt.quantity or 0) for receipt in receipts)


def _validate_inbound_order_line_capacity(inbound_order_line, quantity: int) -> None:
    total_expected_on_order = int(inbound_order_line.expected_quantity or 0)
    total_already_receipted = _get_total_received_for_inbound_order_line(inbound_order_line.id)
    if quantity + total_already_receipted > total_expected_on_order:
        raise ValueError("Total would exceed inbound order quantity")


def _validate_purchase_order_line_capacity(purchase_order_line, quantity: int) -> None:
    return _validate_inbound_order_line_capacity(purchase_order_line, quantity)


def _validate_shipment_line_capacity(shipment_line, quantity: int) -> None:
    total_expected_on_delivery = int(shipment_line.expected_quantity or 0)
    total_already_receipted = _get_total_received_for_shipment_line(shipment_line.id)
    if quantity + total_already_receipted > total_expected_on_delivery:
        raise ValueError("Total would exceed delivery quantity")
    return total_already_receipted


def receive(
    product_id: str,
    quantity: int,
    location: str,
    shipment_line_id: str = None,
    inbound_order_line_id: str = None,
    purchase_order_line_id: str = None,
    owner_id: str = None,
    container: str = None,
    expiry_date = None,
    lot: dict = None,
    receipt_type: str = None,
    allow_create_container_if_missing: bool = True,
    change_source: str = None,
    reason_code: str = None,
    commit: bool = True,
    condition_code: str = "GOOD",
    serial_numbers: list = None,
):
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(db.session, f"Stock received into {location}", location_ids=[location])
    operation_source = _normalize_change_value(change_source) or "engine.receive.receive"
    # inbound_receipts has no reason_code; API receive payloads do not include one.
    # Optional reason_code is only forwarded to inventory audit context when callers pass it.
    set_inventory_audit_action(
        db.session,
        change_type="RECEIPT",
        change_source=operation_source,
        reason_code=reason_code,
    )
    from Web.engine.inventory.conditions import validate_condition
    condition_code = validate_condition(db.session, condition_code)
    product = _get_product(product_id)
    quantity = whole_quantity(quantity, "quantity")
    _validate_quantity(quantity)
    location_record = _get_location(location)
    received_serials, serial_warnings, serial_mode = _validate_receipt_serials(product, quantity, serial_numbers)

    shipment_line = None
    inbound_order_line = None
    resolved_inbound_order_line_id = inbound_order_line_id or purchase_order_line_id
    resolved_client = None
    resolved_owner = None
    shipment_received_before = 0

    normalized_receipt_type = _normalize_identifier(receipt_type)
    if normalized_receipt_type is None:
        if shipment_line_id:
            normalized_receipt_type = "SHIPMENT"
        elif inbound_order_line_id or purchase_order_line_id:
            normalized_receipt_type = "PO"
        else:
            normalized_receipt_type = "BLIND"
    if normalized_receipt_type not in RECEIPT_TYPES:
        raise ValueError(f"receipt_type must be one of {', '.join(sorted(RECEIPT_TYPES))}")

    if shipment_line_id:
        shipment_line = _get_inbound_shipment_line(shipment_line_id, product_id=product.id)
        shipment_received_before = _validate_shipment_line_capacity(shipment_line, quantity)
        resolved_client = resolve_client(
            client_id=getattr(getattr(shipment_line, "inbound_shipment", None), "client_id", None)
        )
        ensure_product_belongs_to_client(product, resolved_client.id)
        resolved_owner = resolve_owner(client_id=resolved_client.id, owner_id=shipment_line.owner_id)
        ensure_owner_belongs_to_client(resolved_owner, resolved_client.id)
        ensure_product_owner_alignment(product, resolved_owner)
        if owner_id and str(owner_id).strip() != str(resolved_owner.id):
            raise ValueError("Shipment line owner does not match owner input")

        linked_inbound_order_line_id = shipment_line.inbound_order_line_id
        if resolved_inbound_order_line_id and linked_inbound_order_line_id != resolved_inbound_order_line_id:
            raise ValueError("Shipment line does not match inbound order line")
        if linked_inbound_order_line_id:
            resolved_inbound_order_line_id = linked_inbound_order_line_id

    # Delivery and ASN lines inherit the same order capacity and terminal-state
    # checks as direct receipts, even when the caller supplies only a shipment ID.
    if resolved_inbound_order_line_id:
        if inbound_order_line_id:
            inbound_order_line = _get_inbound_order_line(
                resolved_inbound_order_line_id,
                product_id=product.id,
            )
            _validate_inbound_order_line_capacity(inbound_order_line, quantity)
        else:
            inbound_order_line = _get_purchase_order_line(
                resolved_inbound_order_line_id,
                product_id=product.id,
            )
            _validate_purchase_order_line_capacity(inbound_order_line, quantity)
        inbound_order = getattr(inbound_order_line, "inbound_order", None) or getattr(inbound_order_line, "purchase_order", None)
        resolved_order_owner = resolve_owner(
            client_id=getattr(getattr(inbound_order, "owner", None), "client_id", None),
            owner_id=getattr(inbound_order, "owner_id", None),
        )
        resolved_order_client = resolve_client(client_id=getattr(resolved_order_owner, "client_id", None))
        ensure_product_belongs_to_client(product, resolved_order_client.id)
        ensure_owner_belongs_to_client(resolved_order_owner, resolved_order_client.id)
        ensure_product_owner_alignment(product, resolved_order_owner)
        if owner_id and str(owner_id).strip() != str(resolved_order_owner.id):
            raise ValueError("Inbound order owner does not match owner input")
        if resolved_client is not None and str(resolved_client.id) != str(resolved_order_client.id):
            raise ValueError("Shipment line and inbound order line belong to different clients")
        if resolved_owner is not None and str(resolved_owner.id) != str(resolved_order_owner.id):
            raise ValueError("Shipment line and inbound order line belong to different owners")
        resolved_client = resolved_order_client
        resolved_owner = resolved_order_owner

    if resolved_owner is None:
        resolved_client, resolved_owner = resolve_product_scope(
            product,
            owner_id=owner_id,
            session=db.session,
        )

    if normalized_receipt_type == "ASN" and shipment_line is None:
        raise ValueError("ASN receipts require a shipment line")
    if normalized_receipt_type == "SHIPMENT" and shipment_line is None:
        raise ValueError("Shipment receipts require a shipment line")
    if normalized_receipt_type == "PO" and resolved_inbound_order_line_id is None:
        raise ValueError("PO receipts require an inbound order line")
    if normalized_receipt_type == "BLIND" and (shipment_line is not None or resolved_inbound_order_line_id is not None):
        raise ValueError("Blind receipts cannot reference shipment or inbound order lines")

    resolved_container = _resolve_receipt_container(
        container,
        location_id=location_record.id,
        allow_create_if_missing=allow_create_container_if_missing,
    )
    # A shared location lock: receipts run alongside other stock writers, but
    # wait for a count or location hold, even on an empty destination.
    # Container locks precede location locks.
    location_record = lock_locations(db.session, [location_record.id])[str(location_record.id)]
    assert_location_allows_in(
        db.session, location_record.id, operation="receive stock into this location",
    )
    ensure_single_owner_per_product_in_location(
        location_id=location_record.id,
        product_id=product.id,
        owner_id=resolved_owner.id,
        session=db.session,
    )
    traceability = prepare_receipt_traceability(
        db.session,
        product,
        owner_id=resolved_owner.id,
        lot=lot,
        expiry_date=expiry_date,
    )

    actual_attributes = {
        "lot_code": getattr(traceability.get("lot"), "lot_code", None),
        "expiry_date": traceability["expiry_date"].isoformat() if traceability["expiry_date"] else None,
        "condition_code": condition_code,
        "attributes": dict(getattr(traceability.get("lot"), "attributes", None) or {}),
    }
    # Keep source references in the immutable receipt snapshot, including receipts
    # made through shipment/ASN flows. Do not turn them into shared lot attributes.
    source_line = inbound_order_line
    if source_line is None and resolved_inbound_order_line_id:
        source_line = db.session.get(InboundOrderLines, resolved_inbound_order_line_id)
    source_order = (
        getattr(source_line, "inbound_order", None)
        or getattr(source_line, "purchase_order", None)
    )
    if source_order is not None:
        if str(getattr(source_order, "type", "")).upper() == "PURCHASE_ORDER":
            actual_attributes["purchase_order_id"] = source_order.id
            actual_attributes["purchase_order_line_id"] = resolved_inbound_order_line_id
        else:
            actual_attributes["inbound_order_id"] = source_order.id
            actual_attributes["inbound_order_line_id"] = resolved_inbound_order_line_id
    if received_serials:
        # Reserved keys: as scanned for display and partners, upper-cased for matching.
        actual_attributes["serial_numbers"] = received_serials
        actual_attributes["serial_keys"] = [serial_rules.serial_key(serial) for serial in received_serials]
        if serial_warnings:
            actual_attributes["serial_warnings"] = serial_warnings

    new_receipt = Receipts(
        id=str(uuid4()),
        received_date=datetime.now(timezone.utc),
        product_id=product.id,
        owner_id=resolved_owner.id,
        quantity=quantity,
        receipt_type=normalized_receipt_type,
        received_attributes=actual_attributes,
        inbound_shipment_line_id=shipment_line.id if shipment_line else None,
        inbound_order_line_id=resolved_inbound_order_line_id,
    )
    db.session.add(new_receipt)

    # IN and IN_OUT keep serials on the receipt only. FULL also creates one
    # quantity-1 line per serial, all with this receipt, lot, expiry and condition.
    line_serials = received_serials if serial_mode == serial_rules.SERIAL_CAPTURE_FULL else [None]
    new_inventory_rows = [
        Inventory(
            product_id=product.id,
            owner_id=resolved_owner.id,
            location_id=location_record.id,
            quantity=quantity if serial is None else 1,
            condition_code=condition_code,
            lot_id=traceability["lot"].id if traceability["lot"] is not None else None,
            expiry_date=traceability["expiry_date"],
            receipt_id=new_receipt.id,
            container_id=resolved_container,
            serial_number=serial,
        )
        for serial in line_serials
    ]
    for row in new_inventory_rows:
        db.session.add(row)

    # An assigned inspection holds the new stock in the receipt transaction.
    from Web.engine.inspection.service import start as start_inspection
    from flask import g, has_request_context
    db.session.flush()
    inspection_context = "INBOUND"
    if resolved_inbound_order_line_id:
        source_order = getattr(inbound_order_line, "inbound_order", None)
        if str(getattr(source_order, "type", "")).upper() == "CUSTOMER_RETURN":
            inspection_context = "RETURN"
    actor = getattr(g, "audit_actor", {}).get("user_id") if has_request_context() else None
    for index, row in enumerate(new_inventory_rows):
        # One inspection per stock line; FULL serial lines each get their own key.
        request_key = f"receipt:{new_receipt.id}" if index == 0 else f"receipt:{new_receipt.id}:{index}"
        started = start_inspection(row.id, inspection_context, request_key, actor, receiving=True)
        if index == 0 and not (started or {}).get("inspection_required", True):
            # Every line is new and has this product and context, so they all
            # resolve the same profile: none is configured for any of them.
            break

    if shipment_line is not None:
        received_after = shipment_received_before + int(quantity)
        expected_quantity = int(shipment_line.expected_quantity or 0)
        shipment_line.status = "CLOSED" if received_after == expected_quantity else "PARTIALLY_RECEIVED"

    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return new_receipt


def _validate_receipt_serials(product, quantity, serial_numbers):
    """Serials for IN, IN_OUT and FULL receipts: one per unit, none already on hand.

    Returns the normalised serials, warnings for serials recorded as received
    that have not left the warehouse, and the product's mode. When serials are
    captured the mode is read under the product share lock (after the serial
    locks, before any stock lock) and holds until commit, so a FULL receipt's
    serial lines and a concurrent switch out of FULL can't interleave.
    """
    mode = serial_rules.capture_mode(product)
    if mode not in serial_rules.RECEIPT_CAPTURE_MODES:
        if serial_numbers:
            raise serial_rules.serial_rejection(f"Product {product.id} does not record serials on receipt")
        return [], [], mode
    received = serial_rules.normalise_serials(
        serial_numbers, product_id=product.id, session=db.session, expected_count=quantity,
    )
    warnings = []
    # Concurrent receipts of one serial check its status one after the other.
    serial_rules.lock_serials(db.session, product.id, received)
    mode = serial_rules.lock_product_serial_mode(db.session, product.id, expected=mode)
    statuses = serial_rules.serial_status_many(db.session, product.id, received)
    for index, serial in enumerate(received):
        status = statuses[serial_rules.serial_key(serial)]
        if status["status"] == serial_rules.STATUS_ON_HAND:
            raise serial_rules.serial_rejection(
                f"Serial {serial} is already on hand for product {product.id}",
                serial=serial_numbers[index], index=index,
            )
        if status["status"] == serial_rules.STATUS_IN_WAREHOUSE:
            warnings.append({
                "serial_number": serial,
                "status": status["status"],
                "message": "Already recorded as received and not shipped or removed",
            })
    return received, warnings, mode


def _expected_serials(expected_attributes):
    values = dict(expected_attributes or {}).get("serial_numbers") or []
    if not isinstance(values, list):
        raise ValueError("Pre-advised serial_numbers must be a list")
    return [serial_rules.normalise_serial(value) for value in values]


def _expected_traceability(expected_attributes):
    expected = dict(expected_attributes or {})
    lot_code = _normalize_change_value(expected.get("lot_code"))
    attributes = dict(expected.get("attributes") or {})
    lot = None
    if lot_code:
        lot = {"lot_code": lot_code, "attributes": attributes}
    elif attributes:
        raise ValueError("Pre-advised lot attributes require a lot code")
    return {
        "expiry_date": _normalize_change_value(expected.get("expiry_date")),
        "lot": lot,
    }


def _traceability_values_match(expected, *, expiry_date=None, lot=None):
    expected_lot = expected.get("lot") or {}
    actual_lot = lot or {}
    return (
        _normalize_change_value(expected.get("expiry_date")) == _normalize_change_value(expiry_date)
        and _normalize_change_value(expected_lot.get("lot_code")) == _normalize_change_value(actual_lot.get("lot_code"))
        and dict(expected_lot.get("attributes") or {}) == dict(actual_lot.get("attributes") or {})
    )


def _lock_asn_serials(lines):
    """Serial locks precede the ASN line and stock locks, as for every serial writer."""
    requested = {str(row.get("shipment_line_id") or ""): row.get("serial_numbers") for row in (lines or [])}
    requested = {line_id: values for line_id, values in requested.items() if values}
    if not requested:
        return
    products = dict(
        db.session.query(InboundShipmentLine.id, InboundShipmentLine.product_id)
        .filter(InboundShipmentLine.id.in_(list(requested)))
        .all()
    )
    pairs = []
    for line_id, values in requested.items():
        for value in values:
            try:
                pairs.append((products.get(line_id), serial_rules.normalise_serial(value)))
            except ValueError:
                continue  # Rejected with its message when the line is received.
    serial_rules.lock_serial_pairs(db.session, [pair for pair in pairs if pair[0] is not None])


def receive_asn_container(
    *,
    container: str,
    location: str,
    lines: list = None,
    use_pre_advised_attributes: bool = True,
    allow_attribute_override: bool = False,
    allow_partial_receipt: bool = True,
    change_source: str = None,
    commit: bool = True,
    condition_code: str = "GOOD",
):
    """Receive all currently receivable lines on one ASN container atomically."""
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(db.session, f"Container received into {location}", location_ids=[location])
    normalized_container = _normalize_identifier(container)
    if normalized_container is None:
        raise ValueError("Container is required for ASN receiving")
    _lock_asn_serials(lines)

    container_lines = (
        db.session.query(InboundShipmentLine)
        .filter(db.func.upper(db.func.btrim(InboundShipmentLine.container_number)) == normalized_container)
        .order_by(InboundShipmentLine.id)
        .with_for_update()
        .all()
    )
    if not container_lines:
        raise ValueError("Container not found on an open ASN")

    shipment_ids = {line.inbound_shipment_id for line in container_lines}
    if len(shipment_ids) != 1:
        raise ValueError("Container is assigned to more than one inbound shipment")
    shipment = (
        db.session.query(InboundShipments)
        .filter(InboundShipments.id == next(iter(shipment_ids)))
        .with_for_update()
        .one()
    )
    shipment_status = str(shipment.status or "OPEN").upper()
    if shipment_status in {"CLOSED", "CANCELLED"}:
        raise ValueError("Container already received" if shipment_status == "CLOSED" else "Inbound shipment is cancelled")

    asn_line_count = (
        db.session.query(InboundShipmentLine)
        .filter(InboundShipmentLine.inbound_shipment_id == shipment.id)
        .filter(
            or_(
                InboundShipmentLine.container_number.is_(None),
                db.func.btrim(InboundShipmentLine.container_number) == "",
            )
        )
        .count()
    )
    if asn_line_count:
        raise ValueError("Container is not part of a fully pre-advised ASN")

    receivable_lines = [
        line
        for line in container_lines
        if str(line.status or "OPEN").upper() in RECEIVABLE_SHIPMENT_LINE_STATUSES
    ]
    if not receivable_lines:
        raise ValueError("Container already received")

    linked_order_line_ids = sorted(
        {line.inbound_order_line_id for line in receivable_lines if line.inbound_order_line_id}
    )
    if linked_order_line_ids:
        (
            db.session.query(InboundOrderLines)
            .filter(InboundOrderLines.id.in_(linked_order_line_ids))
            .order_by(InboundOrderLines.id)
            .with_for_update()
            .all()
        )

    requested_by_id = {str(row.get("shipment_line_id") or ""): row for row in (lines or [])}
    if requested_by_id and set(requested_by_id) != {line.id for line in receivable_lines}:
        raise ValueError("ASN receipt must include every open line assigned to the container")

    receipts = []
    try:
        for line in receivable_lines:
            already_received = _get_total_received_for_shipment_line(line.id)
            remaining = int(line.expected_quantity or 0) - already_received
            if remaining <= 0:
                line.status = "CLOSED"
                continue

            requested = requested_by_id.get(line.id, {})
            quantity = whole_quantity(requested.get("quantity", remaining), "quantity")
            if not allow_partial_receipt and quantity != remaining:
                raise ValueError(f"Line {line.id} must receive its full remaining quantity of {remaining}")

            expected_traceability = _expected_traceability(line.expected_attributes)
            expected_serial_keys = {serial_rules.serial_key(s) for s in _expected_serials(line.expected_attributes)}
            requested_serials = requested.get("serial_numbers")
            unexpected_serials = []
            if expected_serial_keys and requested_serials:
                normalised_requested = serial_rules.normalise_serials(requested_serials, product_id=line.product_id)
                unexpected_indexes = [
                    index for index, serial in enumerate(normalised_requested)
                    if serial_rules.serial_key(serial) not in expected_serial_keys
                ]
                unexpected_serials = [normalised_requested[index] for index in unexpected_indexes]
                if unexpected_serials and not allow_attribute_override:
                    message = f"Serials not pre-advised on line {line.id}: {', '.join(unexpected_serials)}"
                    raise serial_rules.SerialValidationError(message, [
                        {"index": index, "serial": requested_serials[index], "message": "Not pre-advised on the ASN",
                         "shipment_line_id": line.id}
                        for index in unexpected_indexes
                    ])
            requested_expiry = requested.get("expiry_date")
            requested_lot = requested.get("lot")
            if use_pre_advised_attributes and requested_expiry is None:
                requested_expiry = expected_traceability["expiry_date"]
            if use_pre_advised_attributes and requested_lot is None:
                requested_lot = expected_traceability["lot"]
            has_expected_values = bool(expected_traceability["expiry_date"] or expected_traceability["lot"])
            if has_expected_values and not allow_attribute_override and not _traceability_values_match(
                expected_traceability,
                expiry_date=requested_expiry,
                lot=requested_lot,
            ):
                raise ValueError(f"Pre-advised attributes do not match line {line.id}")

            try:
                receipt = receive(
                    product_id=line.product_id,
                    quantity=quantity,
                    location=location,
                    shipment_line_id=line.id,
                    inbound_order_line_id=line.inbound_order_line_id,
                    owner_id=line.owner_id,
                    container=container,
                    expiry_date=requested_expiry,
                    lot=requested_lot,
                    condition_code=requested.get("condition_code", condition_code),
                    serial_numbers=requested_serials,
                    receipt_type="ASN",
                    allow_create_container_if_missing=True,
                    change_source=change_source or "engine.receive.receive_asn_container",
                    commit=False,
                )
            except serial_rules.SerialValidationError as error:
                for entry in error.serial_errors:
                    entry.setdefault("shipment_line_id", line.id)
                raise
            receipt.received_attributes = {
                **dict(receipt.received_attributes or {}),
                "expected": dict(line.expected_attributes or {}),
                "overridden": bool(
                    (
                        has_expected_values
                        and not _traceability_values_match(
                            expected_traceability,
                            expiry_date=requested_expiry,
                            lot=requested_lot,
                        )
                    )
                    or unexpected_serials
                ),
            }
            if unexpected_serials:
                receipt.received_attributes["unexpected_serial_numbers"] = unexpected_serials
            receipts.append(receipt)

        remaining_open = any(
            str(line.status or "OPEN").upper() in RECEIVABLE_SHIPMENT_LINE_STATUSES
            for line in shipment.lines
        )
        if not remaining_open:
            shipment.status = "CLOSED"
        if commit:
            db.session.commit()
        else:
            db.session.flush()
        return receipts
    except Exception:
        db.session.rollback()
        raise


def _resolve_shipment_line_for_legacy_receive(shipment_ref: str, product_id: str, owner_id: str = None):
    shipment = (
        db.session.query(InboundShipments)
        .filter(InboundShipments.reference == shipment_ref)
        .first()
    )
    if shipment is None:
        raise ValueError("Delivery reference not found")

    shipment_lines = (
        db.session.query(InboundShipmentLine)
        .filter(
            InboundShipmentLine.inbound_shipment_id == shipment.id,
            InboundShipmentLine.product_id == product_id,
        )
    )
    if owner_id:
        shipment_lines = shipment_lines.filter(InboundShipmentLine.owner_id == owner_id)
    shipment_lines = shipment_lines.all()
    if not shipment_lines:
        raise ValueError("SKU not on delivery")
    if len(shipment_lines) > 1:
        raise ValueError("Multiple shipment lines found for this product. Receive using shipment_line_id.")
    return shipment_lines[0]


def receive_by_inbound_shipment(
    product_id: str,
    quantity: int,
    shipment_ref: str,
    location: str,
    owner_id: str = None,
    container: str = None,
    expiry_date = None,
    lot: dict = None,
    change_source: str = None,
    reason_code: str = None,
):
    shipment_line = _resolve_shipment_line_for_legacy_receive(shipment_ref, product_id, owner_id=owner_id)
    receive(
        product_id=product_id,
        quantity=quantity,
        location=location,
        shipment_line_id=shipment_line.id,
        owner_id=owner_id,
        container=container,
        expiry_date=expiry_date,
        lot=lot,
        receipt_type="SHIPMENT",
        change_source=change_source or 'engine.receive.receive_by_inbound_shipment',
        reason_code=reason_code,
    )

def receive_by_purchase_order(
    product_id: str,
    quantity: int,
    purchase_order_line_id: str,
    location: str,
    owner_id: str = None,
    container: str = None,
    expiry_date = None,
    lot: dict = None,
    change_source: str = None,
    reason_code: str = None,
):
    receive(
        product_id=product_id,
        quantity=quantity,
        location=location,
        purchase_order_line_id=purchase_order_line_id,
        owner_id=owner_id,
        container=container,
        expiry_date=expiry_date,
        lot=lot,
        receipt_type="PO",
        change_source=change_source or 'engine.receive.receive_by_purchase_order',
        reason_code=reason_code,
    )


def receive_by_inbound_order(
    product_id: str,
    quantity: int,
    inbound_order_line_id: str,
    location: str,
    owner_id: str = None,
    container: str = None,
    expiry_date = None,
    lot: dict = None,
    change_source: str = None,
    reason_code: str = None,
):
    receive(
        product_id=product_id,
        quantity=quantity,
        location=location,
        inbound_order_line_id=inbound_order_line_id,
        owner_id=owner_id,
        container=container,
        expiry_date=expiry_date,
        lot=lot,
        receipt_type="PO",
        change_source=change_source or 'engine.receive.receive_by_inbound_order',
        reason_code=reason_code,
    )


def receive_blind(
    product_id: str,
    quantity: int,
    location: str,
    owner_id: str = None,
    container: str = None,
    expiry_date = None,
    lot: dict = None,
    change_source: str = None,
    reason_code: str = None,
):
    receive(
        product_id=product_id,
        quantity=quantity,
        location=location,
        owner_id=owner_id,
        container=container,
        expiry_date=expiry_date,
        lot=lot,
        receipt_type="BLIND",
        change_source=change_source or 'engine.receive.receive_blind',
        reason_code=reason_code,
    )
