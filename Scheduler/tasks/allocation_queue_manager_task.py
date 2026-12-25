"""Allocation Queue Manager scheduled task."""
import logging
from sqlalchemy import func

from Scheduler.decorators import scheduled_task

logger = logging.getLogger(__name__)


@scheduled_task(
    name="Allocation Queue Manager",
    description="Queues orderlines for allocation based on configured order/wave filters and stamps allocation routing onto each queue row."
)
def allocation_queue_manager(config):
    """
    Monitor configured wave/order filters and ensure matching orders are in the allocation queue.

    Each manager acts as a routing rule: when all populated filters match, it queues
    the orderline and stamps the configured allocation type / allocation template id.
    """
    from Web.database import db
    from Web.engine.waves.demand import assignment_demand, unassigned_demand
    from Web.engine.allocation.requests import queue_orders
    from Web.models import ACTIVE_QUEUE_STATUSES, HOLDING_QUEUE_STATUSES, AllocationQueue, Waves, WaveOrderlines, Orders, Orderlines

    def _parse_csv_setting(raw_value):
        return [item.strip().upper() for item in str(raw_value or '').split(',') if item.strip()]

    # Get configuration
    target_wave_statuses_str = config.get(
        'wave_statuses_to_queue',
        default='CREATED',
        type='String',
        description='Comma-separated wave statuses to monitor (e.g., CREATED, RELEASED)'
    )

    target_order_statuses_str = config.get(
        'order_statuses_to_queue',
        default='',
        type='String',
        description='Optional comma-separated order statuses to queue directly (e.g., NEW, READY)'
    )

    target_wave_strategy_ids_str = config.get(
        'wave_strategy_ids',
        default='',
        type='String',
        description='Optional comma-separated wave strategy ids to require on matching waves (e.g., single_order_picking, wholesale_bulk)'
    )

    target_wave_profile_ids_str = config.get(
        'wave_profile_ids',
        default='',
        type='String',
        description='Optional comma-separated wave profile ids to require on matching waves (e.g., single_line_orders)'
    )

    target_order_types_str = config.get(
        'order_types',
        default='',
        type='String',
        description='Optional comma-separated order types to require (e.g., STORE, WHOLESALE)'
    )

    allocation_template_id = int(
        config.get(
            'allocation_template_id',
            default=0,
            type='Integer',
            description='Allocation template id for new queue rows. 0 allocates as the Queue Allocation button does: the template of the wave strategy, or else the pick faces.',
        )
        or 0
    )

    batch_size = config.get(
        'batch_size',
        default=500,
        type='Integer',
        description='Maximum number of orderlines to queue in one run'
    )
    allocation_type = str(
        config.get(
            'allocation_type',
            default='PICK',
            type='String',
            description='Allocation type to stamp onto new queue rows, for example PICK.',
        )
        or ''
    ).strip().upper()
    target_wave_statuses = _parse_csv_setting(target_wave_statuses_str)
    target_order_statuses = _parse_csv_setting(target_order_statuses_str)
    target_wave_strategy_ids = _parse_csv_setting(target_wave_strategy_ids_str)
    target_wave_profile_ids = _parse_csv_setting(target_wave_profile_ids_str)
    target_order_types = _parse_csv_setting(target_order_types_str)

    if not target_wave_statuses and not target_order_statuses and not target_wave_strategy_ids and not target_wave_profile_ids and not target_order_types:
        logger.info("[Allocation Queue Manager] No routing filters configured. Skipping.")
        return {"success": True, "newly_queued": 0}
    if not allocation_type:
        raise ValueError("allocation_type is required")
    if allocation_template_id < 0:
        raise ValueError("allocation_template_id must be 0 or a positive integer")

    logger.info(
        "[Allocation Queue Manager] Checking wave_statuses=%s order_statuses=%s wave_strategy_ids=%s wave_profile_ids=%s order_types=%s allocation_type=%s allocation_template_id=%s",
        target_wave_statuses,
        target_order_statuses,
        target_wave_strategy_ids,
        target_wave_profile_ids,
        target_order_types,
        allocation_type,
        allocation_template_id,
    )

    wave_filters_active = bool(target_wave_statuses or target_wave_strategy_ids or target_wave_profile_ids)
    # ERROR and HELD rows hold their line until retried, released or dismissed
    # (Allocation Problems page).
    active_requests = db.session.query(AllocationQueue.id).filter(
        AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES) + list(HOLDING_QUEUE_STATUSES)),
    )
    demand = assignment_demand().subquery()
    assignments = db.session.query(
        WaveOrderlines.id.label("assignment_id"), Orderlines.order_id,
        Waves.priority,
    ).join(demand, demand.c.wave_assignment_id == WaveOrderlines.id).join(
        Waves, Waves.id == WaveOrderlines.wave_id,
    ).join(Orderlines, Orderlines.id == WaveOrderlines.orderline_id).join(
        Orders, Orders.id == Orderlines.order_id,
    ).filter(WaveOrderlines.settled_at.is_(None), Waves.cancelled_at.is_(None),
             Orders.cancelled_at.is_(None), func.upper(Orders.status) != "CANCELLED",
             demand.c.unallocated_quantity > 0,
             ~active_requests.filter(AllocationQueue.wave_assignment_id == WaveOrderlines.id).exists())
    if target_wave_statuses:
        assignments = assignments.filter(func.upper(Waves.status).in_(target_wave_statuses))
    if target_wave_strategy_ids:
        assignments = assignments.filter(func.upper(Waves.wave_strategy_id).in_(target_wave_strategy_ids))
    if target_wave_profile_ids:
        assignments = assignments.filter(func.upper(Waves.wave_profile_id).in_(target_wave_profile_ids))
    if target_order_statuses:
        assignments = assignments.filter(func.upper(Orders.status).in_(target_order_statuses))
    if target_order_types:
        assignments = assignments.filter(func.upper(Orders.order_type).in_(target_order_types))
    targets = [(row.order_id, row.assignment_id, None, row.priority)
               for row in assignments.order_by(Waves.priority, WaveOrderlines.id).limit(batch_size).all()]
    if not wave_filters_active and len(targets) < batch_size:
        unassigned = unassigned_demand().subquery()
        lines = db.session.query(Orderlines.id, Orderlines.order_id).join(
            Orders, Orders.id == Orderlines.order_id,
        ).join(unassigned, unassigned.c.orderline_id == Orderlines.id).filter(
            Orders.cancelled_at.is_(None), func.upper(Orders.status) != "CANCELLED",
            unassigned.c.unallocated_quantity > 0,
            ~active_requests.filter(
                AllocationQueue.orderline_id == Orderlines.id,
                AllocationQueue.wave_assignment_id.is_(None),
            ).exists(),
        )
        if target_order_statuses:
            lines = lines.filter(func.upper(Orders.status).in_(target_order_statuses))
        if target_order_types:
            lines = lines.filter(func.upper(Orders.order_type).in_(target_order_types))
        targets += [(row.order_id, None, row.id, 50)
                    for row in lines.order_by(Orderlines.id).limit(batch_size - len(targets)).all()]
    newly_queued = 0
    for order_id, assignment_id, line_id, priority in targets:
        try:
            with db.session.begin_nested():
                result = queue_orders([order_id],
                    assignment_ids=[assignment_id] if assignment_id is not None else None,
                    orderline_ids=[line_id] if line_id is not None else None,
                    allocation_type=allocation_type, allocation_template_id=allocation_template_id or None,
                    priority=priority if priority is not None else 50)
                newly_queued += result["newly_queued"]
        except (ValueError, LookupError) as error:
            logger.error("[Allocation Queue Manager] Cannot queue order %s: %s", order_id, error)

    db.session.commit()
    logger.info(f"[Allocation Queue Manager] Successfully queued {newly_queued} orderlines.")

    # Allocate what was just queued now, in this run, rather than waiting for
    # the processor's next run (queue_orders registered the new rows).
    allocated = {"allocated": 0}
    if newly_queued:
        from Web.engine.allocation.opportunities import drain_allocation_opportunities

        allocated = drain_allocation_opportunities()
        logger.info(f"[Allocation Queue Manager] Allocated {allocated.get('allocated', 0)} of them straight away.")
    
    return {
        "success": True, 
        "newly_queued": newly_queued,
        "allocated_now": int(allocated.get("allocated", 0)),
        "allocation_type": allocation_type,
        "allocation_template_id": allocation_template_id,
        "wave_statuses_checked": target_wave_statuses,
        "order_statuses_checked": target_order_statuses,
        "wave_strategy_ids_checked": target_wave_strategy_ids,
        "wave_profile_ids_checked": target_wave_profile_ids,
        "order_types_checked": target_order_types,
    }
