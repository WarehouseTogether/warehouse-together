from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Set
from uuid import uuid4

from sqlalchemy import func, or_

from Web.database import db
from Web.models import (
    Allocations,
    Containers,
    Inventory,
    Journeys,
    Locations,
    LocationTypes,
    Orders,
    Orderlines,
    OutboundShipmentLines,
    OutboundShipments,
    TaskDetail,
    TaskHeader,
)
from Web.engine.inventory.service import move_container
from Web.engine.shipping.service import (
    OPEN_SHIPMENT_LINE_STATUS,
    add_lines_from_containers,
    remove_lines_from_container,
    ship_outbound_shipment,
)


JOURNEY_STATUSES = {"PLANNED", "RELEASED", "LOADING", "LOADED", "DISPATCHED", "CANCELLED"}
DOCK_ASSIGNMENT_STATUSES = {"UNASSIGNED", "PROVISIONAL", "CONFIRMED"}
ACTIVE_TASK_STATUSES = {"PLANNED", "RELEASED", "ASSIGNED", "IN_PROGRESS", "IN PROGRESS", "PARTIAL"}
EDITABLE_JOURNEY_STATUSES = {"PLANNED", "RELEASED"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _text(value) -> Optional[str]:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def _unique_ids(values: Optional[Iterable[str]]) -> List[str]:
    result: List[str] = []
    seen: Set[str] = set()
    for value in values or []:
        normalized = _text(value)
        if normalized and normalized not in seen:
            result.append(normalized)
            seen.add(normalized)
    return result


def _require_journey(journey_id: str, *, lock: bool = False) -> Journeys:
    query = db.session.query(Journeys)
    if lock:
        query = query.with_for_update()
    journey = query.filter(Journeys.id == journey_id).first()
    if journey is None:
        raise ValueError("Journey not found")
    return journey


def _require_open_shipment(shipment_id: str, *, lock: bool = False) -> OutboundShipments:
    query = db.session.query(OutboundShipments)
    if lock:
        query = query.with_for_update()
    shipment = query.filter(OutboundShipments.id == shipment_id).first()
    if shipment is None:
        raise ValueError("Outbound shipment not found")
    if str(shipment.status or "").upper() != "OPEN":
        raise ValueError(f"Outbound shipment is not open (status={shipment.status})")
    return shipment


def _check_version(record, expected_version: Optional[int], label: str) -> None:
    if expected_version is None:
        return
    if int(record.version or 1) != int(expected_version):
        raise ValueError(
            f"{label} changed since it was loaded "
            f"(expected version {expected_version}, current version {record.version})"
        )


def _validate_dock(location_id: Optional[str], assignment_status: str) -> Optional[Locations]:
    if not location_id:
        if assignment_status != "UNASSIGNED":
            raise ValueError("A provisional or confirmed dock assignment requires dock_location_id")
        return None

    location = db.session.query(Locations).filter(Locations.id == location_id).first()
    if location is None:
        raise ValueError("Dock location not found")
    location_type = (
        db.session.query(LocationTypes)
        .filter(LocationTypes.id == location.location_type_id)
        .first()
    )
    if location_type is None:
        raise ValueError("Dock location has no valid location type")
    if assignment_status == "CONFIRMED":
        if not bool(location_type.ship_from):
            raise ValueError("A confirmed dock must use a ship-enabled location type")
        if bool(location_type.explode_container):
            raise ValueError("A confirmed dock cannot explode containers")
    return location


def create_journey(
    *,
    reference: str,
    planned_departure=None,
    carrier: Optional[str] = None,
    vehicle_reference: Optional[str] = None,
    trailer_reference: Optional[str] = None,
    dock_location_id: Optional[str] = None,
    dock_assignment_status: Optional[str] = None,
    dock_assignment_source: Optional[str] = None,
) -> Journeys:
    normalized_reference = _text(reference)
    if not normalized_reference:
        raise ValueError("reference is required")
    if db.session.query(Journeys.id).filter(Journeys.reference == normalized_reference).first():
        raise ValueError(f"Journey reference '{normalized_reference}' already exists")

    normalized_dock = _text(dock_location_id)
    normalized_dock_status = str(
        dock_assignment_status or ("PROVISIONAL" if normalized_dock else "UNASSIGNED")
    ).strip().upper()
    if normalized_dock_status not in DOCK_ASSIGNMENT_STATUSES:
        raise ValueError(f"Invalid dock assignment status: {normalized_dock_status}")
    _validate_dock(normalized_dock, normalized_dock_status)

    journey = Journeys(
        id=str(uuid4()),
        reference=normalized_reference,
        status="PLANNED",
        planned_departure=planned_departure,
        carrier=_text(carrier),
        vehicle_reference=_text(vehicle_reference),
        trailer_reference=_text(trailer_reference),
        dock_location_id=normalized_dock,
        dock_assignment_status=normalized_dock_status,
        dock_assignment_source=_text(dock_assignment_source),
        dock_assigned_at=_now() if normalized_dock else None,
        version=1,
    )
    db.session.add(journey)
    db.session.commit()
    return journey


def update_journey(
    journey_id: str,
    *,
    values: Dict,
    expected_version: Optional[int] = None,
) -> Journeys:
    journey = _require_journey(journey_id, lock=True)
    _check_version(journey, expected_version, "Journey")
    if journey.status not in EDITABLE_JOURNEY_STATUSES:
        raise ValueError(f"Journey cannot be edited while status is {journey.status}")

    changed = False
    if "reference" in values:
        reference = _text(values.get("reference"))
        if not reference:
            raise ValueError("reference cannot be blank")
        duplicate = (
            db.session.query(Journeys.id)
            .filter(Journeys.reference == reference, Journeys.id != journey.id)
            .first()
        )
        if duplicate:
            raise ValueError(f"Journey reference '{reference}' already exists")
        if journey.reference != reference:
            journey.reference = reference
            changed = True

    for field in ("planned_departure", "carrier", "vehicle_reference", "trailer_reference"):
        if field not in values:
            continue
        value = values.get(field)
        if field != "planned_departure":
            value = _text(value)
        if getattr(journey, field) != value:
            setattr(journey, field, value)
            changed = True

    if "dock_location_id" in values or "dock_assignment_status" in values:
        dock_location_id = _text(values.get("dock_location_id", journey.dock_location_id))
        default_status = "PROVISIONAL" if dock_location_id else "UNASSIGNED"
        dock_status = str(values.get("dock_assignment_status", default_status)).strip().upper()
        if dock_status not in DOCK_ASSIGNMENT_STATUSES:
            raise ValueError(f"Invalid dock assignment status: {dock_status}")
        _validate_dock(dock_location_id, dock_status)
        if journey.dock_location_id != dock_location_id or journey.dock_assignment_status != dock_status:
            journey.dock_location_id = dock_location_id
            journey.dock_assignment_status = dock_status
            journey.dock_assignment_source = _text(values.get("dock_assignment_source"))
            journey.dock_assigned_at = _now() if dock_location_id else None
            changed = True

    if changed:
        journey.version = int(journey.version or 1) + 1
        journey.updated_at = _now()
    db.session.commit()
    return journey


def update_shipment_plan(
    shipment_id: str,
    *,
    values: Dict,
    expected_version: Optional[int] = None,
) -> OutboundShipments:
    shipment = _require_open_shipment(shipment_id, lock=True)
    _check_version(shipment, expected_version, "Outbound shipment")

    existing_line = (
        db.session.query(OutboundShipmentLines.id)
        .filter(OutboundShipmentLines.outbound_shipment_id == shipment.id)
        .first()
    )
    changed = False
    old_journey = shipment.journey

    if "journey_id" in values:
        journey_id = _text(values.get("journey_id"))
        if journey_id != shipment.journey_id:
            if existing_line:
                raise ValueError("A shipment with actual contents cannot change journey membership")
            if old_journey and old_journey.status not in EDITABLE_JOURNEY_STATUSES | {"CANCELLED"}:
                raise ValueError(f"Shipment cannot leave a journey in status {old_journey.status}")
            new_journey = _require_journey(journey_id, lock=True) if journey_id else None
            if new_journey and new_journey.status not in EDITABLE_JOURNEY_STATUSES:
                raise ValueError(f"Shipment cannot join a journey in status {new_journey.status}")
            shipment.journey = new_journey
            shipment.journey_id = journey_id
            changed = True

    scalar_fields = (
        "consignment_reference",
        "delivery_sequence",
        "consignee_name",
        "delivery_address",
        "delivery_window_start",
        "delivery_window_end",
    )
    for field in scalar_fields:
        if field not in values:
            continue
        value = values.get(field)
        if field in {"consignment_reference", "consignee_name", "delivery_address"}:
            value = _text(value)
        if field == "delivery_sequence" and value is not None:
            value = int(value)
            if value <= 0:
                raise ValueError("delivery_sequence must be greater than zero")
        if getattr(shipment, field) != value:
            if shipment.journey and shipment.journey.status not in EDITABLE_JOURNEY_STATUSES:
                raise ValueError(f"Shipment plan cannot change while journey status is {shipment.journey.status}")
            setattr(shipment, field, value)
            changed = True

    if (
        shipment.delivery_window_start
        and shipment.delivery_window_end
        and shipment.delivery_window_end < shipment.delivery_window_start
    ):
        raise ValueError("delivery_window_end cannot be before delivery_window_start")
    if shipment.journey_id and not shipment.delivery_sequence:
        raise ValueError("A journey shipment requires delivery_sequence")

    if changed:
        shipment.version = int(shipment.version or 1) + 1
        shipment.planned_at = shipment.planned_at or _now()
        shipment.updated_at = _now()
        if old_journey is not None and old_journey is not shipment.journey:
            old_journey.version = int(old_journey.version or 1) + 1
            old_journey.updated_at = _now()
        if shipment.journey:
            shipment.journey.version = int(shipment.journey.version or 1) + 1
            shipment.journey.updated_at = _now()
    db.session.commit()
    return shipment


def _root_container(container: Containers) -> Containers:
    current = container
    visited = {str(current.id)}
    while current.parent_container_id:
        parent_id = str(current.parent_container_id)
        if parent_id in visited:
            raise ValueError("Container hierarchy contains a cycle")
        visited.add(parent_id)
        parent = db.session.query(Containers).filter(Containers.id == parent_id).first()
        if parent is None:
            raise ValueError(f"Parent container {parent_id} not found")
        current = parent
    return current


def assert_container_not_loaded_on_journey(
    container_id: str,
    new_parent_container_id: Optional[str] = None,
    *,
    nowait: bool = False,
) -> None:
    """Prevent nesting changes that would alter a currently loaded journey unit."""
    root_ids: Set[str] = set()
    container = (
        db.session.query(Containers)
        .with_for_update(nowait=nowait)
        .populate_existing()
        .filter(Containers.id == container_id)
        .first()
    )
    if container is not None:
        root_ids.add(str(_root_container(container).id))
    if new_parent_container_id:
        parent = (
            db.session.query(Containers)
            .with_for_update(nowait=nowait)
            .populate_existing()
            .filter(Containers.id == new_parent_container_id)
            .first()
        )
        if parent is not None:
            root_ids.add(str(_root_container(parent).id))
    if not root_ids:
        return

    loaded = (
        db.session.query(OutboundShipmentLines.id)
        .join(
            OutboundShipments,
            OutboundShipments.id == OutboundShipmentLines.outbound_shipment_id,
        )
        .filter(
            OutboundShipments.journey_id.isnot(None),
            OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
            or_(
                OutboundShipmentLines.root_container_id_snapshot.in_(root_ids),
                OutboundShipmentLines.source_container_id_snapshot.in_(root_ids),
            ),
        )
        .first()
    )
    if loaded:
        raise ValueError("Loaded journey containers can only be moved or changed through directed unloading")


def _descendant_ids(root_id: str) -> List[str]:
    result = [root_id]
    seen = {root_id}
    frontier = [root_id]
    while frontier:
        rows = (
            db.session.query(Containers.id)
            .filter(Containers.parent_container_id.in_(frontier))
            .order_by(Containers.id.asc())
            .all()
        )
        frontier = []
        for (container_id,) in rows:
            container_id = str(container_id)
            if container_id in seen:
                raise ValueError("Container hierarchy contains a cycle")
            seen.add(container_id)
            result.append(container_id)
            frontier.append(container_id)
    return result


def _line_root_ids_for_shipment(shipment_id: str) -> Set[str]:
    rows = (
        db.session.query(
            OutboundShipmentLines.root_container_id_snapshot,
            OutboundShipmentLines.source_container_id_snapshot,
        )
        .filter(
            OutboundShipmentLines.outbound_shipment_id == shipment_id,
            OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
        )
        .all()
    )
    return {str(root or source) for root, source in rows if root or source}


def _journey_line_root_ids(journey_id: str) -> Set[str]:
    rows = (
        db.session.query(
            OutboundShipmentLines.root_container_id_snapshot,
            OutboundShipmentLines.source_container_id_snapshot,
        )
        .join(OutboundShipments, OutboundShipments.id == OutboundShipmentLines.outbound_shipment_id)
        .filter(
            OutboundShipments.journey_id == journey_id,
            OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
        )
        .all()
    )
    return {str(root or source) for root, source in rows if root or source}


def _container_location(root_id: str) -> Optional[str]:
    hierarchy = _descendant_ids(root_id)
    locations = {
        str(location_id)
        for (location_id,) in (
            db.session.query(Inventory.location_id)
            .filter(Inventory.container_id.in_(hierarchy), Inventory.location_id.isnot(None))
            .distinct()
            .all()
        )
    }
    if len(locations) > 1:
        return None
    return next(iter(locations), None)


def _planned_root_containers(journey_id: str) -> List[Containers]:
    return (
        db.session.query(Containers)
        .join(
            OutboundShipments,
            OutboundShipments.id == Containers.planned_outbound_shipment_id,
        )
        .filter(
            OutboundShipments.journey_id == journey_id,
            Containers.parent_container_id.is_(None),
        )
        .order_by(Containers.id.asc())
        .all()
    )


def get_journey_snapshot(journey_id: str) -> Dict:
    journey = _require_journey(journey_id)
    shipments = (
        db.session.query(OutboundShipments)
        .filter(OutboundShipments.journey_id == journey.id)
        .order_by(OutboundShipments.delivery_sequence.desc().nullslast(), OutboundShipments.reference.asc())
        .all()
    )
    loaded_root_ids = _journey_line_root_ids(journey.id)
    planned_by_shipment: Dict[str, List[Containers]] = {}
    for container in _planned_root_containers(journey.id):
        planned_by_shipment.setdefault(str(container.planned_outbound_shipment_id), []).append(container)

    shipment_rows = []
    loaded_count = 0
    planned_count = 0
    missing_count = 0
    pending_sequences: List[int] = []
    for shipment in shipments:
        container_rows = []
        for container in planned_by_shipment.get(str(shipment.id), []):
            location_id = _container_location(str(container.id))
            has_lines = str(container.id) in loaded_root_ids
            is_loaded = bool(has_lines and location_id == journey.dock_location_id)
            planned_count += 1
            if is_loaded:
                loaded_count += 1
            else:
                missing_count += 1
                if shipment.delivery_sequence is not None:
                    pending_sequences.append(int(shipment.delivery_sequence))
            container_rows.append(
                {
                    "id": str(container.id),
                    "location_id": location_id,
                    "loaded": is_loaded,
                    "has_shipment_lines": has_lines,
                    "version": int(container.version or 1),
                }
            )

        open_line_count, open_quantity = (
            db.session.query(
                func.count(OutboundShipmentLines.id),
                func.coalesce(func.sum(OutboundShipmentLines.quantity), 0),
            )
            .filter(
                OutboundShipmentLines.outbound_shipment_id == shipment.id,
                OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
            )
            .one()
        )
        shipment_rows.append(
            {
                "id": shipment.id,
                "reference": shipment.reference,
                "status": shipment.status,
                "delivery_sequence": shipment.delivery_sequence,
                "consignment_reference": shipment.consignment_reference,
                "consignee_name": shipment.consignee_name,
                "delivery_address": shipment.delivery_address,
                "planned_containers": container_rows,
                "planned_container_count": len(container_rows),
                "loaded_container_count": sum(1 for row in container_rows if row["loaded"]),
                "open_line_count": int(open_line_count or 0),
                "open_quantity": int(open_quantity or 0),
            }
        )

    return {
        "id": journey.id,
        "reference": journey.reference,
        "status": journey.status,
        "planned_departure": journey.planned_departure,
        "carrier": journey.carrier,
        "vehicle_reference": journey.vehicle_reference,
        "trailer_reference": journey.trailer_reference,
        "dock_location_id": journey.dock_location_id,
        "dock_assignment_status": journey.dock_assignment_status,
        "dock_assignment_source": journey.dock_assignment_source,
        "dock_assigned_at": journey.dock_assigned_at,
        "version": int(journey.version or 1),
        "created_at": journey.created_at,
        "updated_at": journey.updated_at,
        "released_at": journey.released_at,
        "loading_started_at": journey.loading_started_at,
        "loaded_at": journey.loaded_at,
        "dispatched_at": journey.dispatched_at,
        "cancelled_at": journey.cancelled_at,
        "shipment_count": len(shipment_rows),
        "planned_container_count": planned_count,
        "loaded_container_count": loaded_count,
        "missing_container_count": missing_count,
        "next_delivery_sequence": max(pending_sequences) if pending_sequences else None,
        "shipments": shipment_rows,
    }


def list_journey_snapshots(query) -> List[Dict]:
    return [get_journey_snapshot(str(journey.id)) for journey in query.all()]


def _order_ids_for_hierarchy(container_ids: Sequence[str]) -> Set[str]:
    inventory_order_ids = {
        str(order_id)
        for (order_id,) in (
            db.session.query(Orderlines.order_id)
            .join(Allocations, Allocations.orderline_id == Orderlines.id)
            .join(Inventory, Inventory.id == Allocations.inventory_id)
            .filter(Inventory.container_id.in_(container_ids))
            .distinct()
            .all()
        )
        if order_id
    }
    task_order_ids = {
        str(order_id)
        for (order_id,) in (
            db.session.query(Orderlines.order_id)
            .join(TaskDetail, TaskDetail.orderline_id == Orderlines.id)
            .join(TaskHeader, TaskHeader.id == TaskDetail.task_header_id)
            .filter(
                or_(
                    TaskHeader.container_id.in_(container_ids),
                    TaskDetail.to_container_id.in_(container_ids),
                )
            )
            .distinct()
            .all()
        )
        if order_id
    }
    return inventory_order_ids | task_order_ids


def _root_ids_for_orders(order_ids: Sequence[str]) -> Set[str]:
    candidate_ids: Set[str] = set()
    candidate_ids.update(
        str(value)
        for (value,) in (
            db.session.query(TaskHeader.container_id)
            .join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
            .join(Orderlines, Orderlines.id == TaskDetail.orderline_id)
            .filter(Orderlines.order_id.in_(order_ids), TaskHeader.container_id.isnot(None))
            .distinct()
            .all()
        )
        if value
    )
    candidate_ids.update(
        str(value)
        for (value,) in (
            db.session.query(TaskDetail.to_container_id)
            .join(Orderlines, Orderlines.id == TaskDetail.orderline_id)
            .filter(Orderlines.order_id.in_(order_ids), TaskDetail.to_container_id.isnot(None))
            .distinct()
            .all()
        )
        if value
    )
    candidate_ids.update(
        str(value)
        for (value,) in (
            db.session.query(Inventory.container_id)
            .join(Allocations, Allocations.inventory_id == Inventory.id)
            .join(Orderlines, Orderlines.id == Allocations.orderline_id)
            .filter(Orderlines.order_id.in_(order_ids), Inventory.container_id.isnot(None))
            .distinct()
            .all()
        )
        if value
    )

    roots: Set[str] = set()
    for container_id in candidate_ids:
        container = db.session.query(Containers).filter(Containers.id == container_id).first()
        if container:
            roots.add(str(_root_container(container).id))
    return roots


def _validate_shipment_order_compatibility(shipment: OutboundShipments, orders: Sequence[Orders]) -> None:
    all_orders = list(shipment.planned_orders) + [order for order in orders if order not in shipment.planned_orders]
    actual_client_ids = {
        str(client_id)
        for (client_id,) in (
            db.session.query(Orders.client_id)
            .join(Orderlines, Orderlines.order_id == Orders.id)
            .join(OutboundShipmentLines, OutboundShipmentLines.orderline_id == Orderlines.id)
            .filter(OutboundShipmentLines.outbound_shipment_id == shipment.id)
            .distinct()
            .all()
        )
        if client_id
    }
    client_ids = actual_client_ids | {str(order.client_id) for order in all_orders if order.client_id}
    if len(client_ids) > 1:
        raise ValueError("An outbound shipment cannot contain orders from multiple clients")

    addresses = {_text(order.shipping_address) for order in all_orders if _text(order.shipping_address)}
    if shipment.delivery_address:
        addresses.add(_text(shipment.delivery_address))
    if len(addresses) > 1:
        raise ValueError("Planned orders must have the same delivery address")
    if not shipment.delivery_address and addresses:
        shipment.delivery_address = next(iter(addresses))

    customer_names = {_text(order.customer) for order in all_orders if _text(order.customer)}
    if not shipment.consignee_name and len(customer_names) == 1:
        shipment.consignee_name = next(iter(customer_names))

    carrier_service_ids = {order.carrier_service_id for order in all_orders if order.carrier_service_id is not None}
    if len(carrier_service_ids) > 1:
        raise ValueError("Planned orders must use a compatible carrier service")


def assign_shipment_work(
    shipment_id: str,
    *,
    action: str,
    order_ids: Optional[Iterable[str]] = None,
    container_ids: Optional[Iterable[str]] = None,
    source: Optional[str] = None,
    allow_reassignment: bool = False,
    expected_version: Optional[int] = None,
) -> Dict:
    shipment = _require_open_shipment(shipment_id, lock=True)
    _check_version(shipment, expected_version, "Outbound shipment")
    normalized_action = str(action or "").strip().upper()
    if normalized_action not in {"ASSIGN", "UNASSIGN"}:
        raise ValueError("action must be ASSIGN or UNASSIGN")
    if shipment.journey and shipment.journey.status in {"LOADING", "LOADED", "DISPATCHED"}:
        raise ValueError(f"Shipment assignments cannot change while journey status is {shipment.journey.status}")
    if shipment.journey and shipment.journey.status == "CANCELLED" and normalized_action == "ASSIGN":
        raise ValueError("New work cannot be assigned to a cancelled journey")
    normalized_order_ids = _unique_ids(order_ids)
    normalized_container_ids = _unique_ids(container_ids)
    if not normalized_order_ids and not normalized_container_ids:
        raise ValueError("At least one order_id or container_id is required")

    orders = (
        db.session.query(Orders)
        .with_for_update()
        .filter(Orders.id.in_(normalized_order_ids))
        .order_by(Orders.id.asc())
        .all()
        if normalized_order_ids
        else []
    )
    if len(orders) != len(normalized_order_ids):
        found = {str(order.id) for order in orders}
        missing = [order_id for order_id in normalized_order_ids if order_id not in found]
        raise ValueError(f"Orders not found: {', '.join(missing)}")

    if normalized_action == "ASSIGN":
        _validate_shipment_order_compatibility(shipment, orders)
        normalized_container_ids = list(
            dict.fromkeys([*normalized_container_ids, *sorted(_root_ids_for_orders(normalized_order_ids))])
        )

    containers: List[Containers] = []
    for container_id in normalized_container_ids:
        container = (
            db.session.query(Containers)
            .with_for_update()
            .filter(Containers.id == container_id)
            .first()
        )
        if container is None:
            raise ValueError(f"Container {container_id} not found")
        root = _root_container(container)
        if str(root.id) != container_id:
            raise ValueError(f"Container {container_id} is not a root container; assign {root.id}")
        if root not in containers:
            containers.append(root)

    source_shipment_ids = {
        str(planned_shipment_id)
        for planned_shipment_id in (
            *[order.planned_outbound_shipment_id for order in orders],
            *[container.planned_outbound_shipment_id for container in containers],
        )
        if planned_shipment_id and str(planned_shipment_id) != str(shipment.id)
    }
    source_shipments: List[OutboundShipments] = []
    if normalized_action == "ASSIGN" and source_shipment_ids and allow_reassignment:
        source_shipments = (
            db.session.query(OutboundShipments)
            .with_for_update()
            .filter(OutboundShipments.id.in_(source_shipment_ids))
            .order_by(OutboundShipments.id.asc())
            .all()
        )
        for source_shipment in source_shipments:
            if source_shipment.status not in {"OPEN", "CANCELLED"}:
                raise ValueError(
                    f"Work cannot be reassigned from shipment {source_shipment.reference} "
                    f"in status {source_shipment.status}"
                )
            if (
                source_shipment.journey
                and source_shipment.journey.status not in EDITABLE_JOURNEY_STATUSES | {"CANCELLED"}
            ):
                raise ValueError(
                    f"Work cannot be reassigned while source journey status is "
                    f"{source_shipment.journey.status}"
                )
        actual_order_content = (
            db.session.query(OutboundShipmentLines.id)
            .join(Orderlines, Orderlines.id == OutboundShipmentLines.orderline_id)
            .filter(
                OutboundShipmentLines.outbound_shipment_id.in_(source_shipment_ids),
                OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
                Orderlines.order_id.in_(normalized_order_ids),
            )
            .first()
            if normalized_order_ids
            else None
        )
        if actual_order_content:
            raise ValueError("Loaded order content must be unloaded before reassignment")

    timestamp = _now()
    if normalized_action == "ASSIGN":
        for order in orders:
            if order.planned_outbound_shipment_id not in {None, shipment.id} and not allow_reassignment:
                raise ValueError(f"Order {order.id} is already planned to another shipment")
            order.planned_outbound_shipment_id = shipment.id
            order.shipment_assignment_source = _text(source)
            order.shipment_assigned_at = timestamp

        for container in containers:
            existing_lines = (
                db.session.query(OutboundShipmentLines.outbound_shipment_id)
                .filter(
                    OutboundShipmentLines.root_container_id_snapshot == container.id,
                    OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
                )
                .distinct()
                .all()
            )
            line_shipments = {str(row[0]) for row in existing_lines}
            if line_shipments and line_shipments != {shipment.id}:
                raise ValueError(f"Container {container.id} already has actual contents on another shipment")
            if container.planned_outbound_shipment_id not in {None, shipment.id} and not allow_reassignment:
                raise ValueError(f"Container {container.id} is already planned to another shipment")
            descendants = _descendant_ids(str(container.id))[1:]
            conflicting_child = (
                db.session.query(Containers.id)
                .filter(
                    Containers.id.in_(descendants),
                    Containers.planned_outbound_shipment_id.isnot(None),
                    Containers.planned_outbound_shipment_id != shipment.id,
                )
                .first()
                if descendants
                else None
            )
            if conflicting_child:
                raise ValueError(f"Container hierarchy has conflicting assignment on {conflicting_child[0]}")
            container.planned_outbound_shipment_id = shipment.id
            container.shipment_assignment_source = _text(source)
            container.shipment_assigned_at = timestamp
            container.version = int(container.version or 1) + 1
    else:
        loaded_roots = _line_root_ids_for_shipment(shipment.id)
        for order in orders:
            if order.planned_outbound_shipment_id == shipment.id:
                order.planned_outbound_shipment_id = None
                order.shipment_assignment_source = _text(source)
                order.shipment_assigned_at = timestamp
        for container in containers:
            if container.id in loaded_roots:
                raise ValueError(f"Loaded container {container.id} must be unloaded before unassignment")
            if container.planned_outbound_shipment_id == shipment.id:
                container.planned_outbound_shipment_id = None
                container.shipment_assignment_source = _text(source)
                container.shipment_assigned_at = timestamp
                container.version = int(container.version or 1) + 1

    shipment.version = int(shipment.version or 1) + 1
    shipment.planned_at = shipment.planned_at or timestamp
    for source_shipment in source_shipments:
        source_shipment.version = int(source_shipment.version or 1) + 1
        source_shipment.updated_at = timestamp
    affected_journeys = {
        str(affected_journey.id): affected_journey
        for affected_journey in (
            shipment.journey,
            *[source_shipment.journey for source_shipment in source_shipments],
        )
        if affected_journey is not None
    }
    for affected_journey in affected_journeys.values():
        affected_journey.version = int(affected_journey.version or 1) + 1
        affected_journey.updated_at = timestamp
    db.session.commit()
    return {
        "shipment_id": shipment.id,
        "action": normalized_action,
        "order_ids": [str(order.id) for order in orders],
        "container_ids": [str(container.id) for container in containers],
        "version": int(shipment.version or 1),
    }


def _next_pending_group(journey: Journeys) -> Dict:
    loaded_roots = _journey_line_root_ids(journey.id)
    candidates = []
    for container in _planned_root_containers(journey.id):
        if str(container.id) in loaded_roots:
            continue
        shipment = container.planned_outbound_shipment
        if shipment is None or shipment.delivery_sequence is None:
            continue
        candidates.append((int(shipment.delivery_sequence), str(container.id), _container_location(str(container.id))))
    if not candidates:
        return {"delivery_sequence": None, "container_ids": []}
    next_sequence = max(row[0] for row in candidates)
    group = [row for row in candidates if row[0] == next_sequence]
    location_ids = {row[2] for row in group if row[2]}
    sort_by_location = {
        str(location.id): (location.sort_sequence if location.sort_sequence is not None else 2**31)
        for location in db.session.query(Locations).filter(Locations.id.in_(location_ids)).all()
    }
    group.sort(key=lambda row: (sort_by_location.get(row[2], 2**31), row[1]))
    return {"delivery_sequence": next_sequence, "container_ids": [row[1] for row in group]}


def _validate_no_active_container_tasks(container_ids: Sequence[str]) -> None:
    blocking = (
        db.session.query(TaskHeader.id)
        .outerjoin(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
        .filter(
            TaskHeader.status.in_(ACTIVE_TASK_STATUSES),
            or_(
                TaskHeader.container_id.in_(container_ids),
                TaskDetail.to_container_id.in_(container_ids),
                TaskDetail.from_container_id.in_(container_ids),
            ),
        )
        .order_by(TaskHeader.id.asc())
        .first()
    )
    if blocking:
        raise ValueError(f"Container has blocking active task {blocking[0]}")


def load_journey_container(
    journey_id: str,
    container_id: str,
    *,
    allow_sequence_override: bool = False,
    strict_selection: bool = False,
    source: Optional[str] = None,
) -> Dict:
    journey = _require_journey(journey_id, lock=True)
    if journey.status != "LOADING":
        raise ValueError("Journey must be in LOADING status")
    if journey.dock_assignment_status != "CONFIRMED" or not journey.dock_location_id:
        raise ValueError("Journey requires a confirmed dock before loading")
    _validate_dock(journey.dock_location_id, "CONFIRMED")

    container = (
        db.session.query(Containers)
        .with_for_update()
        .filter(Containers.id == container_id)
        .first()
    )
    if container is None:
        raise ValueError("Container not found")
    root = _root_container(container)
    if str(root.id) != str(container_id):
        raise ValueError(f"Scan root container {root.id}")
    shipment = root.planned_outbound_shipment
    if shipment is None:
        raise ValueError("Container has no planned outbound shipment")
    if shipment.journey_id != journey.id:
        raise ValueError("Container is planned to a shipment on another journey")
    if shipment.status != "OPEN":
        raise ValueError("Container's planned shipment is not open")

    hierarchy = _descendant_ids(str(root.id))
    conflicting_child = (
        db.session.query(Containers.id)
        .filter(
            Containers.id.in_(hierarchy[1:]),
            Containers.planned_outbound_shipment_id.isnot(None),
            Containers.planned_outbound_shipment_id != shipment.id,
        )
        .first()
        if len(hierarchy) > 1
        else None
    )
    if conflicting_child:
        raise ValueError(f"Container hierarchy has conflicting assignment on {conflicting_child[0]}")

    existing_line_shipments = {
        str(value)
        for (value,) in (
            db.session.query(OutboundShipmentLines.outbound_shipment_id)
            .filter(
                OutboundShipmentLines.root_container_id_snapshot == root.id,
                OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
            )
            .distinct()
            .all()
        )
    }
    current_location = _container_location(str(root.id))
    if existing_line_shipments == {shipment.id} and current_location == journey.dock_location_id:
        return {
            "journey_id": journey.id,
            "shipment_id": shipment.id,
            "container_id": str(root.id),
            "status": "ALREADY_LOADED",
            "snapshot": get_journey_snapshot(journey.id),
        }
    if existing_line_shipments:
        raise ValueError("Container already has shipment lines and is not in a valid loaded state")

    next_group = _next_pending_group(journey)
    if not allow_sequence_override and next_group["delivery_sequence"] is not None:
        if int(shipment.delivery_sequence or 0) != int(next_group["delivery_sequence"]):
            raise ValueError(
                f"Load delivery sequence {next_group['delivery_sequence']} before {shipment.delivery_sequence}"
            )
    if strict_selection and next_group["container_ids"] and str(root.id) != next_group["container_ids"][0]:
        raise ValueError(f"Strict loading requires container {next_group['container_ids'][0]}")

    _validate_no_active_container_tasks(hierarchy)
    try:
        move_result = move_container(
            str(root.id),
            journey.dock_location_id,
            allocation_policy="allow_all_stock_moves",
            change_source=_text(source) or "engine.journeys.load_container",
            auto_commit=False,
        )
        line_result = add_lines_from_containers(
            shipment.id,
            container_ids=[str(root.id)],
            strict=True,
            allow_journey_controlled=True,
            auto_commit=False,
        )
        root.version = int(root.version or 1) + 1
        journey.version = int(journey.version or 1) + 1
        journey.updated_at = _now()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {
        "journey_id": journey.id,
        "shipment_id": shipment.id,
        "container_id": str(root.id),
        "status": "LOADED",
        "move": move_result,
        "shipment_lines": line_result,
        "snapshot": get_journey_snapshot(journey.id),
    }


def unload_journey_container(
    journey_id: str,
    container_id: str,
    *,
    to_location_id: str,
    reason_code: Optional[str] = None,
    source: Optional[str] = None,
) -> Dict:
    journey = _require_journey(journey_id, lock=True)
    if journey.status not in {"LOADING", "LOADED"}:
        raise ValueError("Journey must be LOADING or LOADED to unload a container")
    container = (
        db.session.query(Containers)
        .with_for_update()
        .filter(Containers.id == container_id)
        .first()
    )
    if container is None:
        raise ValueError("Container not found")
    root = _root_container(container)
    if str(root.id) != str(container_id):
        raise ValueError(f"Scan root container {root.id}")
    shipment = root.planned_outbound_shipment
    if shipment is None or shipment.journey_id != journey.id:
        raise ValueError("Container is not planned to this journey")
    if _container_location(str(root.id)) != journey.dock_location_id:
        raise ValueError("Container is not at the journey dock")

    try:
        line_result = remove_lines_from_container(
            shipment.id,
            str(root.id),
            allow_journey_controlled=True,
            auto_commit=False,
        )
        move_result = move_container(
            str(root.id),
            to_location_id,
            allocation_policy="allow_all_stock_moves",
            change_source=_text(source) or "engine.journeys.unload_container",
            reason_code=_text(reason_code),
            expected_source_location_id=journey.dock_location_id,
            auto_commit=False,
        )
        root.version = int(root.version or 1) + 1
        journey.status = "LOADING" if _journey_line_root_ids(journey.id) else "RELEASED"
        journey.loaded_at = None
        journey.version = int(journey.version or 1) + 1
        journey.updated_at = _now()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return {
        "journey_id": journey.id,
        "shipment_id": shipment.id,
        "container_id": str(root.id),
        "status": "UNLOADED",
        "move": move_result,
        "shipment_lines": line_result,
        "snapshot": get_journey_snapshot(journey.id),
    }


def _clear_left_offs(journey: Journeys) -> List[str]:
    loaded_roots = _journey_line_root_ids(journey.id)
    leftovers = [container for container in _planned_root_containers(journey.id) if str(container.id) not in loaded_roots]
    affected_order_ids: Set[str] = set()
    affected_shipment_ids: Set[str] = set()
    timestamp = _now()
    for container in leftovers:
        hierarchy = _descendant_ids(str(container.id))
        affected_order_ids.update(_order_ids_for_hierarchy(hierarchy))
        if container.planned_outbound_shipment_id:
            affected_shipment_ids.add(str(container.planned_outbound_shipment_id))
        container.planned_outbound_shipment_id = None
        container.shipment_assignment_source = "journey_loading_left_off"
        container.shipment_assigned_at = timestamp
        container.version = int(container.version or 1) + 1

    if affected_order_ids:
        orders = (
            db.session.query(Orders)
            .with_for_update()
            .filter(Orders.id.in_(affected_order_ids))
            .all()
        )
        for order in orders:
            if order.planned_outbound_shipment_id in affected_shipment_ids:
                order.planned_outbound_shipment_id = None
                order.shipment_assignment_source = "journey_loading_left_off"
                order.shipment_assigned_at = timestamp

    for shipment_id in affected_shipment_ids:
        has_lines = (
            db.session.query(OutboundShipmentLines.id)
            .filter(
                OutboundShipmentLines.outbound_shipment_id == shipment_id,
                OutboundShipmentLines.status == OPEN_SHIPMENT_LINE_STATUS,
            )
            .first()
        )
        if not has_lines:
            shipment = db.session.query(OutboundShipments).filter(OutboundShipments.id == shipment_id).first()
            if shipment and shipment.journey_id == journey.id:
                for order in shipment.planned_orders:
                    order.planned_outbound_shipment_id = None
                    order.shipment_assignment_source = "journey_loading_left_off"
                    order.shipment_assigned_at = timestamp
                shipment.journey_id = None
                shipment.version = int(shipment.version or 1) + 1
    return [str(container.id) for container in leftovers]


def _shipments_without_loaded_containers(journey_id: str) -> List[str]:
    shipments = (
        db.session.query(OutboundShipments)
        .filter(OutboundShipments.journey_id == journey_id)
        .order_by(OutboundShipments.delivery_sequence.asc(), OutboundShipments.reference.asc())
        .all()
    )
    return [
        str(shipment.reference)
        for shipment in shipments
        if not _line_root_ids_for_shipment(str(shipment.id))
    ]


def _start_loading(journey: Journeys) -> None:
    if journey.status != "RELEASED":
        raise ValueError("Only a RELEASED journey can start loading")
    if journey.dock_assignment_status != "CONFIRMED" or not journey.dock_location_id:
        raise ValueError("Journey requires a confirmed dock before loading")
    _validate_dock(journey.dock_location_id, "CONFIRMED")
    # Serialize starts at the same dock so concurrent journeys cannot both pass
    # the availability check before either status change commits.
    db.session.query(Locations.id).with_for_update().filter(
        Locations.id == journey.dock_location_id
    ).one()
    conflict = (
        db.session.query(Journeys.id)
        .filter(
            Journeys.id != journey.id,
            Journeys.dock_location_id == journey.dock_location_id,
            Journeys.status.in_(["LOADING", "LOADED"]),
        )
        .first()
    )
    if conflict:
        raise ValueError(f"Dock is already in use by journey {conflict[0]}")
    journey.status = "LOADING"
    journey.loading_started_at = journey.loading_started_at or _now()


def _release(journey: Journeys) -> None:
    if journey.status != "PLANNED":
        raise ValueError("Only a PLANNED journey can be released")
    shipments = db.session.query(OutboundShipments).filter(OutboundShipments.journey_id == journey.id).all()
    if not shipments:
        raise ValueError("Journey requires at least one outbound shipment")
    if any(shipment.status != "OPEN" for shipment in shipments):
        raise ValueError("Every journey shipment must be open at release")
    if any(not shipment.delivery_sequence for shipment in shipments):
        raise ValueError("Every journey shipment requires delivery_sequence")
    journey.status = "RELEASED"
    journey.released_at = _now()
    for shipment in shipments:
        shipment.released_at = shipment.released_at or journey.released_at


def _close_loading(journey: Journeys, allow_left_offs: bool) -> List[str]:
    if journey.status != "LOADING":
        raise ValueError("Only a LOADING journey can close loading")
    loaded_roots = _journey_line_root_ids(journey.id)
    if not loaded_roots:
        raise ValueError("Journey has no loaded containers")
    for root_id in sorted(loaded_roots):
        if _container_location(root_id) != journey.dock_location_id:
            raise ValueError(f"Loaded container {root_id} is not at the confirmed dock")
    planned_roots = {str(container.id) for container in _planned_root_containers(journey.id)}
    leftovers = sorted(planned_roots - loaded_roots)
    if leftovers and not allow_left_offs:
        raise ValueError(f"Journey still has {len(leftovers)} unloaded planned container(s)")
    detached = _clear_left_offs(journey) if leftovers else []
    empty_shipments = _shipments_without_loaded_containers(journey.id)
    if empty_shipments:
        raise ValueError(
            "Remove or prepare journey shipment(s) with no loaded containers before closing: "
            + ", ".join(empty_shipments)
        )
    journey.status = "LOADED"
    journey.loaded_at = _now()
    return detached


def _dispatch(journey: Journeys) -> None:
    if journey.status == "DISPATCHED":
        return
    if journey.status != "LOADED":
        raise ValueError("Journey must be LOADED before dispatch")
    shipments = (
        db.session.query(OutboundShipments)
        .with_for_update()
        .filter(OutboundShipments.journey_id == journey.id)
        .order_by(OutboundShipments.delivery_sequence.desc(), OutboundShipments.id.asc())
        .all()
    )
    if not shipments:
        raise ValueError("Journey has no loaded shipments")

    loaded_roots = _journey_line_root_ids(journey.id)
    if not loaded_roots:
        raise ValueError("Journey has no loaded containers")
    for root_id in sorted(loaded_roots):
        if _container_location(root_id) != journey.dock_location_id:
            raise ValueError(f"Loaded container {root_id} is not at the confirmed dock")

    dock_inventory = (
        db.session.query(Inventory.container_id)
        .filter(Inventory.location_id == journey.dock_location_id, Inventory.quantity != 0)
        .distinct()
        .all()
    )
    if any(container_id is None for (container_id,) in dock_inventory):
        raise ValueError("Confirmed dock contains loose inventory that is not part of the journey")
    dock_roots: Set[str] = set()
    for (container_id,) in dock_inventory:
        container = db.session.query(Containers).filter(Containers.id == container_id).first()
        if container is None:
            raise ValueError(f"Confirmed dock contains unregistered container {container_id}")
        dock_roots.add(str(_root_container(container).id))
    unexpected_roots = sorted(dock_roots - loaded_roots)
    if unexpected_roots:
        raise ValueError(
            "Confirmed dock contains container(s) outside the journey: "
            + ", ".join(unexpected_roots)
        )

    loaded_hierarchy_ids: List[str] = []
    for root_id in sorted(loaded_roots):
        loaded_hierarchy_ids.extend(_descendant_ids(root_id))
    _validate_no_active_container_tasks(loaded_hierarchy_ids)

    for shipment in shipments:
        if shipment.status != "OPEN":
            raise ValueError(f"Shipment {shipment.reference} is not open")
        if not _line_root_ids_for_shipment(shipment.id):
            raise ValueError(f"Shipment {shipment.reference} has no loaded containers")
        if journey.carrier and shipment.carrier and _text(journey.carrier) != _text(shipment.carrier):
            raise ValueError(f"Shipment {shipment.reference} carrier does not match the journey")

    shipment_ids = [str(shipment.id) for shipment in shipments]
    for shipment in shipments:
        ship_outbound_shipment(
            shipment.id,
            allow_journey_controlled=True,
            auto_commit=False,
        )

    planned_containers = (
        db.session.query(Containers)
        .with_for_update()
        .filter(Containers.planned_outbound_shipment_id.in_(shipment_ids))
        .all()
    )
    for container in planned_containers:
        container.planned_outbound_shipment_id = None
        container.shipment_assignment_source = "journey_dispatch"
        container.shipment_assigned_at = _now()
        container.version = int(container.version or 1) + 1
    planned_orders = (
        db.session.query(Orders)
        .with_for_update()
        .filter(Orders.planned_outbound_shipment_id.in_(shipment_ids))
        .all()
    )
    for order in planned_orders:
        order.planned_outbound_shipment_id = None
        order.shipment_assignment_source = "journey_dispatch"
        order.shipment_assigned_at = _now()

    journey.status = "DISPATCHED"
    journey.dispatched_at = _now()


def transition_journey(
    journey_id: str,
    action: str,
    *,
    allow_left_offs: bool = False,
    expected_version: Optional[int] = None,
) -> Dict:
    journey = _require_journey(journey_id, lock=True)
    _check_version(journey, expected_version, "Journey")
    normalized_action = str(action or "").strip().upper()
    detached: List[str] = []
    try:
        if normalized_action == "RELEASE":
            _release(journey)
        elif normalized_action == "START_LOADING":
            _start_loading(journey)
        elif normalized_action == "CLOSE_LOADING":
            detached = _close_loading(journey, bool(allow_left_offs))
        elif normalized_action == "REOPEN_LOADING":
            if journey.status != "LOADED":
                raise ValueError("Only a LOADED journey can reopen loading")
            journey.status = "LOADING"
            journey.loaded_at = None
        elif normalized_action == "DISPATCH":
            _dispatch(journey)
        elif normalized_action == "CANCEL":
            if journey.status not in {"PLANNED", "RELEASED"}:
                raise ValueError("Only a PLANNED or RELEASED journey can be cancelled")
            if _journey_line_root_ids(journey.id):
                raise ValueError("Unload all containers before cancelling the journey")
            journey.status = "CANCELLED"
            journey.cancelled_at = _now()
        else:
            raise ValueError(
                "action must be RELEASE, START_LOADING, CLOSE_LOADING, REOPEN_LOADING, DISPATCH, or CANCEL"
            )

        journey.version = int(journey.version or 1) + 1
        journey.updated_at = _now()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    snapshot = get_journey_snapshot(journey.id)
    snapshot["transition"] = normalized_action
    snapshot["left_off_container_ids"] = detached
    return snapshot
