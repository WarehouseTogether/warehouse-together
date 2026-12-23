"""Unpick: take picked or packed (COMMITTED) stock back from its order."""
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy import func, or_

from Web.database import db
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES, COMMITTED_STATUS
from Web.engine.quantities import whole_quantity
from Web.models import (
    Allocations, Inventory, InventoryLots, Orderlines, Orders, OutboundShipmentLines, Products,
    TaskDetail, TaskHeader, utc_now,
)

# What happens to the order line's demand for the units put back.
UNPICK_HOLD = "HOLD"              # wait until a supervisor releases the line
UNPICK_REALLOCATE = "REALLOCATE"  # allocate (and pick) it again straight away
UNPICK_CANCEL = "CANCEL"          # the order goes without: lower its fulfilment target
UNPICK_DEMAND_ACTIONS = (UNPICK_HOLD, UNPICK_REALLOCATE, UNPICK_CANCEL)

_PICK_TASK_TYPES = ("PICK", "MULTI_PICK")
_TERMINAL_DETAIL_STATUSES = ("COMPLETE", "SHORT", "CANCELLED")


def list_committed_stock(*, container_id: Optional[str] = None, location_id: Optional[str] = None) -> List[Dict]:
    """Picked or packed stock in a container (and those nested in it), or loose in a location."""
    from Web.engine.inventory.service import _collect_descendant_container_ids

    if bool(container_id) == bool(location_id):
        raise ValueError("Provide either container_id or location_id")
    session = db.session
    if container_id:
        scope = Inventory.container_id.in_(
            [container_id, *_collect_descendant_container_ids(session, container_id)]
        )
    else:
        scope = (Inventory.location_id == location_id) & Inventory.container_id.is_(None)
    open_shipment = (
        session.query(func.min(OutboundShipmentLines.outbound_shipment_id))
        .filter(OutboundShipmentLines.allocation_id == Allocations.id, OutboundShipmentLines.status == "OPEN")
        .correlate(Allocations)
        .scalar_subquery()
    )
    rows = (
        session.query(Allocations, Inventory, Orderlines.order_id, Products.description, InventoryLots.lot_code, open_shipment)
        .join(Inventory, Inventory.id == Allocations.inventory_id)
        .outerjoin(Orderlines, Orderlines.id == Allocations.orderline_id)
        .outerjoin(Products, Products.id == Inventory.product_id)
        .outerjoin(InventoryLots, InventoryLots.id == Inventory.lot_id)
        .filter(scope, Allocations.status == COMMITTED_STATUS)
        .order_by(Inventory.product_id, Orderlines.order_id, Allocations.id)
        .all()
    )
    return [
        {
            "allocation_id": int(allocation.id),
            "quantity": int(allocation.quantity),
            "orderline_id": allocation.orderline_id,
            "order_id": order_id,
            "product_id": stock.product_id,
            "product_description": description,
            "location_id": stock.location_id,
            "container_id": stock.container_id,
            "lot_code": lot_code,
            "expiry_date": stock.expiry_date.isoformat() if stock.expiry_date else None,
            "serial_number": stock.serial_number,
            "condition_code": stock.condition_code,
            "open_shipment_id": shipment_id,
        }
        for allocation, stock, order_id, description, lot_code, shipment_id in rows
    ]


def _take_back_picked_quantity(session, details, allocation: int, quantity: int, note: str) -> None:
    """Take unpicked units off the line's pick work, so nothing still counts them as picked.

    Order status and fulfilment floors read ``actual_quantity``. The stock
    audit log keeps the original pick and this reversal; the task gets a note.
    The detail that points at the allocation goes first, then one for the
    same wave assignment (a part-pack gives the rest a new allocation), then
    the newest.
    An unfinished detail also plans less: its remaining work is unchanged.
    """
    remaining = Decimal(quantity)
    header_ids = set()
    for detail in sorted(details, key=lambda d: (
        d.allocation_id != allocation.id, d.wave_assignment_id != allocation.wave_assignment_id, -int(d.id),
    )):
        taken = min(Decimal(detail.actual_quantity or 0), remaining)
        if taken <= 0:
            continue
        detail.actual_quantity = Decimal(detail.actual_quantity) - taken
        if str(detail.status or "").upper() not in _TERMINAL_DETAIL_STATUSES:
            detail.planned_quantity = Decimal(detail.planned_quantity or 0) - taken
        header_ids.add(int(detail.task_header_id))
        remaining -= taken
        if remaining <= 0:
            break
    for header in session.query(TaskHeader).filter(TaskHeader.id.in_(header_ids or [-1])).order_by(TaskHeader.id):
        header.notes = "\n".join(part for part in (header.notes, f"[{utc_now().isoformat()}] {note}") if part)


def unpick_allocation(
    allocation_id: int,
    quantity: int,
    to_location_id: str,
    *,
    demand_action: str = UNPICK_HOLD,
    reason: Optional[str] = None,
    changed_by_user_id: Optional[int] = None,
    change_source: Optional[str] = None,
    auto_commit: bool = True,
) -> Dict:
    """Put picked or packed units back in a location as free stock.

    In one transaction the reservation is released, the units leave their tote
    or carton for ``to_location_id``, the pick work gives them up, and the
    order line's demand is held, reallocated or cancelled (``demand_action``).
    Stock on an open shipment or a loaded journey is refused. The caller passes
    ``requeued_orderline_ids`` to ``reallocate_orderlines`` after the commit.
    """
    from Web.engine.inventory.service import (
        _accept_cancelled_shortage, _locked_rows, move_loose, refresh_orderline_status, release_allocations,
    )
    from Web.engine.journeys.service import assert_container_not_loaded_on_journey
    from Web.engine.waves.demand import lock_line_commitments

    session = db.session
    try:
        quantity = whole_quantity(quantity, "quantity")
        if quantity <= 0:
            raise ValueError("quantity must be greater than zero")
        action = str(demand_action or "").strip().upper()
        if action not in UNPICK_DEMAND_ACTIONS:
            raise ValueError(f"demand_action must be one of {', '.join(UNPICK_DEMAND_ACTIONS)}")

        found = session.query(Allocations.orderline_id).filter(Allocations.id == int(allocation_id)).first()
        if found is None:
            raise ValueError("Allocation not found")
        orderline_id = found.orderline_id
        # Orders and lines, then pick work, then the reservation: the order picks use.
        details = []
        if orderline_id:
            lock_line_commitments(session, [orderline_id])
            line_allocations = session.query(Allocations.id).filter(Allocations.orderline_id == orderline_id)
            details = _locked_rows(
                session,
                session.query(TaskDetail)
                .filter(
                    or_(TaskDetail.orderline_id == orderline_id, TaskDetail.allocation_id.in_(line_allocations)),
                    TaskDetail.task_header_id.in_(
                        session.query(TaskHeader.id).filter(func.upper(TaskHeader.task_type).in_(_PICK_TASK_TYPES))
                    ),
                    TaskDetail.actual_quantity > 0,
                )
                .order_by(TaskDetail.id),
                nowait=True,
                subject="Pick work on this stock",
            )
        allocation = (
            session.query(Allocations).filter(Allocations.id == int(allocation_id))
            .with_for_update().populate_existing().one()
        )
        if allocation.status != COMMITTED_STATUS:
            hint = "deallocate it instead" if allocation.status in ACTIVE_ALLOCATION_STATUSES else "nothing to unpick"
            raise ValueError(f"Allocation {allocation.id} is not picked or packed (status={allocation.status}); {hint}")
        if quantity > int(allocation.quantity):
            raise ValueError(f"Only {int(allocation.quantity)} unit(s) are picked on this allocation")
        shipment = (
            session.query(OutboundShipmentLines.outbound_shipment_id)
            .filter(OutboundShipmentLines.allocation_id == allocation.id, OutboundShipmentLines.status == "OPEN")
            .first()
        )
        if shipment is not None:
            raise ValueError(f"This stock is on open shipment {shipment[0]}; remove it from the shipment first")
        stock = session.get(Inventory, allocation.inventory_id)
        inventory_id, from_location_id, from_container = int(stock.id), stock.location_id, stock.container_id
        product_id, owner_id = stock.product_id, stock.owner_id
        if from_container:
            assert_container_not_loaded_on_journey(from_container, nowait=True)

        order = (
            session.query(Orders).join(Orderlines, Orderlines.order_id == Orders.id)
            .filter(Orderlines.id == orderline_id).first()
            if orderline_id else None
        )
        # A cancelled order wants nothing back, whatever was asked.
        order_open = order is not None and order.cancelled_at is None and str(order.status or "").upper() != "CANCELLED"
        line_text = f" (order {order.id}, line {orderline_id})" if order is not None else ""
        note = f"Unpicked {quantity} x {product_id} to {to_location_id}{line_text}{': ' + reason if reason else ''}"

        _take_back_picked_quantity(session, details, allocation, quantity, note)
        released = release_allocations(
            session, [(allocation, quantity)],
            status="CANCELLED" if action == UNPICK_CANCEL else "RELEASED",
            requeue=order_open, hold=action == UNPICK_HOLD, allow_committed=True, reason=note,
        )
        accepted = []
        if action == UNPICK_CANCEL and order_open:
            accepted = _accept_cancelled_shortage(
                session, [(allocation, quantity)], reason=note, changed_by_user_id=changed_by_user_id,
            )
            refresh_orderline_status(session, [str(orderline_id)])
        session.flush()

        if from_container or str(from_location_id) != str(to_location_id):
            move_loose(
                from_location_id, product_id, to_location_id, quantity,
                owner_id=owner_id, from_container=from_container, inventory_id=inventory_id,
                change_source=change_source or "engine.inventory.unpick",
                merge_after_move=True, auto_commit=False,
            )
        result = {
            "allocation_id": int(allocation_id),
            "quantity": quantity,
            "product_id": product_id,
            "order_id": order.id if order is not None else None,
            "orderline_id": orderline_id,
            "from_location_id": from_location_id,
            "from_container_id": from_container,
            "to_location_id": to_location_id,
            "demand_action": action,
            "requeued_orderline_ids": released["requeued_orderline_ids"],
            "held_orderline_ids": released["held_orderline_ids"],
            "accepted_shortages": accepted,
        }
        if auto_commit:
            session.commit()
        else:
            session.flush()
        return result
    except Exception:
        session.rollback()
        raise
