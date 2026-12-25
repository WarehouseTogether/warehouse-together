"""Transactional wave commands. Callers own commit and request replay."""

from datetime import datetime, timezone
from Web.database import db
from Web.models import (
    Waves,
    WaveProfiles,
    WaveOrderlines,
    Orders,
    Orderlines,
    Allocations,
    TaskDetail,
    TaskHeader,
    OutboundShipmentLines,
)
from Web.engine.lifecycle import recompute_for_orders, recompute_wave_status, release_wave_tasks
from .service import (
    normalize_order_ids,
    WAVE_STATUSES_OPEN_FOR_ORDER_CHANGES,
    wave_order_ids,
    wave_release_error,
    cancel_assignment_queue,
    AllocationQueueBusy,
)
from .demand import assignment_demand, validate_line_commitments
from .selection import select_wave_lines
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES


class WaveOperationError(ValueError):
    def __init__(self, message, status_code=409, **details):
        super().__init__(message)
        self.status_code = status_code
        self.details = details


def release_allocations(session, plan, **options):
    """Release through the inventory service, which clears serials and settles pick work."""
    from Web.engine.inventory.service import release_allocations as release

    return release(session, plan, **options)


def _lock_orders(order_ids):
    order_ids = sorted(set(order_ids))
    rows = (
        Orders.query.filter(Orders.id.in_(order_ids))
        .order_by(Orders.id)
        .with_for_update(skip_locked=True)
        .populate_existing()
        .all()
    )
    found = {row.id for row in rows}
    if found != set(order_ids):
        existing = {row[0] for row in db.session.query(Orders.id).filter(Orders.id.in_(order_ids)).all()}
        if existing != set(order_ids):
            raise WaveOperationError('One or more orders were not found', 404, orders=sorted(set(order_ids) - existing))
        raise WaveOperationError('Orders are currently being updated; retry after the operation completes')
    line_query = Orderlines.query.filter(Orderlines.order_id.in_(order_ids))
    expected = {row[0] for row in line_query.with_entities(Orderlines.id).all()}
    lines = line_query.order_by(Orderlines.id).with_for_update(skip_locked=True).populate_existing().all()
    if {line.id for line in lines} != expected:
        raise WaveOperationError('Order lines are currently being updated; retry')
    return rows


def locked_wave(wave_id, expected_current_status=None):
    wave = Waves.query.filter_by(id=wave_id).with_for_update().populate_existing().first()
    if wave is None:
        raise WaveOperationError('Wave not found', 404)
    if expected_current_status and (wave.status or '').upper() != expected_current_status.strip().upper():
        raise WaveOperationError('Wave status conflict', current_status=wave.status)
    _lock_orders([row[0] for row in db.session.execute(wave_order_ids(wave_id)).all()])
    return wave


def _cancel_queue(**scope):
    try:
        return cancel_assignment_queue(**scope)
    except AllocationQueueBusy as error:
        raise WaveOperationError(str(error)) from error


def _adopt_reservations(assignment):
    """Adopt only unassigned, unpicked reservations; split at the boundary."""
    from Web.engine.allocation.split_allocation import split_allocation

    _cancel_queue(orderline_ids=[assignment.orderline_id], unassigned_only=True)
    rows = (
        Allocations.query.filter_by(orderline_id=assignment.orderline_id, wave_assignment_id=None)
        .filter(Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .order_by(Allocations.id)
        .with_for_update()
        .all()
    )
    remaining = assignment.quantity
    for allocation in rows:
        if remaining <= 0:
            break
        if allocation.status == 'COMMITTED' or TaskDetail.query.filter_by(allocation_id=allocation.id).first():
            raise WaveOperationError(
                'Unassigned stock already has pick work; its ownership must be resolved before waving'
            )
        if allocation.quantity > remaining:
            allocation, _ = split_allocation(allocation.id, remaining)
        allocation.wave_assignment_id = assignment.id
        remaining -= allocation.quantity


def create_wave(name, wave_profile_id, *, priority=0, auto_allocate=None, auto_cluster=None, auto_release=None):
    """Create an empty wave from a profile, as the Create Wave form does.

    The automatic steps are the profile's unless given here.
    """
    from sqlalchemy import func

    name = str(name or '').strip()
    if not name:
        raise WaveOperationError('Wave name is required', 422)
    profile = db.session.get(WaveProfiles, str(wave_profile_id or '').strip())
    if profile is None or profile.active is False:
        raise WaveOperationError('Wave profile not found', 404)
    # Names are unique case-insensitively; lock out concurrent creators of the same name.
    db.session.execute(
        db.text('SELECT pg_advisory_xact_lock(hashtext(:key))') if db.engine.dialect.name == 'postgresql'
        else db.text('SELECT 1'),
        {'key': f'wave-name:{name.lower()}'},
    )
    if db.session.query(Waves.id).filter(func.lower(func.trim(Waves.name)) == name.lower()).first():
        raise WaveOperationError('A wave with this name already exists', 409)
    wave = Waves(
        name=name,
        wave_profile_id=profile.id,
        wave_strategy_id=profile.wave_strategy_id,
        status='CREATED',
        priority=int(priority or 0),
        auto_allocate=bool(profile.auto_allocate if auto_allocate is None else auto_allocate),
        auto_cluster=bool(profile.auto_cluster if auto_cluster is None else auto_cluster),
        auto_release=bool(profile.auto_release if auto_release is None else auto_release),
        created_at=datetime.now(timezone.utc),
    )
    db.session.add(wave)
    db.session.flush()
    return dict(success=True, wave_id=wave.id, name=wave.name, status=wave.status,
                wave_profile_id=wave.wave_profile_id, wave_strategy_id=wave.wave_strategy_id)


def change_membership(wave_id, order_ids, *, remove=False, deallocate=False):
    wave = locked_wave(wave_id)
    if not isinstance(order_ids, (list, tuple)):
        raise WaveOperationError('order_ids must be a list', 422)
    order_ids = normalize_order_ids(order_ids)
    if not order_ids or len(order_ids) > 500:
        raise WaveOperationError('Provide between 1 and 500 order IDs', 422)
    if wave.cancelled_at or wave.released_at or wave.closed_at or wave.clustering_requested_at:
        raise WaveOperationError('Assignments can only be added or removed before clustering and release')
    if not remove and (wave.status or '').upper() not in WAVE_STATUSES_OPEN_FOR_ORDER_CHANGES:
        raise WaveOperationError('Orders can only be added before clustering or release')
    orders = _lock_orders(order_ids)
    line_ids = [row[0] for row in db.session.query(Orderlines.id).filter(Orderlines.order_id.in_(order_ids)).all()]
    validate_line_commitments(db.session, line_ids)
    if any(order.cancelled_at is not None for order in orders):
        raise WaveOperationError('Cancelled orders cannot be waved')
    held = [order.id for order in orders if order.held_at is not None]
    if held and not remove:
        raise WaveOperationError(f"On hold, so cannot be waved: {', '.join(held)}")
    assignments = (
        WaveOrderlines.query.join(Orderlines)
        .filter(WaveOrderlines.wave_id == wave_id, Orderlines.order_id.in_(order_ids))
        .all()
    )
    changed, assignment_ids, changes = [], [], []
    if remove:
        if not assignments:
            raise WaveOperationError('The selected orders are not in this wave', 422)
        ids = [row.id for row in assignments]
        if (
            TaskDetail.query.filter(TaskDetail.wave_assignment_id.in_(ids)).first()
            or OutboundShipmentLines.query.filter(OutboundShipmentLines.wave_assignment_id.in_(ids)).first()
        ):
            raise WaveOperationError(
                'Cannot remove assignments with picking or shipment history; defer their unpicked balance instead'
            )
        _cancel_queue(assignment_ids=ids)
        for allocation in Allocations.query.filter(Allocations.wave_assignment_id.in_(ids)).all():
            if allocation.status == 'COMMITTED':
                raise WaveOperationError('Cannot remove picked stock')
            allocation.wave_assignment_id = None
            if deallocate and allocation.status == 'ALLOCATED':
                release_allocations(db.session, [(allocation, None)], requeue=False)
        for assignment in assignments:
            assignment_ids.append(assignment.id)
            changes.append(
                dict(
                    assignment_id=assignment.id,
                    orderline_id=assignment.orderline_id,
                    before_quantity=assignment.quantity,
                    after_quantity=0,
                )
            )
            changed.append(assignment.orderline.order_id)
            assignment.quantity = 0
            assignment.settled_at = datetime.now(timezone.utc)
            assignment.version += 1
    else:
        proposals = select_wave_lines(profile=wave.wave_profile, order_ids=order_ids, exclude_wave_id=wave_id)
        for proposal in proposals:
            assignment = next((row for row in assignments if row.orderline_id == proposal['orderline_id']), None)
            if assignment is None:
                assignment = WaveOrderlines(
                    wave_id=wave_id, orderline_id=proposal['orderline_id'], quantity=proposal['quantity']
                )
                db.session.add(assignment)
            else:
                assignment.quantity = proposal['quantity']
                assignment.settled_at = None
                assignment.version += 1
            db.session.flush()
            _adopt_reservations(assignment)
            assignment_ids.append(assignment.id)
            changes.append(
                dict(
                    assignment_id=assignment.id,
                    orderline_id=assignment.orderline_id,
                    before_quantity=0,
                    after_quantity=assignment.quantity,
                )
            )
            changed.append(proposal['order_id'])
    db.session.flush()
    validate_line_commitments(db.session, line_ids)
    changed = sorted(set(changed))
    if not remove and wave.auto_allocate and assignment_ids:
        from Web.engine.allocation.requests import queue_orders

        queue_orders(changed, assignment_ids=assignment_ids, priority=wave.priority or 50)
    recompute_for_orders(order_ids)
    recompute_wave_status(wave_id)
    return dict(
        success=True,
        order_count=len(changed),
        added_order_ids=[] if remove else changed,
        removed_order_ids=changed if remove else [],
        removed_order_count=len(changed) if remove else 0,
        assignment_ids=assignment_ids,
        changes=changes,
    )


def queue_wave(wave_id, *, retry_failed=False):
    wave = locked_wave(wave_id)
    if wave.cancelled_at or wave.closed_at:
        raise WaveOperationError('Cannot allocate a finished or cancelled wave')
    ids = [row.id for row in WaveOrderlines.query.filter_by(wave_id=wave_id, settled_at=None).all()]
    if not ids:
        raise WaveOperationError('Wave has no outstanding assignments')
    from Web.engine.allocation.requests import queue_orders

    statistics = queue_orders(
        [row[0] for row in db.session.execute(wave_order_ids(wave_id)).all()],
        assignment_ids=ids,
        priority=wave.priority or 50,
        retry_failed=retry_failed or wave.released_at is not None,
    )
    recompute_wave_status(wave_id)
    return dict(success=True, message='Wave allocation queued successfully', statistics=statistics)


def defer_remainder(wave, *, assignment_ids=None, expected_versions=None, reason=None, preview=False, finish=False,
                    release_reserved=False):
    if finish and assignment_ids is not None:
        raise WaveOperationError('Finishing applies to the whole wave; omit assignment_ids', 422)
    line_ids = [row[0] for row in db.session.query(WaveOrderlines.orderline_id).filter_by(wave_id=wave.id).all()]
    validate_line_commitments(db.session, line_ids)
    order_ids = [
        row[0] for row in db.session.query(Orderlines.order_id).filter(Orderlines.id.in_(line_ids)).distinct().all()
    ]
    query = WaveOrderlines.query.filter_by(wave_id=wave.id)
    if assignment_ids is not None:
        query = query.filter(WaveOrderlines.id.in_(assignment_ids))
    assignments = query.order_by(WaveOrderlines.id).with_for_update().populate_existing().all()
    if assignment_ids is not None and {row.id for row in assignments} != set(assignment_ids):
        raise WaveOperationError('An assignment does not belong to this wave', 422)
    demand = {
        row['wave_assignment_id']: row
        for row in db.session.execute(assignment_demand(assignment_ids=[a.id for a in assignments])).mappings()
    }
    # Before release the operator defers stock that could not be reserved,
    # keeping the allocated portion ready for picking. Once work is released,
    # or the whole wave is explicitly finished, only picked stock must remain.
    preserve_reservations = wave.released_at is None and not finish and not release_reserved

    def deferrable_quantity(row):
        retained = row['allocated_quantity'] if preserve_reservations else row['picked_quantity']
        return row['remaining_quantity'] - retained

    changes = []
    for assignment in assignments:
        if expected_versions is not None and expected_versions.get(str(assignment.id)) != assignment.version:
            raise WaveOperationError('Assignment changed; refresh and retry', assignment_id=assignment.id)
        row = demand[assignment.id]
        if (
            row['remaining_quantity'] < 0
            or row['picked_quantity'] > row['remaining_quantity']
            or row['unallocated_quantity'] < 0
        ):
            raise WaveOperationError(
                'Assignment quantities are inconsistent; resolve them before deferring', assignment_id=assignment.id
            )
        quantity = deferrable_quantity(row)
        changes.append(
            dict(
                assignment_id=assignment.id,
                orderline_id=assignment.orderline_id,
                quantity=int(quantity),
                version=assignment.version,
                before_quantity=assignment.quantity,
                after_quantity=assignment.quantity - int(quantity),
            )
        )
    if finish:
        blockers = [
            dict(assignment_id=row['wave_assignment_id'], quantity=int(row['picked_quantity']))
            for row in demand.values()
            if row['picked_quantity'] > 0
        ]
        open_lines = (
            OutboundShipmentLines.query.join(
                WaveOrderlines, WaveOrderlines.id == OutboundShipmentLines.wave_assignment_id
            )
            .filter(WaveOrderlines.wave_id == wave.id, OutboundShipmentLines.status == 'OPEN')
            .all()
        )
        if blockers or open_lines:
            raise WaveOperationError(
                'Picked stock or open shipments still need shipping before this wave can finish',
                picked_stock=blockers,
                shipments=sorted({line.outbound_shipment_id for line in open_lines}),
            )
    if preview:
        return dict(
            success=True, preview=True, changes=changes, expected_versions={str(a.id): a.version for a in assignments}
        )
    ids = [change['assignment_id'] for change in changes if change['quantity']]
    _cancel_queue(assignment_ids=ids)
    headers = (
        TaskHeader.query.filter(TaskHeader.wave_id == wave.id)
        .order_by(TaskHeader.id)
        .with_for_update(skip_locked=True)
        .all()
    )
    expected_headers = {row[0] for row in db.session.query(TaskHeader.id).filter(TaskHeader.wave_id == wave.id).all()}
    if {header.id for header in headers} != expected_headers:
        raise WaveOperationError('Picking is currently updating this wave; retry')
    work_ids = [] if preserve_reservations else ids
    detail_query = TaskDetail.query.filter(
        TaskDetail.wave_assignment_id.in_(work_ids), TaskDetail.status.notin_(['COMPLETE', 'SHORT', 'CANCELLED'])
    )
    expected_details = {row[0] for row in detail_query.with_entities(TaskDetail.id).all()}
    details = detail_query.order_by(TaskDetail.id).with_for_update(skip_locked=True).populate_existing().all()
    if {detail.id for detail in details} != expected_details:
        raise WaveOperationError('Picking is currently updating this quantity; retry')
    if any(detail.status == 'IN_PROGRESS' for detail in details):
        raise WaveOperationError('A picker is working on this quantity; finish or leave that task before deferring')
    allocation_query = Allocations.query.filter(
        Allocations.wave_assignment_id.in_(work_ids), Allocations.status == 'ALLOCATED'
    )
    expected_allocations = {row[0] for row in allocation_query.with_entities(Allocations.id).all()}
    allocations = allocation_query.order_by(Allocations.id).with_for_update(skip_locked=True).populate_existing().all()
    if {row.id for row in allocations} != expected_allocations:
        raise WaveOperationError('Stock is currently being updated; retry')
    # A pick may have committed between previewing demand and acquiring its
    # header/allocation locks. Never defer the stale quantity in that case.
    current = {
        row['wave_assignment_id']: row
        for row in db.session.execute(assignment_demand(assignment_ids=[a.id for a in assignments])).mappings()
    }
    for change in changes:
        row = current[change['assignment_id']]
        if deferrable_quantity(row) != change['quantity']:
            raise WaveOperationError('Picking changed the available quantity; refresh and retry')
    for detail in details:
        detail.status = 'CANCELLED'
    # The details were cancelled above; the deferred quantity leaves the wave.
    release_allocations(db.session, [(allocation, None) for allocation in allocations], requeue=False)
    for header in headers:
        if header.status not in ('COMPLETE', 'CANCELLED') and all(
            detail.status in ('COMPLETE', 'SHORT', 'CANCELLED') for detail in header.details
        ):
            header.status = 'COMPLETE'
            header.completed_at = datetime.now(timezone.utc)
    for assignment, change in zip(assignments, changes):
        if change['quantity']:
            assignment.quantity -= change['quantity']
            assignment.version += 1
    wave.clustering_requested_at = None
    if finish or (
        assignments and all(row.quantity == 0 for row in WaveOrderlines.query.filter_by(wave_id=wave.id).all())
    ):
        wave.closed_at = datetime.now(timezone.utc)
        wave.close_reason = reason or 'Unpicked remainder deferred'
    validate_line_commitments(db.session, line_ids)
    db.session.flush()
    recompute_for_orders(order_ids)
    recompute_wave_status(wave.id)
    return dict(
        success=True,
        changes=changes,
        reason=reason or 'Unpicked remainder deferred',
        changed_at=datetime.now(timezone.utc).isoformat(),
        status=wave.status,
    )


def change_status(
    wave_id,
    status,
    *,
    expected_current_status=None,
    assignment_ids=None,
    expected_versions=None,
    reason=None,
    preview=False,
):
    target = str(status or '').strip().upper()
    if target not in {'CLUSTERING', 'READY', 'RELEASED', 'CANCELLED', 'DEFER_REMAINDER', 'FINISH'}:
        raise WaveOperationError('Unsupported wave command', 422)
    wave = locked_wave(wave_id, expected_current_status)
    previous = wave.status
    if wave.cancelled_at or wave.closed_at:
        if target == 'FINISH' and wave.closed_at:
            return dict(success=True, wave_id=wave_id, status=wave.status, new_status=wave.status)
        if target == 'CANCELLED' and wave.cancelled_at:
            return dict(success=True, wave_id=wave_id, status=wave.status, new_status=wave.status)
        raise WaveOperationError('Finished or cancelled waves cannot be changed')
    if target in {'DEFER_REMAINDER', 'FINISH'}:
        return defer_remainder(
            wave,
            assignment_ids=assignment_ids,
            expected_versions=expected_versions,
            reason=reason,
            preview=preview,
            finish=target == 'FINISH',
        )
    if target == 'CANCELLED':
        if (
            db.session.query(TaskDetail.id)
            .join(WaveOrderlines, WaveOrderlines.id == TaskDetail.wave_assignment_id)
            .filter(WaveOrderlines.wave_id == wave_id, TaskDetail.status != 'CANCELLED')
            .first()
        ):
            raise WaveOperationError('Cancel linked picking work before cancelling this wave')
        defer_remainder(wave, reason='Wave cancelled')
        wave.cancelled_at = datetime.now(timezone.utc)
    elif target == 'RELEASED':
        line_ids = [row[0] for row in db.session.query(WaveOrderlines.orderline_id).filter_by(wave_id=wave_id).all()]
        validate_line_commitments(db.session, line_ids)
        error = wave_release_error(wave)
        if error:
            raise WaveOperationError(error)
        wave.released_at = datetime.now(timezone.utc)
        release_wave_tasks(wave_id)
    elif target == 'CLUSTERING':
        from Web.engine.lifecycle.signals import compute_wave_readiness

        if not compute_wave_readiness(wave)['all_orderlines_allocated']:
            raise WaveOperationError('Allocate or defer missing quantities before clustering')
        wave.clustering_requested_at = datetime.now(timezone.utc)
    else:
        wave.clustering_requested_at = None
    db.session.flush()
    recompute_for_orders([row[0] for row in db.session.execute(wave_order_ids(wave.id)).all()])
    recompute_wave_status(wave_id)
    return dict(
        success=True,
        wave_id=wave_id,
        old_status=previous,
        new_status=wave.status,
        status=wave.status,
        clustering_requested_at=wave.clustering_requested_at.isoformat() if wave.clustering_requested_at else None,
    )
