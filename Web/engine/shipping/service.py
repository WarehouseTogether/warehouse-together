from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Set
from uuid import uuid4
from sqlalchemy import or_

from Web.audit import set_inventory_audit_action
from Web.database import db
from Web.models import (
    Allocations,
    Containers,
    Inventory,
    Locations,
    LocationTypes,
    Orders,
    Orderlines,
    OutboundShipmentLines,
    OutboundShipments,
    TaskDetail, TaskHeader, WaveOrderlines,
)
from Web.engine.inventory.service import (
    ACTIVE_ALLOCATION_STATUSES,
    COMMITTED_STATUS,
    _sum_active_allocations,
    _lock_move_locations,
    _collect_descendant_container_ids,
)
from Web.engine.location_lock import assert_location_allows_out
from Web.engine.inventory.retirement import retire_inventory_row
from Web.engine.lifecycle import recompute_for_orderlines as _lifecycle_recompute_for_orderlines


def _safe_recompute_for_orderlines(orderline_ids):
    """Fail-soft wrapper. Shipping must never fail because the derived status
    label could not be refreshed - the inventory and shipment writes have
    already happened by the time we reach this hook."""
    try:
        # A savepoint, so a database error here can't abort the caller's transaction.
        with db.session.begin_nested():
            _lifecycle_recompute_for_orderlines(orderline_ids)
    except Exception:  # pragma: no cover - defensive only
        try:
            from logging import getLogger

            getLogger(__name__).warning(
                "Lifecycle recompute after shipping changes failed (non-fatal)",
                exc_info=True,
            )
        except Exception:
            pass


recompute_for_orderlines = _safe_recompute_for_orderlines


OPEN_SHIPMENT_STATUSES = {"OPEN"}
TERMINAL_SHIPMENT_STATUSES = {"SHIPPED", "CANCELLED"}
OPEN_SHIPMENT_LINE_STATUS = "OPEN"
SHIPPED_SHIPMENT_LINE_STATUS = "SHIPPED"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_container_ids(container_ids: Iterable[str]) -> List[str]:
    normalized: List[str] = []
    seen: Set[str] = set()
    for raw_value in container_ids:
        container_id = _normalize_text(raw_value)
        if not container_id or container_id in seen:
            continue
        seen.add(container_id)
        normalized.append(container_id)
    return normalized


def _effective_inventory_attributes(row: Inventory) -> Dict:
    lot = getattr(row, "lot", None)
    if lot is not None:
        lot_attributes = getattr(lot, "attributes", None)
        if lot_attributes is not None:
            return dict(lot_attributes)
    return {}


def _orderline_client_id(orderline: Orderlines) -> Optional[str]:
    order = getattr(orderline, "order", None)
    if order is not None:
        return getattr(order, "client_id", None)
    if getattr(orderline, "order_id", None) is None:
        return None
    order = db.session.query(Orders).filter(Orders.id == orderline.order_id).first()
    return getattr(order, "client_id", None) if order is not None else None


def _require_open_shipment(shipment_id: str) -> OutboundShipments:
    shipment = (
        db.session.query(OutboundShipments)
        .with_for_update()
        .filter(OutboundShipments.id == shipment_id)
        .first()
    )
    if shipment is None:
        raise ValueError("Outbound shipment not found")
    if shipment.status not in OPEN_SHIPMENT_STATUSES:
        raise ValueError(f"Outbound shipment is not open (status={shipment.status})")
    return shipment


def _expand_container_hierarchy(root_container_ids: Iterable[str]) -> Dict[str, str]:
    session = db.session
    normalized_roots = _normalize_container_ids(root_container_ids)
    if not normalized_roots:
        raise ValueError("At least one container ID is required")

    root_by_container_id: Dict[str, str] = {}
    for root_container_id in normalized_roots:
        container = session.query(Containers).filter(Containers.id == root_container_id).first()
        if container is None:
            raise ValueError(f"Container {root_container_id} not found")

        frontier = [root_container_id]
        while frontier:
            next_frontier: List[str] = []
            for container_id in frontier:
                root_by_container_id.setdefault(container_id, root_container_id)

            child_rows = (
                session.query(Containers.id)
                .filter(Containers.parent_container_id.in_(frontier))
                .all()
            )
            for (child_id,) in child_rows:
                if child_id in root_by_container_id:
                    continue
                root_by_container_id[child_id] = root_container_id
                next_frontier.append(child_id)
            frontier = next_frontier

    return root_by_container_id


def _active_allocations_by_inventory(inventory_ids: Iterable[int]) -> Dict[int, List[Allocations]]:
    inventory_id_values = [int(inventory_id) for inventory_id in inventory_ids]
    if not inventory_id_values:
        return {}

    allocation_rows = (
        db.session.query(Allocations)
        .filter(
            Allocations.inventory_id.in_(inventory_id_values),
            Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
        )
        .order_by(Allocations.id.asc())
        .all()
    )

    rows_by_inventory: Dict[int, List[Allocations]] = {}
    for allocation in allocation_rows:
        rows_by_inventory.setdefault(int(allocation.inventory_id), []).append(allocation)
    return rows_by_inventory


def _validate_ship_from_location(inventory_row: Inventory) -> None:
    from Web.engine.inventory.conditions import assert_fulfillable
    assert_fulfillable(db.session, inventory_row, operation="load or dispatch stock")
    if not inventory_row.location_id:
        raise ValueError(f"Inventory row {inventory_row.id} has no location and cannot be shipped")

    location = (
        db.session.query(Locations)
        .filter(Locations.id == inventory_row.location_id)
        .first()
    )
    if location is None:
        raise ValueError(
            f"Inventory row {inventory_row.id} is in unknown location {inventory_row.location_id}"
        )

    location_type = (
        db.session.query(LocationTypes)
        .filter(LocationTypes.id == location.location_type_id)
        .first()
    )
    if location_type is None:
        raise ValueError(
            f"Location {location.id} has unknown location type {location.location_type_id}"
        )
    if not bool(location_type.ship_from):
        raise ValueError(
            f"Inventory row {inventory_row.id} is in location {location.id}, "
            f"whose type {location_type.id} is not ship-enabled"
        )


def create_outbound_shipment(
    *,
    reference: str,
    shipment_type: Optional[str] = None,
    carrier: Optional[str] = None,
    service_level: Optional[str] = None,
    tracking_reference: Optional[str] = None,
    notes: Optional[str] = None,
    auto_commit: bool = True,
) -> OutboundShipments:
    normalized_reference = _normalize_text(reference)
    if not normalized_reference:
        raise ValueError("reference is required")

    existing = (
        db.session.query(OutboundShipments)
        .filter(OutboundShipments.reference == normalized_reference)
        .first()
    )
    if existing is not None:
        raise ValueError(f"Outbound shipment reference '{normalized_reference}' already exists")

    shipment = OutboundShipments(
        id=str(uuid4()),
        reference=normalized_reference,
        type=_normalize_text(shipment_type),
        status="OPEN",
        carrier=_normalize_text(carrier),
        service_level=_normalize_text(service_level),
        tracking_reference=_normalize_text(tracking_reference),
        notes=_normalize_text(notes),
    )
    db.session.add(shipment)
    if auto_commit:
        db.session.commit()
    else:
        db.session.flush()
    return shipment


def update_outbound_shipment(
    shipment_id: str,
    *,
    reference: Optional[str] = None,
    shipment_type: Optional[str] = None,
    status: Optional[str] = None,
    carrier: Optional[str] = None,
    service_level: Optional[str] = None,
    tracking_reference: Optional[str] = None,
    notes: Optional[str] = None,
    expected_version: Optional[int] = None,
    auto_commit: bool = True,
) -> OutboundShipments:
    shipment = (
        db.session.query(OutboundShipments)
        .with_for_update()
        .filter(OutboundShipments.id == shipment_id)
        .first()
    )
    if shipment is None:
        raise ValueError("Outbound shipment not found")
    if shipment.status == "SHIPPED":
        raise ValueError("Shipped outbound shipments cannot be updated")
    if shipment.journey and shipment.journey.status not in {"PLANNED", "RELEASED", "CANCELLED"}:
        raise ValueError(
            f"Journey-controlled shipment cannot be updated while journey status is {shipment.journey.status}"
        )
    if expected_version is not None and int(shipment.version or 1) != int(expected_version):
        raise ValueError(
            "Outbound shipment changed since it was loaded "
            f"(expected version {expected_version}, current version {shipment.version})"
        )

    if reference is not None:
        normalized_reference = _normalize_text(reference)
        if not normalized_reference:
            raise ValueError("reference cannot be blank")
        existing = (
            db.session.query(OutboundShipments)
            .filter(
                OutboundShipments.reference == normalized_reference,
                OutboundShipments.id != shipment.id,
            )
            .first()
        )
        if existing is not None:
            raise ValueError(f"Outbound shipment reference '{normalized_reference}' already exists")
        shipment.reference = normalized_reference

    if shipment_type is not None:
        shipment.type = _normalize_text(shipment_type)
    if status is not None:
        normalized_status = str(status).strip().upper()
        if normalized_status not in {"OPEN", "CANCELLED"}:
            raise ValueError("status must be OPEN or CANCELLED")
        if normalized_status == "CANCELLED" and shipment.journey_id:
            raise ValueError("Remove the shipment from its journey before cancelling it")
        if normalized_status == "CANCELLED":
            open_line_count = (
                db.session.query(OutboundShipmentLines.id)
                .filter(
                    OutboundShipmentLines.outbound_shipment_id == shipment.id,
                    OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
                )
                .first()
            )
            if open_line_count is not None:
                raise ValueError("Cannot cancel an outbound shipment while it still has open lines")
        shipment.status = normalized_status
    if carrier is not None:
        shipment.carrier = _normalize_text(carrier)
    if service_level is not None:
        shipment.service_level = _normalize_text(service_level)
    if tracking_reference is not None:
        shipment.tracking_reference = _normalize_text(tracking_reference)
    if notes is not None:
        shipment.notes = _normalize_text(notes)

    shipment.version = int(shipment.version or 1) + 1
    if auto_commit:
        db.session.commit()
    else:
        db.session.flush()
    return shipment


def _lock_shippable_orders(orderline_ids: Iterable[str]) -> Set[str]:
    """Hold cancellation's order lock until registration/dispatch commits."""
    from Web.engine.waves.demand import lock_line_commitments

    line_ids = sorted({line_id for line_id in orderline_ids if line_id})
    lock_line_commitments(db.session, line_ids)
    orders = (
        db.session.query(Orders)
        .join(Orderlines, Orderlines.order_id == Orders.id)
        .filter(Orderlines.id.in_(line_ids))
        .order_by(Orders.id)
        .with_for_update(of=Orders)
        .populate_existing()
        .all()
    )
    for order in orders:
        if order.cancelled_at is not None or str(order.status or "").strip().upper() == "CANCELLED":
            raise ValueError(f"Cancelled order {order.id} cannot be registered or dispatched")
        if order.held_at is not None:
            raise ValueError(f"Order {order.id} is on hold and cannot be shipped: {order.hold_reason or 'no reason given'}")
    return {order.id for order in orders}


def _assert_picks_finished(allocation_ids, container_ids):
    unfinished = db.session.query(TaskDetail.id).join(TaskHeader).filter(
        TaskHeader.task_type == "PICK", TaskHeader.status != "CANCELLED",
        TaskDetail.status.notin_(["COMPLETE", "CANCELLED", "SHORT"]),
        or_(TaskDetail.allocation_id.in_(allocation_ids), TaskHeader.container_id.in_(container_ids),
            TaskDetail.to_container_id.in_(container_ids)),
    ).first()
    if unfinished:
        raise ValueError("Complete the outstanding pick work in these containers before shipping")


def add_lines_from_containers(
    shipment_id: str,
    *,
    container_ids: Iterable[str],
    strict: bool = True,
    allow_journey_controlled: bool = False,
    auto_commit: bool = True,
) -> Dict[str, int]:
    shipment = _require_open_shipment(shipment_id)
    if shipment.journey_id and not allow_journey_controlled:
        raise ValueError("Journey-controlled shipments must be loaded through directed loading")
    root_by_container_id = _expand_container_hierarchy(container_ids)
    container_id_values = list(root_by_container_id.keys())

    planned_orderline_ids = [
        line_id for (line_id,) in db.session.query(Allocations.orderline_id)
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(Inventory.container_id.in_(container_id_values), Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)))
        .all()
    ]
    shippable_order_ids = _lock_shippable_orders(planned_orderline_ids)
    inventory_rows = (
        db.session.query(Inventory)
        .with_for_update()
        .populate_existing()
        .filter(Inventory.container_id.in_(container_id_values))
        .order_by(Inventory.id.asc())
        .all()
    )
    if not inventory_rows:
        raise ValueError("No inventory found in the supplied container hierarchy")

    for row in inventory_rows:
        _validate_ship_from_location(row)

    inventory_ids = [int(row.id) for row in inventory_rows]
    allocations_by_inventory = _active_allocations_by_inventory(inventory_ids)
    selected_allocations = [row for rows in allocations_by_inventory.values() for row in rows]
    _assert_picks_finished([row.id for row in selected_allocations], container_id_values)
    for allocation in selected_allocations:
        if allocation.wave_assignment_id is not None:
            assignment = db.session.get(WaveOrderlines, allocation.wave_assignment_id)
            if assignment is None or assignment.orderline_id != allocation.orderline_id:
                raise ValueError("Stock assignment does not match its order line")
            if allocation.status != COMMITTED_STATUS:
                raise ValueError("Wave stock must be picked before it can be shipped")

    if strict:
        for row in inventory_rows:
            active_allocations = allocations_by_inventory.get(int(row.id), [])
            active_qty = sum(int(allocation.quantity or 0) for allocation in active_allocations)
            if active_qty <= 0:
                raise ValueError(
                    f"Container hierarchy includes inventory row {row.id} with no allocated stock"
                )
            unallocated_qty = max(0, int(row.quantity or 0) - active_qty)
            if unallocated_qty > 0:
                raise ValueError(
                    f"Container hierarchy includes inventory row {row.id} with unallocated quantity {unallocated_qty}"
                )

    existing_lines = (
        db.session.query(OutboundShipmentLines)
        .filter(OutboundShipmentLines.allocation_id.in_([
            allocation.id
            for allocation_rows in allocations_by_inventory.values()
            for allocation in allocation_rows
        ]))
        .all()
    )
    existing_by_allocation_id = {int(line.allocation_id): line for line in existing_lines}

    batch_client_ids: Set[str] = set()
    existing_shipment_client_ids = {
        str(client_id)
        for (client_id,) in (
            db.session.query(Orders.client_id)
            .join(Orderlines, Orderlines.order_id == Orders.id)
            .join(OutboundShipmentLines, OutboundShipmentLines.orderline_id == Orderlines.id)
            .filter(OutboundShipmentLines.outbound_shipment_id == shipment.id)
            .distinct()
            .all()
        )
        if client_id is not None
    }
    if len(existing_shipment_client_ids) > 1:
        raise ValueError("Outbound shipment already contains lines from multiple clients")

    created_count = 0
    skipped_count = 0
    affected_orderline_ids: List[str] = []
    for row in inventory_rows:
        root_container_id = root_by_container_id.get(str(row.container_id or ""), str(row.container_id or ""))
        for allocation in allocations_by_inventory.get(int(row.id), []):
            if allocation.orderline is None or allocation.orderline.order_id not in shippable_order_ids:
                raise ValueError("The container's order allocations changed; refresh and register it again")
            existing_line = existing_by_allocation_id.get(int(allocation.id))
            if existing_line is not None:
                if existing_line.outbound_shipment_id == shipment.id:
                    skipped_count += 1
                    continue
                raise ValueError(
                    f"Allocation {allocation.id} is already linked to outbound shipment "
                    f"{existing_line.outbound_shipment_id}"
                )

            if not allocation.orderline_id or allocation.orderline is None:
                raise ValueError(f"Allocation {allocation.id} is not linked to an orderline")

            client_id = _orderline_client_id(allocation.orderline)
            if client_id is None:
                raise ValueError(f"Orderline {allocation.orderline_id} is missing its client_id")
            batch_client_ids.add(str(client_id))
            if len(batch_client_ids) > 1:
                raise ValueError("Cannot add lines from multiple clients to the same outbound shipment")
            if existing_shipment_client_ids and str(client_id) not in existing_shipment_client_ids:
                raise ValueError("Cannot mix clients on the same outbound shipment")

            db.session.add(
                OutboundShipmentLines(
                    id=str(uuid4()),
                    outbound_shipment_id=shipment.id,
                    allocation_id=allocation.id,
                    orderline_id=allocation.orderline_id,
                    wave_assignment_id=allocation.wave_assignment_id,
                    quantity=int(allocation.quantity or 0),
                    status=OPEN_SHIPMENT_LINE_STATUS,
                    source_inventory_id_snapshot=int(row.id),
                    source_location_id_snapshot=row.location_id,
                    source_container_id_snapshot=row.container_id,
                    root_container_id_snapshot=root_container_id or None,
                    order_id_snapshot=allocation.orderline.order_id,
                    product_id_snapshot=row.product_id,
                    receipt_id_snapshot=row.receipt_id,
                    lot_id_snapshot=row.lot_id,
                    lot_code_snapshot=row.lot.lot_code if row.lot is not None else None,
                    expiry_date_snapshot=row.expiry_date,
                    condition_code_snapshot=row.condition_code,
                    # Copied in every mode: the line, not the product's mode, carries the serial.
                    serial_number_snapshot=getattr(row, "serial_number", None),
                    attributes_snapshot=_effective_inventory_attributes(row),
                    owner_id_snapshot=row.owner_id,
                )
            )
            created_count += 1
            if allocation.orderline_id:
                affected_orderline_ids.append(allocation.orderline_id)

    if created_count == 0 and skipped_count == 0:
        raise ValueError("No shippable allocations were found in the supplied containers")

    # Refresh derived wave/order status before committing so packing/shipped
    # transitions are reflected on the same write.
    db.session.flush()
    if affected_orderline_ids:
        recompute_for_orderlines(affected_orderline_ids)

    if auto_commit:
        db.session.commit()
    else:
        db.session.flush()
    return {
        "shipment_id": shipment.id,
        "created_lines": created_count,
        "skipped_lines": skipped_count,
        "container_count": len(_normalize_container_ids(container_ids)),
    }


def delete_outbound_shipment_line(
    shipment_id: str,
    line_id: str,
    *,
    allow_journey_controlled: bool = False,
    auto_commit: bool = True,
) -> None:
    shipment = _require_open_shipment(shipment_id)
    if shipment.journey_id and not allow_journey_controlled:
        raise ValueError("Journey-controlled shipment lines must be removed through directed unloading")
    line = (
        db.session.query(OutboundShipmentLines)
        .with_for_update()
        .filter(
            OutboundShipmentLines.id == line_id,
            OutboundShipmentLines.outbound_shipment_id == shipment.id,
        )
        .first()
    )
    if line is None:
        raise ValueError("Outbound shipment line not found")
    if line.status == SHIPPED_SHIPMENT_LINE_STATUS:
        raise ValueError("Shipped outbound shipment lines cannot be removed")

    affected_orderline = line.orderline_id
    db.session.delete(line)
    db.session.flush()
    if affected_orderline:
        recompute_for_orderlines([affected_orderline])
    if auto_commit:
        db.session.commit()
    else:
        db.session.flush()


def remove_lines_from_container(
    shipment_id: str,
    container_id: str,
    *,
    allow_journey_controlled: bool = False,
    auto_commit: bool = True,
) -> Dict[str, int]:
    """Remove every open line created from one loaded root container."""
    shipment = _require_open_shipment(shipment_id)
    if shipment.journey_id and not allow_journey_controlled:
        raise ValueError("Journey-controlled shipment lines must be removed through directed unloading")
    root_container_id = _normalize_text(container_id)
    if not root_container_id:
        raise ValueError("container_id is required")

    lines = (
        db.session.query(OutboundShipmentLines)
        .with_for_update()
        .filter(
            OutboundShipmentLines.outbound_shipment_id == shipment.id,
            OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
            OutboundShipmentLines.root_container_id_snapshot == root_container_id,
        )
        .order_by(OutboundShipmentLines.id.asc())
        .all()
    )
    if not lines:
        raise ValueError("Container has no open lines on the outbound shipment")

    affected_orderline_ids = {line.orderline_id for line in lines if line.orderline_id}
    removed_quantity = sum(int(line.quantity or 0) for line in lines)
    for line in lines:
        db.session.delete(line)

    db.session.flush()
    if affected_orderline_ids:
        recompute_for_orderlines(affected_orderline_ids)

    if auto_commit:
        db.session.commit()
    else:
        db.session.flush()

    return {
        "shipment_id": shipment.id,
        "container_id": root_container_id,
        "removed_lines": len(lines),
        "removed_quantity": removed_quantity,
    }


def _set_orderline_shipped_flags(orderline_ids: Iterable[str]) -> None:
    orderline_id_values = [orderline_id for orderline_id in set(orderline_ids) if orderline_id]
    if not orderline_id_values:
        return

    shipped_by_orderline = {
        str(orderline_id): int(total_qty or 0)
        for orderline_id, total_qty in (
            db.session.query(
                OutboundShipmentLines.orderline_id,
                db.func.coalesce(db.func.sum(OutboundShipmentLines.quantity), 0),
            )
            .filter(
                OutboundShipmentLines.orderline_id.in_(orderline_id_values),
                OutboundShipmentLines.status == SHIPPED_SHIPMENT_LINE_STATUS,
            )
            .group_by(OutboundShipmentLines.orderline_id)
            .all()
        )
    }

    rows = (
        db.session.query(Orderlines)
        .filter(Orderlines.id.in_(orderline_id_values))
        .all()
    )
    for orderline in rows:
        shipped_qty = shipped_by_orderline.get(str(orderline.id), 0)
        orderline_qty = int(orderline.fulfilment_quantity or 0)
        orderline.is_shipped = orderline_qty > 0 and shipped_qty >= orderline_qty


def ship_outbound_shipment(
    shipment_id: str,
    *,
    tracking_reference: Optional[str] = None,
    shipped_at: Optional[datetime] = None,
    allow_journey_controlled: bool = False,
    auto_commit: bool = True,
) -> Dict[str, int]:
    shipment = db.session.query(OutboundShipments).filter_by(id=shipment_id).with_for_update().populate_existing().first()
    if shipment is None:
        raise ValueError("Outbound shipment not found")
    if shipment.status == "SHIPPED":
        if tracking_reference and shipment.tracking_reference != _normalize_text(tracking_reference):
            raise ValueError("Shipment was already dispatched with a different tracking reference")
        lines = db.session.query(OutboundShipmentLines).filter_by(outbound_shipment_id=shipment.id, status="SHIPPED").all()
        return {"shipment_id": shipment.id, "shipped_lines": len(lines),
                "shipped_quantity": sum(int(line.quantity) for line in lines)}
    if shipment.status not in OPEN_SHIPMENT_STATUSES:
        raise ValueError(f"Outbound shipment is not open (status={shipment.status})")
    if shipment.journey_id and not allow_journey_controlled:
        raise ValueError("Journey-controlled shipments must be shipped through journey dispatch")
    ship_time = shipped_at or _utcnow()
    set_inventory_audit_action(
        db.session,
        change_type="SHIPMENT",
        change_source="engine.shipping.ship_outbound_shipment",
        reason_code=None,
    )

    open_lines = (
        db.session.query(OutboundShipmentLines)
        .with_for_update()
        .filter(
            OutboundShipmentLines.outbound_shipment_id == shipment.id,
            OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
        )
        .order_by(OutboundShipmentLines.created_at.asc(), OutboundShipmentLines.id.asc())
        .all()
    )
    if not open_lines:
        raise ValueError("Outbound shipment has no open lines to ship")

    shippable_order_ids = _lock_shippable_orders(line.orderline_id for line in open_lines)
    if any(line.order_id_snapshot and line.order_id_snapshot not in shippable_order_ids for line in open_lines):
        raise ValueError("Shipment order references changed; refresh and register the stock again")

    # Registration snapshots identify the physical cartons being dispatched.
    # Lock their hierarchies so attachment cannot change them during dispatch.
    registered_hierarchies = {}
    root_ids = {
        line.root_container_id_snapshot or line.source_container_id_snapshot
        for line in open_lines
        if line.root_container_id_snapshot or line.source_container_id_snapshot
    }
    for root_id in sorted(root_ids):
        registered_hierarchies[root_id] = {
            root_id, *_collect_descendant_container_ids(db.session, root_id)
        }
    registered_container_ids = {cid for ids in registered_hierarchies.values() for cid in ids}

    # Match the hold/movement lock order: locations before allocations/stock.
    # Re-read the location policy while locked so a hold applied after carton
    # registration remains authoritative at dispatch.
    allocation_ids = [int(line.allocation_id) for line in open_lines]
    _assert_picks_finished(allocation_ids, registered_container_ids)
    dispatch_location_ids = {
        location_id for (location_id,) in (
            db.session.query(Inventory.location_id)
            .join(Allocations, Allocations.inventory_id == Inventory.id)
            .filter(Allocations.id.in_(allocation_ids))
            .distinct()
            .all()
        ) if location_id is not None
    }
    _lock_move_locations(db.session, list(dispatch_location_ids))
    for location_id in sorted(dispatch_location_ids):
        assert_location_allows_out(db.session, location_id, operation="dispatch stock")
    allocations = {
        int(allocation.id): allocation
        for allocation in (
            db.session.query(Allocations)
            .with_for_update()
            .populate_existing()
            .filter(Allocations.id.in_(allocation_ids))
            .all()
        )
    }

    inventory_ids = [int(allocation.inventory_id) for allocation in allocations.values()]
    inventory_rows = {
        int(row.id): row
        for row in (
            db.session.query(Inventory)
            .with_for_update()
            .populate_existing()
            .filter(or_(Inventory.id.in_(inventory_ids), Inventory.container_id.in_(registered_container_ids)))
            .order_by(Inventory.id)
            .all()
        )
    }

    affected_orderline_ids: List[str] = []
    shipped_line_count = 0
    shipped_quantity = 0
    registered_quantity_by_inventory = {}

    for line in open_lines:
        allocation = allocations.get(int(line.allocation_id))
        if allocation is None:
            raise ValueError(f"Allocation {line.allocation_id} not found")
        if (allocation.orderline_id != line.orderline_id
                or allocation.wave_assignment_id != line.wave_assignment_id):
            raise ValueError("Shipment allocation ownership changed; register its stock again")
        if allocation.wave_assignment_id is not None and allocation.status != COMMITTED_STATUS:
            raise ValueError("Wave stock must be picked before dispatch")
        if allocation.status not in ACTIVE_ALLOCATION_STATUSES:
            raise ValueError(
                f"Allocation {allocation.id} is not active and cannot be shipped (status={allocation.status})"
            )
        if int(allocation.quantity or 0) != int(line.quantity or 0):
            raise ValueError(
                f"Allocation {allocation.id} quantity has changed since it was added to the shipment"
            )

        inventory_row = inventory_rows.get(int(allocation.inventory_id))
        if inventory_row is None:
            raise ValueError(f"Inventory row {allocation.inventory_id} not found for allocation {allocation.id}")
        if inventory_row.container_id != line.source_container_id_snapshot:
            raise ValueError(
                f"Allocation {allocation.id} container has changed since it was added to the shipment; "
                "remove and register the current carton before dispatch"
            )
        if (
            line.root_container_id_snapshot
            and inventory_row.container_id not in registered_hierarchies[line.root_container_id_snapshot]
        ):
            raise ValueError(
                f"Allocation {allocation.id} is no longer in its registered root container; "
                "remove and register the current carton before dispatch"
            )
        if inventory_row.location_id not in dispatch_location_ids:
            raise ValueError("Shipment stock location changed during dispatch; refresh and try again")
        _validate_ship_from_location(inventory_row)

        line_qty = int(line.quantity or 0)
        if line_qty <= 0:
            raise ValueError(f"Shipment line {line.id} has invalid quantity {line_qty}")
        if int(inventory_row.quantity or 0) < line_qty:
            raise ValueError(
                f"Inventory row {inventory_row.id} does not have enough stock to ship allocation {allocation.id}"
            )

        registered_quantity_by_inventory[inventory_row.id] = (
            registered_quantity_by_inventory.get(inventory_row.id, 0) + line_qty
        )

    # A physical carton leaves as a whole. Include every current stock layer,
    # not just the allocations that existed when it was registered. Keep the
    # hierarchy locks until commit so content writers cannot race this check.
    for inventory_row in inventory_rows.values():
        if int(inventory_row.quantity or 0) != registered_quantity_by_inventory.get(inventory_row.id, 0):
            raise ValueError(
                "Container contents changed or include stock not registered on this shipment; "
                "remove and register the complete carton before dispatch"
            )

    for line in open_lines:
        allocation = allocations[int(line.allocation_id)]
        inventory_row = inventory_rows[int(allocation.inventory_id)]
        line_qty = int(line.quantity)
        inventory_row.quantity = int(inventory_row.quantity or 0) - line_qty
        inventory_row.last_moved = ship_time

        line.condition_code_snapshot = inventory_row.condition_code
        line.serial_number_snapshot = getattr(inventory_row, "serial_number", None)
        line.status = SHIPPED_SHIPMENT_LINE_STATUS
        line.shipped_at = ship_time

        affected_orderline_ids.append(line.orderline_id)
        shipped_line_count += 1
        shipped_quantity += line_qty

    task_details = (
        db.session.query(TaskDetail)
        .with_for_update()
        .filter(TaskDetail.allocation_id.in_(allocation_ids))
        .all()
    )
    for task_detail in task_details:
        task_detail.allocation_id = None

    for allocation in allocations.values():
        db.session.delete(allocation)

    shipment.tracking_reference = _normalize_text(tracking_reference) or shipment.tracking_reference
    shipment.status = "SHIPPED"
    shipment.shipped_at = ship_time

    db.session.flush()

    for inventory_row in inventory_rows.values():
        remaining_active_qty = _sum_active_allocations(db.session, int(inventory_row.id))
        if int(inventory_row.quantity or 0) < int(remaining_active_qty or 0):
            raise ValueError(
                f"Shipping would leave inventory row {inventory_row.id} below its remaining allocated quantity"
            )
        if int(inventory_row.quantity or 0) == 0 and int(remaining_active_qty or 0) == 0:
            retire_inventory_row(db.session, inventory_row)

    _set_orderline_shipped_flags(affected_orderline_ids)

    # Recompute derived wave/order status from the new shipment-line state. The
    # service layer commits, so the lifecycle update rides along on this same
    # transaction.
    if affected_orderline_ids:
        recompute_for_orderlines(affected_orderline_ids)

    if auto_commit:
        db.session.commit()
    else:
        db.session.flush()

    return {
        "shipment_id": shipment.id,
        "shipped_lines": shipped_line_count,
        "shipped_quantity": shipped_quantity,
    }
