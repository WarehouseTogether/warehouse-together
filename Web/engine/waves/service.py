"""Wave queries use assignment ownership, never whole-order membership."""

from __future__ import annotations
from typing import Iterable, Optional
from sqlalchemy import func, select
from Web.database import db
from Web.engine.lifecycle.signals import compute_wave_readiness
from Web.engine.orders.demand import orderline_demand
from Web.models import (
    ACTIVE_QUEUE_STATUSES,
    AllocationQueue,
    Allocations,
    Orderlines,
    Orders,
    OutboundShipmentLines,
    QueueStatus,
    TaskDetail,
    WaveOrderlines,
)
from .demand import assignment_demand

WAVE_STATUSES_OPEN_FOR_ORDER_CHANGES = ['CREATED', 'ALLOCATING', 'ALLOCATED']


def validate_wave_filter_sql(filter_sql: str) -> Optional[str]:
    from .selection import validate_selection_sql

    try:
        validate_selection_sql(filter_sql)
    except ValueError as error:
        return str(error)
    return None


def wave_order_ids(wave_id):
    return (
        select(Orderlines.order_id)
        .join(WaveOrderlines, WaveOrderlines.orderline_id == Orderlines.id)
        .where(WaveOrderlines.wave_id == wave_id, WaveOrderlines.quantity > 0)
    )


def wave_membership_error(wave, *, remove=False):
    """Why orders can't be added to (or removed from) this wave, or None."""
    if wave.cancelled_at or wave.released_at or wave.closed_at or wave.clustering_requested_at:
        return 'Assignments can only be added or removed before clustering and release'
    if not remove and (wave.status or '').upper() not in WAVE_STATUSES_OPEN_FOR_ORDER_CHANGES:
        return 'Orders can only be added before clustering or release'
    return None


def wave_has_pick_work(wave_id):
    return (
        db.session.query(TaskDetail.id)
        .join(WaveOrderlines, WaveOrderlines.id == TaskDetail.wave_assignment_id)
        .filter(WaveOrderlines.wave_id == wave_id, TaskDetail.status != 'CANCELLED')
        .first()
        is not None
    )


def open_shipment_lines(wave_id):
    return OutboundShipmentLines.query.join(
        WaveOrderlines, WaveOrderlines.id == OutboundShipmentLines.wave_assignment_id
    ).filter(WaveOrderlines.wave_id == wave_id, OutboundShipmentLines.status == 'OPEN')


def wave_has_terminal_order(wave_id):
    return (
        Orders.query.filter(Orders.id.in_(wave_order_ids(wave_id)), Orders.cancelled_at.isnot(None)).first() is not None
    )


def wave_release_error(wave):
    if wave.cancelled_at is not None or wave.closed_at is not None:
        return 'Finished or cancelled waves cannot be released'
    if wave.released_at is not None:
        return 'Wave has already been released'
    if wave_has_terminal_order(wave.id):
        return 'Wave contains a cancelled order'
    signals = compute_wave_readiness(wave)
    if not signals['has_orders']:
        return 'Wave has no assigned quantities'
    if not signals['all_orderlines_allocated']:
        return 'Some assigned quantities are not fully allocated; allocate or defer the missing balance'
    if signals['clustering_requested']:
        return 'Wave clustering is still in progress'
    if not signals['all_orderlines_have_pick_task']:
        return 'Wave is not ready: current allocations need pick tasks'
    return None


def normalize_order_ids(order_ids: Iterable):
    return list(dict.fromkeys(str(value).strip() for value in order_ids if value is not None and str(value).strip()))


class AllocationQueueBusy(ValueError):
    pass


def cancel_allocation_queue_for_orderlines(orderline_ids):
    return cancel_assignment_queue(orderline_ids=orderline_ids)


def cancel_assignment_queue(*, assignment_ids=None, orderline_ids=None, unassigned_only=False):
    query = AllocationQueue.query.filter(
        AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES))
    )
    if assignment_ids is not None:
        query = query.filter(AllocationQueue.wave_assignment_id.in_(assignment_ids))
    elif orderline_ids is not None:
        query = query.filter(AllocationQueue.orderline_id.in_(orderline_ids))
    else:
        raise ValueError('Allocation queue cancellation needs an explicit scope')
    if unassigned_only:
        query = query.filter(AllocationQueue.wave_assignment_id.is_(None))
    expected = {row[0] for row in query.with_entities(AllocationQueue.id).all()}
    rows = query.order_by(AllocationQueue.id).with_for_update(skip_locked=True).populate_existing().all()
    if {row.id for row in rows} != expected:
        raise AllocationQueueBusy('Allocation is currently processing; retry after the batch completes')
    for row in rows:
        row.status = QueueStatus.COMPLETED
        row.log = '\n'.join(part for part in (row.log, 'Cancelled by wave operation') if part)
    return len(rows)


def allocation_status_for_wave(wave_id):
    demand = assignment_demand(wave_ids=[wave_id]).subquery()
    queued = (
        select(AllocationQueue.id)
        .where(
            AllocationQueue.wave_assignment_id == demand.c.wave_assignment_id,
            AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES)),
        )
        .correlate(demand)
        .exists()
    )
    total, allocated, in_queue = db.session.execute(
        select(
            func.count(),
            func.count().filter(demand.c.unallocated_quantity == 0),
            func.count().filter(demand.c.unallocated_quantity > 0, queued),
        ).select_from(demand)
    ).one()
    return dict(
        total_orderlines=total,
        fully_allocated_lines=allocated,
        in_queue_lines=in_queue,
        unallocated_lines=total - allocated - in_queue,
        allocation_percentage=round(100 * allocated / total, 1) if total else 0,
    )


def serialize_wave_progress(wave_id):
    """One grouped query for wave-owned quantities and their order headers."""
    demand = assignment_demand(wave_ids=[wave_id]).subquery()
    rows = db.session.execute(
        select(
            Orders.id,
            Orders.customer,
            Orders.order_type,
            Orders.creation_date,
            Orders.ship_by_date,
            func.count().label('line_count'),
            func.sum(WaveOrderlines.quantity).label('assigned_units'),
            func.sum(demand.c.supply_quantity).label('total_units'),
            func.sum(demand.c.allocated_quantity + demand.c.shipped_quantity).label('allocated_units'),
            func.sum(demand.c.picked_quantity + demand.c.shipped_quantity).label('picked_units'),
            func.sum(demand.c.shipped_quantity).label('shipped_units'),
            func.count().filter(demand.c.unallocated_quantity == 0).label('allocated_lines'),
        )
        .select_from(demand)
        .join(WaveOrderlines, WaveOrderlines.id == demand.c.wave_assignment_id)
        .join(Orderlines, Orderlines.id == demand.c.orderline_id)
        .join(Orders, Orders.id == Orderlines.order_id)
        .where(demand.c.supply_quantity > 0)
        .group_by(Orders.id)
    ).mappings()
    result = []
    for row in rows:
        data = dict(row)
        for key in ('creation_date', 'ship_by_date'):
            data[key] = data[key].isoformat() if data[key] else None
        for key in (
            'assigned_units',
            'total_units',
            'allocated_units',
            'picked_units',
            'shipped_units',
        ):
            data[key] = int(data[key] or 0)
        total = data['total_units']
        data.update(
            fully_allocated=data['line_count'] == data['allocated_lines'],
            lines_allocated_pct=round(data['allocated_lines'] / data['line_count'] * 100, 1),
            units_allocated_pct=round(data['allocated_units'] / total * 100, 1) if total else 100,
            picked_pct=round(data['picked_units'] / total * 100, 1) if total else 100,
        )
        result.append(data)
    return result


def serialize_order_progress(order: Orders) -> dict:
    """Serialize the wave screen's allocation and picking progress for one order."""
    return serialize_orders_progress(Orders.query.filter(Orders.id == order.id))[0]


def serialize_orders_progress(query) -> list:
    """Serialize a selected set in one query, independent of order/line count.

    Scope each child aggregate to the selected orders and aggregate before
    joining to avoid multiplying quantities across allocations and task rows.
    The progress definitions match serialize_order_progress, including capping
    allocation/pick quantities at each line's fulfilment target.
    """
    selected = query.with_entities(Orders.id).subquery("selected_orders")
    lines = orderline_demand(order_ids=select(selected.c.id)).cte("progress_lines")
    picks = (
        select(
            Allocations.orderline_id.label('line_id'),
            func.sum(Allocations.quantity).label('quantity'),
        )
        .where(
            Allocations.orderline_id.in_(select(lines.c.id)),
            Allocations.status == 'COMMITTED',
        )
        .group_by(Allocations.orderline_id)
        .cte('progress_picks')
    )
    allocated = lines.c.covered_quantity
    picked = func.coalesce(picks.c.quantity, 0) + lines.c.shipped_quantity
    required = lines.c.fulfilment_quantity
    progress = (
        select(
            lines.c.order_id,
            func.count().label("line_count"),
            func.sum(required).label("total_units"),
            func.count().filter(allocated >= required).label("allocated_lines"),
            func.sum(func.least(allocated, required)).label("allocated_units"),
            func.sum(func.least(picked, required)).label("picked_units"),
        )
        .select_from(lines)
        .outerjoin(
            picks,
            picks.c.line_id == lines.c.id,
        )
        .group_by(lines.c.order_id)
        .cte("order_progress")
    )
    rows = db.session.execute(
        select(
            Orders.id,
            Orders.customer,
            Orders.order_type,
            Orders.creation_date,
            Orders.ship_by_date,
            progress.c.line_count,
            progress.c.total_units,
            progress.c.allocated_lines,
            progress.c.allocated_units,
            progress.c.picked_units,
        )
        .outerjoin(progress, progress.c.order_id == Orders.id)
        .where(
            Orders.id.in_(select(selected.c.id)),
        )
        .order_by(Orders.id)
    ).mappings()
    result = []
    for row in rows:
        line_count, total_units = row["line_count"] or 0, row["total_units"] or 0
        allocated_lines = row["allocated_lines"] or 0
        result.append(
            {
                "id": row["id"],
                "customer": row["customer"],
                "order_type": row["order_type"],
                "creation_date": row["creation_date"].isoformat() if row["creation_date"] else None,
                "ship_by_date": row["ship_by_date"].isoformat() if row["ship_by_date"] else None,
                "line_count": line_count,
                "total_units": total_units,
                "fully_allocated": bool(line_count and allocated_lines == line_count),
                "lines_allocated_pct": round(allocated_lines / line_count * 100, 1) if line_count else 0,
                "units_allocated_pct": round((row["allocated_units"] or 0) / total_units * 100, 1)
                if total_units
                else 0,
                "picked_pct": round((row["picked_units"] or 0) / total_units * 100, 1) if total_units else 0,
            }
        )
    return result


def serialize_available_orders(*, profile=None, sql=None, exclude_wave_id=None):
    from .selection import select_wave_lines

    selected = select_wave_lines(profile=profile, sql=sql, exclude_wave_id=exclude_wave_id)
    by_order = {}
    for line in selected:
        by_order.setdefault(line['order_id'], []).append(line)
    result = serialize_orders_progress(Orders.query.filter(Orders.id.in_(by_order)))
    for order in result:
        lines = by_order[order['id']]
        order.update(
            proposed_units=sum(line['quantity'] for line in lines),
            available_units=int(sum(line['available_quantity'] for line in lines)),
            shipped_units=int(sum(line['shipped_quantity'] for line in lines)),
            assigned_units=int(sum(line['assigned_remaining_quantity'] for line in lines)),
            assignments=[dict(orderline_id=line['orderline_id'], quantity=line['quantity']) for line in lines],
        )
    return result
