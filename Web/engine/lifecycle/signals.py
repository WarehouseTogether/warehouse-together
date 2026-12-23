"""Signal computation for the lifecycle service.

Each public function returns a flat ``Dict[str, bool]`` of named signals for a
single wave or order. The signals are pure functions of the operational state
plus the explicit released/cancelled flags. Orders read operational facts;
waves aggregate only their own assignment quantities.

The signal names exposed here are the same names referenced by the lifecycle
config rules (see ``engine.lifecycle.config``).

Important conventions:

* All quantity comparisons use ``Decimal``-friendly integer math via SQL
  aggregates so we don't accidentally mix Decimal/int when summing the
  operational ``orderlines.fulfilment_quantity`` target against allocations
  and shipment lines.
* Allocation "active" statuses are kept consistent with
  ``engine.inventory.service.ACTIVE_ALLOCATION_STATUSES`` so the picture of
  what is allocated lines up with how the rest of the engine reasons about
  allocations.
* Pick task statuses come from ``engine.tasks.service`` constants.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence

from sqlalchemy import func, or_, select

from Web.database import db
from Web.engine.orders.demand import orderline_demand
from Web.models import (
    ACTIVE_QUEUE_STATUSES,
    Allocations,
    AllocationQueue,
    Orders,
    Orderlines,
    OrderlineQuantityAdjustments,
    OutboundShipmentLines,
    OutboundShipments,
    TaskDetail,
    TaskHeader,
    WaveOrderlines,
    Waves,
)



# Task header/detail statuses considered in-flight or done.
_IN_PROGRESS_TASK_STATUSES = ("IN_PROGRESS",)
_TERMINAL_TASK_HEADER_STATUSES = ("COMPLETE", "CANCELLED")
_TERMINAL_TASK_DETAIL_STATUSES = ("COMPLETE", "CANCELLED", "SHORT")
_STARTED_TASK_HEADER_STATUSES = _IN_PROGRESS_TASK_STATUSES + _TERMINAL_TASK_HEADER_STATUSES
_PICK_TASK_TYPES = ("PICK", "MULTI_PICK")

# Outbound shipment line statuses.
_OPEN_SHIPMENT_LINE_STATUS = "OPEN"
_SHIPPED_SHIPMENT_LINE_STATUS = "SHIPPED"
_OPEN_SHIPMENT_STATUS = "OPEN"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _orderline_ids_for_orders(order_ids: Sequence[str]) -> List[str]:
    if not order_ids:
        return []
    rows = db.session.query(Orderlines.id).filter(Orderlines.order_id.in_(list(order_ids))).all()
    return [row[0] for row in rows]


def _orderlines_total_required(orderline_ids: Sequence[str]) -> int:
    if not orderline_ids:
        return 0
    total = (
        db.session.query(func.coalesce(func.sum(Orderlines.fulfilment_quantity), 0))
        .filter(Orderlines.id.in_(list(orderline_ids)))
        .scalar()
    )
    return int(total or 0)


def _fulfilment_summary(orderline_ids: Sequence[str]) -> Dict[str, object]:
    """Return current line targets and their relationship to ordered demand."""
    if not orderline_ids:
        return {
            "line_quantities": {},
            "any_shortfall": False,
            "all_zero": False,
        }

    rows = (
        db.session.query(
            Orderlines.id,
            Orderlines.ordered_quantity,
            Orderlines.fulfilment_quantity,
        )
        .filter(Orderlines.id.in_(list(orderline_ids)))
        .all()
    )
    line_quantities = {
        str(line_id): int(fulfilment_quantity or 0) for line_id, _ordered_quantity, fulfilment_quantity in rows
    }
    return {
        "line_quantities": line_quantities,
        "any_shortfall": any(
            int(fulfilment_quantity or 0) < int(ordered_quantity or 0)
            for _line_id, ordered_quantity, fulfilment_quantity in rows
        ),
        "all_zero": bool(rows)
        and all(int(fulfilment_quantity or 0) == 0 for _line_id, _ordered_quantity, fulfilment_quantity in rows),
    }


def _allocation_summary(orderline_ids: Sequence[str]) -> Dict[str, int]:
    """Return active-allocation totals plus per-line allocated counts."""
    if not orderline_ids:
        return {"total_allocated_qty": 0, "lines_fully_allocated": 0, "lines_with_any": 0}

    demand = orderline_demand(orderline_ids=list(orderline_ids)).subquery()
    total, full, any_allocated = db.session.execute(
        select(
            func.coalesce(func.sum(demand.c.allocated_quantity), 0),
            func.count().filter(demand.c.fulfilment_quantity > 0, demand.c.unallocated_quantity == 0),
            func.count().filter(demand.c.allocated_quantity > 0),
        ).select_from(demand)
    ).one()
    return {"total_allocated_qty": int(total), "lines_fully_allocated": full, "lines_with_any": any_allocated}


def _has_active_queue(orderline_ids: Sequence[str]) -> bool:
    if not orderline_ids:
        return False
    exists_row = (
        db.session.query(AllocationQueue.id)
        .filter(
            AllocationQueue.orderline_id.in_(list(orderline_ids)),
            AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES)),
        )
        .first()
    )
    return exists_row is not None


def _picked_quantity_total(orderline_ids: Sequence[str]) -> int:
    """Total picked quantity across orderlines.

    Picked quantity is read from completed task details, joined to allocations
    so we can attribute the work back to a specific orderline. Allocations are
    deleted as part of shipping, so once a line ships its picked qty falls off
    that source - we treat shipped quantity as picked too (logically it is).
    """
    if not orderline_ids:
        return 0

    picked = (
        db.session.query(func.coalesce(func.sum(TaskDetail.actual_quantity), 0))
        .join(Allocations, TaskDetail.allocation_id == Allocations.id)
        .filter(
            Allocations.orderline_id.in_(list(orderline_ids)),
            TaskDetail.status.in_(["COMPLETE", "SHORT"]),
        )
        .scalar()
    )
    shipped = (
        db.session.query(func.coalesce(func.sum(OutboundShipmentLines.quantity), 0))
        .filter(
            OutboundShipmentLines.orderline_id.in_(list(orderline_ids)),
            OutboundShipmentLines.status == _SHIPPED_SHIPMENT_LINE_STATUS,
        )
        .scalar()
    )
    return int(picked or 0) + int(shipped or 0)


def _picked_line_summary(
    orderline_ids: Sequence[str],
    line_quantities: Dict[str, int],
) -> Dict[str, object]:
    """Resolve picking per line, including explicitly worked zero targets.

    A zero fulfilment target is only considered picked when terminal PICK work
    exists for that line. This prevents an untouched zero-quantity line from
    progressing merely because ``0 >= 0``.
    """
    if not orderline_ids:
        return {"lines_fully_picked": 0, "worked_line_ids": set()}

    effective_orderline_id = func.coalesce(
        TaskDetail.orderline_id,
        Allocations.orderline_id,
    )
    picked_per_line = dict(
        db.session.query(
            effective_orderline_id.label("orderline_id"),
            func.coalesce(func.sum(TaskDetail.actual_quantity), 0),
        )
        .join(TaskHeader, TaskDetail.task_header_id == TaskHeader.id)
        .outerjoin(Allocations, TaskDetail.allocation_id == Allocations.id)
        .filter(
            effective_orderline_id.in_(list(orderline_ids)),
            func.upper(TaskHeader.task_type).in_(_PICK_TASK_TYPES),
            func.upper(TaskDetail.status).in_(("COMPLETE", "SHORT")),
        )
        .group_by(effective_orderline_id)
        .all()
    )
    shipped_per_line = dict(
        db.session.query(
            OutboundShipmentLines.orderline_id,
            func.coalesce(func.sum(OutboundShipmentLines.quantity), 0),
        )
        .filter(
            OutboundShipmentLines.orderline_id.in_(list(orderline_ids)),
            OutboundShipmentLines.status == _SHIPPED_SHIPMENT_LINE_STATUS,
        )
        .group_by(OutboundShipmentLines.orderline_id)
        .all()
    )

    worked_line_ids = {str(line_id) for line_id in picked_per_line}
    worked_line_ids.update(str(line_id) for line_id in shipped_per_line)
    lines_fully_picked = 0
    for line_id, required in line_quantities.items():
        picked = int(picked_per_line.get(line_id, 0) or 0)
        shipped = int(shipped_per_line.get(line_id, 0) or 0)
        if line_id in worked_line_ids and max(picked, shipped) >= int(required or 0):
            lines_fully_picked += 1

    return {
        "lines_fully_picked": lines_fully_picked,
        "worked_line_ids": worked_line_ids,
    }


def _shipment_summary(
    orderline_ids: Sequence[str],
    *,
    zero_quantity_resolved_ids: Optional[Iterable[str]] = None,
) -> Dict[str, int]:
    if not orderline_ids:
        return {"open_lines": 0, "shipped_qty": 0, "lines_fully_shipped": 0}

    open_lines = (
        db.session.query(func.count(OutboundShipmentLines.id))
        .join(
            OutboundShipments,
            OutboundShipmentLines.outbound_shipment_id == OutboundShipments.id,
        )
        .filter(
            OutboundShipmentLines.orderline_id.in_(list(orderline_ids)),
            OutboundShipmentLines.status == _OPEN_SHIPMENT_LINE_STATUS,
            OutboundShipments.status == _OPEN_SHIPMENT_STATUS,
        )
        .scalar()
    )

    shipped_per_line = dict(
        db.session.query(
            OutboundShipmentLines.orderline_id,
            func.coalesce(func.sum(OutboundShipmentLines.quantity), 0),
        )
        .filter(
            OutboundShipmentLines.orderline_id.in_(list(orderline_ids)),
            OutboundShipmentLines.status == _SHIPPED_SHIPMENT_LINE_STATUS,
        )
        .group_by(OutboundShipmentLines.orderline_id)
        .all()
    )

    line_quantities = dict(
        db.session.query(Orderlines.id, Orderlines.fulfilment_quantity)
        .filter(Orderlines.id.in_(list(orderline_ids)))
        .all()
    )

    zero_resolved = {str(value) for value in (zero_quantity_resolved_ids or ())}
    total_shipped_qty = 0
    lines_fully_shipped = 0
    for line_id, required_value in line_quantities.items():
        qty = shipped_per_line.get(line_id, 0)
        shipped_int = int(qty or 0)
        total_shipped_qty += shipped_int
        required = int(required_value or 0)
        if (required == 0 and str(line_id) in zero_resolved) or (required > 0 and shipped_int >= required):
            lines_fully_shipped += 1

    return {
        "open_lines": int(open_lines or 0),
        "shipped_qty": total_shipped_qty,
        "lines_fully_shipped": lines_fully_shipped,
    }


def _task_header_summary(orderline_ids: Sequence[str]) -> Dict[str, int]:
    """Summarise picking task headers for the given orderlines."""
    if not orderline_ids:
        return {
            "total": 0,
            "in_progress": 0,
            "started_or_done": 0,
            "terminal": 0,
            "orderlines_with_pick_task": 0,
        }

    base_query = (
        db.session.query(TaskHeader.id, TaskHeader.status, TaskDetail.orderline_id)
        .join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
        .filter(
            TaskDetail.orderline_id.in_(list(orderline_ids)),
            func.upper(TaskHeader.task_type).in_(_PICK_TASK_TYPES),
        )
        .distinct()
    )
    rows = base_query.all()

    header_statuses = {}
    orderlines_with_pick_task = set()
    for header_id, status, orderline_id in rows:
        header_statuses[header_id] = status
        normalized = (status or "").strip().upper()
        # A cancelled task is historical work, not executable coverage for a
        # wave that is about to be released.
        if orderline_id and normalized != "CANCELLED":
            orderlines_with_pick_task.add(orderline_id)

    total = len(header_statuses)
    in_progress = 0
    started_or_done = 0
    terminal = 0
    for status in header_statuses.values():
        normalized = (status or "").strip().upper()
        if normalized in _IN_PROGRESS_TASK_STATUSES:
            in_progress += 1
            started_or_done += 1
        elif normalized in _TERMINAL_TASK_HEADER_STATUSES:
            started_or_done += 1
            terminal += 1

    return {
        "total": total,
        "in_progress": in_progress,
        "started_or_done": started_or_done,
        "terminal": terminal,
        "orderlines_with_pick_task": len(orderlines_with_pick_task),
    }


# ---------------------------------------------------------------------------
# Public signal computation
# ---------------------------------------------------------------------------


def compute_signals_for_orderlines(
    orderline_ids: Sequence[str],
    *,
    cancelled: bool,
    in_released_wave: Optional[bool] = None,
) -> Dict[str, bool]:
    """Compute the shared boolean signals for a set of orderlines.

    The same helper backs both wave-level and order-level evaluation, with the
    caller supplying ``cancelled`` (and optionally ``in_released_wave``) since
    those depend on the parent entity rather than on the lines themselves.
    """
    has_lines = len(orderline_ids) > 0
    required_total = _orderlines_total_required(orderline_ids) if has_lines else 0
    fulfilment = (
        _fulfilment_summary(orderline_ids)
        if has_lines
        else {
            "line_quantities": {},
            "any_shortfall": False,
            "all_zero": False,
        }
    )
    alloc = (
        _allocation_summary(orderline_ids)
        if has_lines
        else {
            "total_allocated_qty": 0,
            "lines_fully_allocated": 0,
            "lines_with_any": 0,
        }
    )
    has_queue = _has_active_queue(orderline_ids) if has_lines else False
    picked = (
        _picked_line_summary(
            orderline_ids,
            fulfilment["line_quantities"],
        )
        if has_lines
        else {
            "lines_fully_picked": 0,
            "worked_line_ids": set(),
        }
    )
    shipment = (
        _shipment_summary(
            orderline_ids,
            zero_quantity_resolved_ids=picked["worked_line_ids"],
        )
        if has_lines
        else {
            "open_lines": 0,
            "shipped_qty": 0,
            "lines_fully_shipped": 0,
        }
    )
    tasks = (
        _task_header_summary(orderline_ids)
        if has_lines
        else {
            "total": 0,
            "in_progress": 0,
            "started_or_done": 0,
            "terminal": 0,
            "orderlines_with_pick_task": 0,
        }
    )

    line_count = len(orderline_ids)
    all_orderlines_allocated = has_lines and required_total > 0 and alloc["lines_fully_allocated"] == line_count
    any_orderline_allocated = alloc["lines_with_any"] > 0
    all_orderlines_picked = has_lines and picked["lines_fully_picked"] == line_count
    all_orderlines_shipped = has_lines and shipment["lines_fully_shipped"] == line_count
    any_orderline_shipped = shipment["shipped_qty"] > 0
    any_shipment_open = shipment["open_lines"] > 0
    any_pick_task_started = tasks["started_or_done"] > 0
    any_pick_task_exists = tasks["total"] > 0
    all_orderlines_have_pick_task = has_lines and tasks["orderlines_with_pick_task"] == line_count
    any_pick_task_in_progress = tasks["in_progress"] > 0
    all_pick_tasks_terminal = tasks["total"] > 0 and tasks["terminal"] == tasks["total"]

    signals: Dict[str, bool] = {
        "cancelled": bool(cancelled),
        "any_orderline_in_queue": bool(has_queue),
        "any_orderline_allocated": bool(any_orderline_allocated),
        "all_orderlines_allocated": bool(all_orderlines_allocated),
        "any_pick_task_exists": bool(any_pick_task_exists),
        "all_orderlines_have_pick_task": bool(all_orderlines_have_pick_task),
        "any_pick_task_started": bool(any_pick_task_started),
        "any_pick_task_in_progress": bool(any_pick_task_in_progress),
        "all_pick_tasks_terminal": bool(all_pick_tasks_terminal),
        "all_orderlines_picked": bool(all_orderlines_picked),
        "any_fulfilment_shortfall": bool(fulfilment["any_shortfall"]),
        "all_fulfilment_zero": bool(fulfilment["all_zero"]),
        "any_orderline_shipped": bool(any_orderline_shipped),
        "all_orderlines_shipped": bool(all_orderlines_shipped),
        "any_shipment_open": bool(any_shipment_open),
    }
    if in_released_wave is not None:
        signals["in_released_wave"] = bool(in_released_wave)
    return signals


def compute_wave_readiness(wave: Waves) -> Dict[str, bool]:
    """Readiness belongs to current reservations, not historical line tasks."""
    from Web.engine.waves.demand import assignment_demand

    demand = assignment_demand(wave_ids=[wave.id]).subquery()
    task_quantity = (
        select(func.coalesce(func.sum(TaskDetail.planned_quantity), 0))
        .join(TaskHeader)
        .where(
            TaskDetail.allocation_id == Allocations.id,
            TaskDetail.wave_assignment_id == Allocations.wave_assignment_id,
            TaskHeader.wave_id == wave.id,
            TaskHeader.status.notin_(_TERMINAL_TASK_HEADER_STATUSES),
            TaskDetail.status.notin_(_TERMINAL_TASK_DETAIL_STATUSES),
        )
        .correlate(Allocations)
        .scalar_subquery()
    )
    uncovered = (
        db.session.query(Allocations.id)
        .join(WaveOrderlines, WaveOrderlines.id == Allocations.wave_assignment_id)
        .filter(
            WaveOrderlines.wave_id == wave.id,
            Allocations.status == 'ALLOCATED',
            task_quantity < Allocations.quantity,
        )
        .first()
        is not None
    )
    total, allocated = db.session.execute(
        select(func.count(), func.count().filter(demand.c.unallocated_quantity == 0))
        .select_from(demand)
        .where(demand.c.supply_quantity > 0)
    ).one()
    any_task = (
        db.session.query(TaskHeader.id).filter(TaskHeader.wave_id == wave.id, TaskHeader.status != 'CANCELLED').first()
        is not None
    )
    return {
        'has_orders': bool(total),
        'all_orderlines_allocated': bool(total and allocated == total),
        'any_pick_task_exists': any_task,
        'all_orderlines_have_pick_task': bool(total and not uncovered),
        'pick_tasks_cover_allocations': bool(total and not uncovered),
        'clustering_requested': wave.clustering_requested_at is not None,
    }


def compute_wave_signals(wave: Waves, *, wave_config=None) -> Dict[str, bool]:
    """Batch aggregates over only this wave's assignment quantities."""
    from Web.engine.waves.demand import assignment_demand

    demand = assignment_demand(wave_ids=[wave.id]).subquery()
    queued = (
        select(AllocationQueue.id)
        .where(
            AllocationQueue.wave_assignment_id == demand.c.wave_assignment_id,
            AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES)),
        )
        .correlate(demand)
        .exists()
    )
    count, queue_count, allocated, picked, shipped, remaining = db.session.execute(
        select(
            func.count(),
            func.count().filter(queued),
            func.count().filter(demand.c.allocated_quantity > 0),
            func.count().filter(demand.c.remaining_quantity <= demand.c.picked_quantity),
            func.coalesce(func.sum(demand.c.shipped_quantity), 0),
            func.coalesce(func.sum(demand.c.remaining_quantity), 0),
        ).select_from(demand)
    ).one()
    task_count, task_started, task_active, task_nonterminal = db.session.execute(
        select(
            func.count(),
            func.count().filter(TaskHeader.status.in_(_STARTED_TASK_HEADER_STATUSES)),
            func.count().filter(TaskHeader.status == 'IN_PROGRESS'),
            func.count().filter(TaskHeader.status.notin_(_TERMINAL_TASK_HEADER_STATUSES)),
        ).where(TaskHeader.wave_id == wave.id)
    ).one()
    open_shipment = (
        db.session.query(OutboundShipmentLines.id)
        .join(WaveOrderlines, WaveOrderlines.id == OutboundShipmentLines.wave_assignment_id)
        .filter(
            WaveOrderlines.wave_id == wave.id,
            OutboundShipmentLines.status == 'OPEN',
        )
        .first()
        is not None
    )
    short_count = (
        db.session.query(OrderlineQuantityAdjustments.id)
        .join(
            WaveOrderlines,
            WaveOrderlines.id == OrderlineQuantityAdjustments.wave_assignment_id,
        )
        .filter(
            WaveOrderlines.wave_id == wave.id,
            OrderlineQuantityAdjustments.new_fulfilment_quantity
            < OrderlineQuantityAdjustments.previous_fulfilment_quantity,
        )
        .count()
    )
    signals = compute_wave_readiness(wave)
    signals.update(
        {
            'released': wave.released_at is not None and wave.cancelled_at is None,
            'cancelled': wave.cancelled_at is not None,
            'closed': wave.closed_at is not None,
            'any_orderline_in_queue': queue_count > 0,
            'any_orderline_allocated': allocated > 0,
            'any_pick_task_started': task_started > 0,
            'any_pick_task_in_progress': task_active > 0,
            'all_pick_tasks_terminal': task_nonterminal == 0,
            'all_orderlines_picked': bool(count and picked == count and (wave.released_at is not None or shipped > 0)),
            'any_fulfilment_shortfall': short_count > 0,
            'all_fulfilment_zero': bool(count and remaining == 0 and shipped == 0),
            'any_orderline_shipped': shipped > 0,
            'all_orderlines_shipped': bool(count and remaining == 0),
            'any_shipment_open': open_shipment,
            'all_assignments_finished': bool(
                count
                and remaining == 0
                and task_nonterminal == 0
                and not open_shipment
                and (wave.released_at is not None or wave.closed_at is not None)
            ),
        }
    )
    return signals


def compute_order_signals(order: Orders) -> Dict[str, bool]:
    return compute_order_signals_many([order.id])[order.id]


def compute_order_signals_many(order_ids) -> Dict[str, Dict[str, bool]]:
    """One scoped SQL statement for an order or a bounded batch of orders.

    Aggregate each child source before joining it to lines to avoid multiplying
    quantities. No orderline/task ORM objects or wave-sized ID lists are loaded.
    """
    if not order_ids:
        return {}
    lines = orderline_demand(order_ids=order_ids).cte("lifecycle_lines")
    line_ids = select(lines.c.id)
    effective_line = func.coalesce(TaskDetail.orderline_id, Allocations.orderline_id)
    picks = (
        select(
            effective_line.label("line_id"),
            func.sum(TaskDetail.actual_quantity).label("qty"),
        )
        .select_from(TaskDetail)
        .join(TaskHeader)
        .outerjoin(
            Allocations,
            TaskDetail.allocation_id == Allocations.id,
        )
        .where(
            effective_line.in_(line_ids),
            func.upper(TaskHeader.task_type).in_(_PICK_TASK_TYPES),
            func.upper(TaskDetail.status).in_(("COMPLETE", "SHORT")),
        )
        .group_by(effective_line)
        .cte("lifecycle_picks")
    )
    shipments = (
        select(
            OutboundShipmentLines.orderline_id.label("line_id"),
            func.sum(OutboundShipmentLines.quantity)
            .filter(
                OutboundShipmentLines.status == "SHIPPED",
            )
            .label("qty"),
            func.count().filter(OutboundShipmentLines.status == "SHIPPED").label("shipped_rows"),
            func.count()
            .filter(
                OutboundShipmentLines.status == "OPEN",
                OutboundShipments.status == "OPEN",
            )
            .label("open_rows"),
        )
        .join(OutboundShipments)
        .where(
            OutboundShipmentLines.orderline_id.in_(line_ids),
        )
        .group_by(OutboundShipmentLines.orderline_id)
        .cte("lifecycle_shipments")
    )
    task_status = func.upper(func.trim(TaskHeader.status))
    tasks = (
        select(
            TaskDetail.orderline_id.label("line_id"),
            func.count().label("total"),
            func.count().filter(task_status == "IN_PROGRESS").label("in_progress"),
            func.count().filter(task_status.in_(_STARTED_TASK_HEADER_STATUSES)).label("started"),
            func.count().filter(task_status.in_(_TERMINAL_TASK_HEADER_STATUSES)).label("terminal"),
            func.count().filter(func.coalesce(task_status, "") != "CANCELLED").label("coverage"),
        )
        .join(TaskHeader)
        .where(
            TaskDetail.orderline_id.in_(line_ids),
            func.upper(TaskHeader.task_type).in_(_PICK_TASK_TYPES),
        )
        .group_by(TaskDetail.orderline_id)
        .cte("lifecycle_tasks")
    )
    queued = (
        select(AllocationQueue.id)
        .where(
            AllocationQueue.orderline_id == lines.c.id,
            AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES)),
        )
        .correlate(lines)
        .exists()
    )
    required = lines.c.fulfilment_quantity
    worked = or_(picks.c.line_id.isnot(None), func.coalesce(shipments.c.shipped_rows, 0) > 0)
    predicates = {
        "any_orderline_in_queue": queued,
        "any_orderline_allocated": lines.c.allocated_quantity > 0,
        "all_orderlines_allocated": (required > 0) & (lines.c.unallocated_quantity == 0),
        "any_pick_task_exists": func.coalesce(tasks.c.total, 0) > 0,
        "all_orderlines_have_pick_task": func.coalesce(tasks.c.coverage, 0) > 0,
        "any_pick_task_started": func.coalesce(tasks.c.started, 0) > 0,
        "any_pick_task_in_progress": func.coalesce(tasks.c.in_progress, 0) > 0,
        "all_orderlines_picked": worked
        & (func.greatest(func.coalesce(picks.c.qty, 0), func.coalesce(shipments.c.qty, 0)) >= required),
        "any_fulfilment_shortfall": required < lines.c.ordered_quantity,
        "all_fulfilment_zero": required == 0,
        "all_orderlines_shipped": ((required == 0) & worked)
        | ((required > 0) & (func.coalesce(shipments.c.qty, 0) >= required)),
        "any_shipment_open": func.coalesce(shipments.c.open_rows, 0) > 0,
    }
    released = (
        select(WaveOrderlines.id)
        .join(Waves)
        .join(Orderlines, Orderlines.id == WaveOrderlines.orderline_id)
        .where(
            Orderlines.order_id == Orders.id,
            WaveOrderlines.quantity > 0,
            Waves.released_at.isnot(None),
            Waves.cancelled_at.is_(None),
        )
        .correlate(Orders)
        .exists()
    )
    statement = (
        select(
            Orders.id,
            Orders.cancelled_at,
            released.label("in_released_wave"),
            func.count(lines.c.id).label("line_count"),
            *(func.count(lines.c.id).filter(predicate).label(name) for name, predicate in predicates.items()),
            func.coalesce(func.sum(shipments.c.qty), 0).label("shipped_qty"),
            func.coalesce(func.sum(tasks.c.total), 0).label("task_count"),
            func.coalesce(func.sum(tasks.c.terminal), 0).label("terminal_count"),
        )
        .select_from(Orders)
        .outerjoin(lines, lines.c.order_id == Orders.id)
    )
    for source in (picks, shipments, tasks):
        statement = statement.outerjoin(source, source.c.line_id == lines.c.id)
    statement = statement.where(Orders.id.in_(order_ids)).group_by(Orders.id, Orders.cancelled_at)
    result = {}
    for row in db.session.execute(statement).mappings():
        signals = {
            name: bool(row["line_count"] and row[name] == row["line_count"])
            if name.startswith("all_")
            else row[name] > 0
            for name in predicates
        }
        signals.update(
            {
                "cancelled": row["cancelled_at"] is not None,
                "in_released_wave": bool(row["in_released_wave"]),
                "any_orderline_shipped": row["shipped_qty"] > 0,
                "all_pick_tasks_terminal": bool(row["task_count"] and row["task_count"] == row["terminal_count"]),
            }
        )
        result[row["id"]] = signals
    return result
