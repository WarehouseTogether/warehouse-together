from dataclasses import dataclass
from typing import Optional
from sqlalchemy import and_, func, or_, text
from sqlalchemy.exc import SQLAlchemyError
from Web.database import db
from Web.models import (
    ACTIVE_QUEUE_STATUSES,
    AllocationQueue,
    Allocations,
    AllocationTemplates,
    Inventory,
    ReplenishmentTriggerLevels,
    TaskHeader,
    TaskDetail,
    Locations,
    LocationTypes,
    LocationLocks,
    Orders,
    Orderlines,
    Products,
    QueueStatus,
    WaveOrderlines,
    Waves,
    AreaZones,
    utc_now,
)
from Web.engine.ownership import resolve_product_scope
from Web.engine.inventory.service import SHORT_HOLD_ALLOCATION_TYPE
import logging
from datetime import datetime, timezone

DEFAULT_REPLENISHMENT_TASK_HEADER_STATUS = "RELEASED"
ALLOWED_REPLENISHMENT_TASK_HEADER_STATUSES = {"PLANNED", "RELEASED"}
DEFAULT_REPLENISHMENT_TASK_DETAIL_STATUS = "RELEASED"
ALLOWED_REPLENISHMENT_TASK_DETAIL_STATUSES = {"PLANNED", "RELEASED"}
OPEN_REPLENISHMENT_HEADER_STATUSES = ['PLANNED', 'ASSIGNED', 'IN_PROGRESS', 'IN PROGRESS', 'RELEASED']
OPEN_REPLENISHMENT_DETAIL_STATUSES = ["PLANNED", "ASSIGNED", "IN_PROGRESS", "IN PROGRESS", "RELEASED", "PARTIAL"]
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES  # noqa: E402
MIN_MAX_REPLENISHMENT_TASK_SUBTYPE = "MIN_MAX_REPLENISHMENT"
DYNAMIC_REPLENISHMENT_TASK_SUBTYPE = "DYNAMIC_REPLENISHMENT"
DYNAMIC_DESTINATION_STRATEGIES = {"TOP_UP_FIRST", "EMPTY_FIRST", "SORT_SEQUENCE"}


@dataclass(frozen=True)
class ReplenishmentRequest:
    product_id: str
    owner_id: str
    to_location_id: str
    requested_quantity: int
    task_subtype: Optional[str] = None
    reference: Optional[str] = None


def _normalize_replenishment_status(status_value, default_status, allowed_statuses, status_label):
    normalized_status = (
        str(status_value or default_status)
        .strip()
        .upper()
        .replace(" ", "_")
    )
    if normalized_status not in allowed_statuses:
        logging.warning(
            "Invalid replenishment %s status '%s'. Falling back to %s.",
            status_label,
            status_value,
            default_status,
        )
        return default_status
    return normalized_status


def _normalize_task_header_status(task_header_status):
    return _normalize_replenishment_status(
        task_header_status,
        DEFAULT_REPLENISHMENT_TASK_HEADER_STATUS,
        ALLOWED_REPLENISHMENT_TASK_HEADER_STATUSES,
        "task header",
    )


def _normalize_task_detail_status(task_detail_status):
    return _normalize_replenishment_status(
        task_detail_status,
        DEFAULT_REPLENISHMENT_TASK_DETAIL_STATUS,
        ALLOWED_REPLENISHMENT_TASK_DETAIL_STATUSES,
        "task detail",
    )


def _normalize_allocation_template_id(allocation_template_id):
    if allocation_template_id in (None, "", 0, "0"):
        return None
    return int(allocation_template_id)


def _get_allocation_template(allocation_template_id):
    normalized_id = _normalize_allocation_template_id(allocation_template_id)
    if normalized_id is None:
        return None

    template = AllocationTemplates.query.get(normalized_id)
    if not template:
        raise ValueError(f"Allocation template id {normalized_id} not found")
    if not template.is_active:
        raise ValueError(f"Allocation template '{template.code}' is inactive")
    if not template.sequences:
        raise ValueError(f"Allocation template '{template.code}' has no sequences")
    return template


def _resolve_replenishment_owner_id(location_id, product_id):
    destination_owner_ids = [
        row[0]
        for row in db.session.query(Inventory.owner_id)
        .filter(
            Inventory.location_id == location_id,
            Inventory.product_id == product_id,
        )
        .distinct()
        .all()
    ]
    destination_owner_ids = [owner_id for owner_id in destination_owner_ids if owner_id]
    if len(destination_owner_ids) == 1:
        return destination_owner_ids[0]
    if len(destination_owner_ids) > 1:
        raise ValueError(
            f"Multiple owners hold product {product_id} at location {location_id}; owner-scoped replenishment trigger is required"
        )

    product = db.session.query(Products).filter(Products.id == product_id).first()
    if not product:
        raise ValueError(f"Product {product_id} not found")
    _, owner = resolve_product_scope(product, session=db.session)
    return owner.id


def _resolve_trigger_owner_id(trigger_level, location_id, product_id):
    owner_id = getattr(trigger_level, "owner_id", None)
    if owner_id:
        return owner_id

    try:
        return _resolve_replenishment_owner_id(location_id, product_id)
    except ValueError as exc:
        raise ValueError(
            f"Replenishment trigger {getattr(trigger_level, 'id', None)} for product {product_id} "
            f"at location {location_id} does not have owner_id and could not be resolved: {exc}"
        ) from exc


def _sum_current_quantity(location_id, product_id, owner_id):
    return db.session.query(
        func.sum(Inventory.quantity)
    ).filter(
        Inventory.location_id == location_id,
        Inventory.product_id == product_id,
        Inventory.owner_id == owner_id,
        Inventory.condition.has(allocatable=True),
    ).scalar() or 0


def _result(status, message, **extra):
    return {
        "status": status,
        "message": message,
        **extra,
    }


def _parse_csv_setting(raw_value):
    return [item.strip().upper() for item in str(raw_value or "").split(",") if item.strip()]


def _normalize_destination_strategy(value):
    normalized = str(value or "TOP_UP_FIRST").strip().upper()
    if normalized not in DYNAMIC_DESTINATION_STRATEGIES:
        logging.warning(
            "Invalid dynamic replenishment destination strategy '%s'. Falling back to TOP_UP_FIRST.",
            value,
        )
        return "TOP_UP_FIRST"
    return normalized


def _lock_replenishment_scope(location_id, product_id, owner_id):
    bind = db.session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return

    scope_key = f"REPLENISHMENT|{location_id}|{product_id}|{owner_id}"
    db.session.execute(
        text("select pg_advisory_xact_lock(hashtext(:scope_key))"),
        {"scope_key": scope_key},
    )


def _lock_dynamic_destination_scope(location_id):
    bind = db.session.get_bind()
    dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
    if dialect_name != "postgresql":
        return

    scope_key = f"DYNAMIC_REPLENISHMENT_DESTINATION|{location_id}"
    db.session.execute(
        text("select pg_advisory_xact_lock(hashtext(:scope_key))"),
        {"scope_key": scope_key},
    )
    (db.session.query(Locations).filter(Locations.id == location_id)
        .with_for_update(of=Locations).populate_existing().first())


def _remaining_replenishment_quantity():
    return func.least(
        func.greatest(func.coalesce(TaskDetail.planned_quantity, 0) - func.coalesce(TaskDetail.actual_quantity, 0), 0),
        func.greatest(func.coalesce(Allocations.quantity, 0), 0),
    )


def _open_replenishment_query(*columns):
    """Only executable remaining work covers replenishment demand or capacity."""
    return (db.session.query(*columns).select_from(TaskDetail)
        .join(TaskDetail.header)
        .join(Allocations, TaskDetail.allocation_id == Allocations.id)
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(
            TaskHeader.task_type == "REPLENISHMENT",
            TaskHeader.status.in_(OPEN_REPLENISHMENT_HEADER_STATUSES),
            TaskDetail.status.in_(OPEN_REPLENISHMENT_DETAIL_STATUSES),
            Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
            _remaining_replenishment_quantity() > 0,
        ))


def _sum_incomplete_replenishment_quantity(location_id, product_id, owner_id):
    return _open_replenishment_query(func.sum(_remaining_replenishment_quantity())).filter(
        TaskDetail.to_location_id == location_id,
        TaskDetail.product_id == product_id,
        Inventory.owner_id == owner_id,
    ).scalar() or 0


def _skip_existing_replenishment_request(location_id, product_id, owner_id):
    incomplete_quantity = int(_sum_incomplete_replenishment_quantity(location_id, product_id, owner_id) or 0)
    if incomplete_quantity <= 0:
        return None

    return _result(
        "skipped",
        "Open replenishment already exists for this product, owner, and destination.",
        location_id=location_id,
        product_id=product_id,
        owner_id=owner_id,
        incomplete_quantity=incomplete_quantity,
    )


def _get_or_create_replenishment_queue_context(
    product_id,
    owner_id,
    to_location_id,
    requested_quantity,
    allocation_template_id=None,
):
    """Lock and reuse active replenishment demand, refreshing its requested quantity."""
    queue_entry = (
        db.session.query(AllocationQueue)
        .filter(
            AllocationQueue.orderline_id.is_(None),
            AllocationQueue.product_id == product_id,
            AllocationQueue.owner_id == owner_id,
            AllocationQueue.to_location_id == to_location_id,
            AllocationQueue.allocation_type == "REPLENISHMENT",
            # An ERROR row holds this demand until someone fixes or retries it.
            AllocationQueue.status.in_(list(ACTIVE_QUEUE_STATUSES) + [QueueStatus.ERROR]),
        )
        .order_by(AllocationQueue.id.desc())
        .with_for_update()
        .first()
    )
    attempted_at = datetime.now(timezone.utc)

    if queue_entry:
        if queue_entry.status == QueueStatus.ERROR:
            return queue_entry, False, None
        template = _get_allocation_template(queue_entry.allocation_template_id)
        # The caller's request reflects current stock and open work; the old
        # figure was planned against stock that has since changed.
        queue_entry.requested_quantity = int(requested_quantity)
        if queue_entry.status == QueueStatus.FAILED:
            # Waiting for stock: no attempt until a change reopens it.
            return queue_entry, False, template
        queue_entry.attempt_count = int(queue_entry.attempt_count or 0) + 1
        queue_entry.last_attempt_at = attempted_at
        return queue_entry, False, template

    normalized_template_id = _normalize_allocation_template_id(allocation_template_id)
    template = _get_allocation_template(normalized_template_id)

    queue_entry = AllocationQueue(
        product_id=product_id,
        owner_id=owner_id,
        requested_quantity=int(requested_quantity),
        to_location_id=to_location_id,
        allocation_template_id=normalized_template_id,
        allocation_type="REPLENISHMENT",
        priority=50,
        status=QueueStatus.PROCESSING,
        attempt_count=1,
        last_attempt_at=attempted_at,
    )
    db.session.add(queue_entry)
    db.session.flush()
    return queue_entry, True, template


def _build_replenishment_allocation(queue_entry, inventory_row, quantity):
    allocation = Allocations(
        allocation_type="REPLENISHMENT",
        inventory_id=inventory_row.id,
        quantity=int(quantity),
        allocation_date=utc_now(),
        status="ALLOCATED",
        allocation_queue_id=queue_entry.id,
    )
    db.session.add(allocation)
    db.session.flush()
    return allocation


def _allocate_replenishment(queue_entry, template, quantity_needed):
    """Reserve source stock for a replenishment with the shared allocator step.

    The same planner, step rules, locking and rechecks as order lines: the
    template's rules, or the default ``replenish_from`` search, never taking
    stock already in the destination. Returns (allocations, remaining).
    Template and rule problems raise ``AllocationRuleError``.
    """
    from Web.engine.allocation.allocate_orders import _append_log, plan_steps_for_row
    from Web.engine.allocation.planning import plan_candidates

    steps = plan_steps_for_row(
        queue_entry, template, default_flag="replenish_from", quantity_needed=int(quantity_needed),
        product_id=queue_entry.product_id, owner_id=queue_entry.owner_id,
    )
    plan = plan_candidates(
        db.session,
        product_id=queue_entry.product_id,
        owner_id=queue_entry.owner_id,
        quantity=int(quantity_needed),
        steps=steps,
        excluded_location_id=queue_entry.to_location_id,
        log=lambda message: _append_log(queue_entry, message),
    )
    allocations = [
        _build_replenishment_allocation(queue_entry, inventory_row, quantity)
        for inventory_row, quantity in plan.lines
    ]
    # Source stock skipped because another transaction held it: the caller
    # retries next run instead of waiting for a stock change.
    queue_entry._skipped_in_use = int(plan.skipped_in_use)
    return allocations, int(plan.remaining)


def _allocate_replenishment_via_template(queue_entry, template, quantity_needed):
    return _allocate_replenishment(queue_entry, template, quantity_needed)


def _allocate_replenishment_via_fallback(queue_entry, quantity_needed):
    return _allocate_replenishment(queue_entry, None, quantity_needed)


def _create_replenishment_task_from_allocations(
    allocations,
    *,
    product_id,
    owner_id,
    to_location_id,
    task_header_status,
    task_detail_status,
    task_subtype=None,
    reference=None,
):
    task_reference = reference or f"REPLEN_{product_id}_{to_location_id}"
    new_task_headers = []
    allocation_groups = {}

    for allocation in allocations:
        inventory_row = allocation.inventory
        group_key = (
            product_id,
            owner_id,
            to_location_id,
            inventory_row.location_id,
            inventory_row.container_id,
        )
        allocation_groups.setdefault(group_key, []).append(allocation)

    for grouped_allocations in allocation_groups.values():
        new_task_header = TaskHeader(
            task_type='REPLENISHMENT',
            task_subtype=task_subtype,
            status=task_header_status,
            priority=50,
            reference=task_reference,
        )
        db.session.add(new_task_header)
        db.session.flush()

        for sequence, allocation in enumerate(grouped_allocations, start=1):
            inventory_row = allocation.inventory
            new_task_detail = TaskDetail(
                task_header_id=new_task_header.id,
                sequence=sequence,
                status=task_detail_status,
                product_id=inventory_row.product_id,
                planned_quantity=allocation.quantity,
                from_location_id=inventory_row.location_id,
                to_location_id=to_location_id,
                from_container_id=inventory_row.container_id,
                allocation_id=allocation.id,
            )
            db.session.add(new_task_detail)
        new_task_headers.append(new_task_header)

    return new_task_headers


def create_replenishment_task(
    replenishment_request,
    *,
    task_header_status=DEFAULT_REPLENISHMENT_TASK_HEADER_STATUS,
    task_detail_status=DEFAULT_REPLENISHMENT_TASK_DETAIL_STATUS,
    allocation_template_id=None,
    allow_additional_work=False,
):
    """Create a replenishment task from a pre-planned replenishment request.

    allow_additional_work is reserved for planners that hold the demand lock
    and have already deducted all executable open work from their request.
    """
    session = db.session
    task_header_status = _normalize_task_header_status(task_header_status)
    task_detail_status = _normalize_task_detail_status(task_detail_status)
    try:
        requested_quantity = int(replenishment_request.requested_quantity or 0)
        if requested_quantity <= 0:
            return _result(
                "skipped",
                "Requested replenishment quantity zero or negative.",
                location_id=replenishment_request.to_location_id,
                product_id=replenishment_request.product_id,
                owner_id=replenishment_request.owner_id,
                requested_quantity=requested_quantity,
            )

        _lock_replenishment_scope(
            replenishment_request.to_location_id,
            replenishment_request.product_id,
            replenishment_request.owner_id,
        )
        existing_result = _skip_existing_replenishment_request(
            replenishment_request.to_location_id,
            replenishment_request.product_id,
            replenishment_request.owner_id,
        )
        if existing_result and not allow_additional_work:
            session.commit()
            return existing_result

        queue_entry, queue_created, template = _get_or_create_replenishment_queue_context(
            replenishment_request.product_id,
            replenishment_request.owner_id,
            replenishment_request.to_location_id,
            requested_quantity,
            allocation_template_id=allocation_template_id,
        )

        if queue_entry.status == QueueStatus.ERROR:
            session.commit()
            return _result(
                "skipped",
                "An earlier request for this replenishment is in ERROR; fix or retry it first.",
                location_id=replenishment_request.to_location_id,
                product_id=replenishment_request.product_id,
                owner_id=replenishment_request.owner_id,
                requested_quantity=requested_quantity,
                queue_id=int(queue_entry.id),
            )
        if queue_entry.status == QueueStatus.FAILED:
            # A FAILED request found no source stock and waits for a change
            # (a putaway, move or release of this product, or a rule edit)
            # to reopen it; re-running the same search every cycle can't help.
            session.commit()
            return _result(
                "skipped",
                "Waiting for source stock; the request reopens when stock changes.",
                location_id=replenishment_request.to_location_id,
                product_id=replenishment_request.product_id,
                owner_id=replenishment_request.owner_id,
                requested_quantity=requested_quantity,
                queue_id=int(queue_entry.id),
            )

        from Web.engine.allocation.allocate_orders import AllocationRuleError, _append_log
        try:
            # Planning writes nothing until it succeeds, so a rule error
            # leaves no partial allocations behind.
            if template:
                allocations, remaining_quantity = _allocate_replenishment_via_template(
                    queue_entry,
                    template,
                    requested_quantity,
                )
            else:
                allocations, remaining_quantity = _allocate_replenishment_via_fallback(
                    queue_entry,
                    requested_quantity,
                )
        except (AllocationRuleError, SQLAlchemyError) as rule_error:
            if isinstance(rule_error, SQLAlchemyError):
                if not getattr(rule_error, "allocation_rule_code", None):
                    raise
                # The rule's SQL failed and aborted the transaction: record
                # the ERROR on a fresh one.
                queue_values = {
                    "id": queue_entry.id, "product_id": queue_entry.product_id, "owner_id": queue_entry.owner_id,
                    "to_location_id": queue_entry.to_location_id,
                    "allocation_template_id": queue_entry.allocation_template_id,
                }
                session.rollback()
                queue_entry = session.get(AllocationQueue, queue_values["id"]) if queue_values["id"] else None
                if queue_entry is None:
                    queue_values.pop("id")
                    queue_entry = AllocationQueue(
                        **queue_values, requested_quantity=int(requested_quantity), allocation_type="REPLENISHMENT",
                        priority=50, attempt_count=1, last_attempt_at=utc_now(),
                    )
                    session.add(queue_entry)
                rule_error = (
                    f"Allocation search rule '{rule_error.allocation_rule_code}' failed; fix its SQL, then retry: "
                    f"{getattr(rule_error, 'orig', rule_error)}"
                )
            # A template or rule problem a person must fix: ERROR, shown on
            # the Allocation Problems page; editing the rule reopens it.
            queue_entry.status = QueueStatus.ERROR
            _append_log(queue_entry, str(rule_error))
            session.commit()
            return _result(
                "error",
                f"Allocation rule problem: {rule_error}",
                location_id=replenishment_request.to_location_id,
                product_id=replenishment_request.product_id,
                owner_id=replenishment_request.owner_id,
                error_type="rule",
                queue_id=int(queue_entry.id),
            )

        if not allocations and getattr(queue_entry, "_skipped_in_use", 0):
            queue_entry.status = QueueStatus.UNPROCESSED
            _append_log(queue_entry, "Source stock was in use by another transaction; retrying on the next run.")
            session.commit()
            return _result(
                "skipped",
                "Source stock in use; retrying on the next run.",
                location_id=replenishment_request.to_location_id,
                product_id=replenishment_request.product_id,
                owner_id=replenishment_request.owner_id,
                requested_quantity=requested_quantity,
            )
        if not allocations:
            queue_entry.status = QueueStatus.FAILED
            _append_log(queue_entry, "No available source locations for replenishment; waiting for stock.")
            session.commit()
            logging.debug(
                "No available source locations for replenishment of product %s owner %s to %s.",
                replenishment_request.product_id,
                replenishment_request.owner_id,
                replenishment_request.to_location_id,
            )
            return _result(
                "skipped",
                "No available source locations for replenishment.",
                location_id=replenishment_request.to_location_id,
                product_id=replenishment_request.product_id,
                owner_id=replenishment_request.owner_id,
                requested_quantity=requested_quantity,
            )

        queue_entry.status = QueueStatus.COMPLETED
        new_task_headers = _create_replenishment_task_from_allocations(
            allocations,
            product_id=replenishment_request.product_id,
            owner_id=replenishment_request.owner_id,
            to_location_id=replenishment_request.to_location_id,
            task_header_status=task_header_status,
            task_detail_status=task_detail_status,
            task_subtype=replenishment_request.task_subtype,
            reference=replenishment_request.reference,
        )
        task_header_ids = [int(header.id) for header in new_task_headers]
        _append_log(
            queue_entry,
            f"Allocated {sum(int(a.quantity or 0) for a in allocations)} unit(s); replenishment task "
            f"header(s) {', '.join(str(i) for i in task_header_ids)} created.",
            flush=False,
        )
        session.commit()

        moved_quantity = sum(int(allocation.quantity or 0) for allocation in allocations)
        short_info = f" Remaining unallocated request: {remaining_quantity}." if remaining_quantity > 0 else ""
        message = (
            f"Created {len(new_task_headers)} replenishment task header(s) "
            f"(Header IDs: {', '.join(str(header_id) for header_id in task_header_ids)}) to "
            f"{replenishment_request.to_location_id} for {moved_quantity} units of product "
            f"{replenishment_request.product_id} using {len(allocations)} allocation(s).{short_info}"
        )
        logging.info(message)
        return _result(
            "created",
            message,
            task_header_id=task_header_ids[0],
            task_header_ids=task_header_ids,
            task_header_count=len(task_header_ids),
            location_id=replenishment_request.to_location_id,
            product_id=replenishment_request.product_id,
            owner_id=replenishment_request.owner_id,
            requested_quantity=requested_quantity,
            allocated_quantity=int(moved_quantity),
            remaining_quantity=int(remaining_quantity),
            allocation_count=len(allocations),
            task_subtype=replenishment_request.task_subtype,
        )
    except ValueError as e:
        session.rollback()
        logging.error(
            "Validation error creating replenishment task for L:%s P:%s O:%s: %s",
            replenishment_request.to_location_id,
            replenishment_request.product_id,
            replenishment_request.owner_id,
            str(e),
            exc_info=True,
        )
        return _result(
            "error",
            f"An error occurred: {str(e)}",
            location_id=replenishment_request.to_location_id,
            product_id=replenishment_request.product_id,
            owner_id=replenishment_request.owner_id,
            error_type="validation",
        )
    except SQLAlchemyError as e:
        session.rollback()
        logging.error(
            "Database error creating replenishment task for L:%s P:%s O:%s: %s",
            replenishment_request.to_location_id,
            replenishment_request.product_id,
            replenishment_request.owner_id,
            str(e),
            exc_info=True,
        )
        return _result(
            "error",
            f"An error occurred: {str(e)}",
            location_id=replenishment_request.to_location_id,
            product_id=replenishment_request.product_id,
            owner_id=replenishment_request.owner_id,
            error_type="database",
        )


def calculate_replenishments_by_product_and_location(
    location_id,
    product_id,
    owner_id=None,
    task_header_status=DEFAULT_REPLENISHMENT_TASK_HEADER_STATUS,
    task_detail_status=DEFAULT_REPLENISHMENT_TASK_DETAIL_STATUS,
    allocation_template_id=None,
):
    """
    Calculate and create replenishment tasks for a given location and product.
    
    Args:
    - location_id (str): The location identifier.
    - product_id (str): The product identifier.
    
    Returns:
    - str: Message indicating the result of the replenishment calculation.
    """
    session = db.session
    task_header_status = _normalize_task_header_status(task_header_status)
    task_detail_status = _normalize_task_detail_status(task_detail_status)
    try:
        trigger_query = db.session.query(
            ReplenishmentTriggerLevels
        ).filter(
            ReplenishmentTriggerLevels.location_id == location_id,
            ReplenishmentTriggerLevels.item_id == product_id
        )
        if owner_id:
            trigger_query = trigger_query.filter(ReplenishmentTriggerLevels.owner_id == owner_id)

        trigger_levels = trigger_query.with_for_update().all()

        if not trigger_levels:
            return _result(
                "skipped",
                f"No replenishment trigger level set for product {product_id} at location {location_id}.",
                location_id=location_id,
                product_id=product_id,
                owner_id=owner_id,
            )

        if len(trigger_levels) > 1:
            raise ValueError(
                f"Multiple replenishment trigger levels exist for product {product_id} at location {location_id}; "
                "owner_id is required"
            )

        trigger_level = trigger_levels[0]
        trigger_owner_id = _resolve_trigger_owner_id(trigger_level, location_id, product_id)
        # Read stock and open work under the scope lock so the shortfall below
        # can be tasked on top of open work without double counting it.
        _lock_replenishment_scope(location_id, product_id, trigger_owner_id)
        current_quantity = _sum_current_quantity(location_id, product_id, trigger_owner_id)
        
        min_level = trigger_level.min
        max_level = trigger_level.max # Fetch max level here too

        # Check for incomplete REPLENISHMENT TaskDetails planned into the location
        total_incomplete_quantity = _sum_incomplete_replenishment_quantity(location_id, product_id, trigger_owner_id)

        # If the contents are below the min and there is no incomplete replenishment
        if current_quantity + total_incomplete_quantity < min_level:
            needed_quantity = int(max_level - (current_quantity + total_incomplete_quantity))
            if needed_quantity <= 0:
                logging.warning(f"Calculated move quantity is zero or negative for product {product_id} at location {location_id}. Skipping task creation.")
                session.commit()  # Release the trigger row and scope locks.
                return _result(
                    "skipped",
                    "Calculated move quantity zero or negative.",
                    location_id=location_id,
                    product_id=product_id,
                    owner_id=trigger_owner_id,
                    current_quantity=int(current_quantity),
                    incomplete_quantity=int(total_incomplete_quantity),
                )

            return create_replenishment_task(
                ReplenishmentRequest(
                    product_id=product_id,
                    owner_id=trigger_owner_id,
                    to_location_id=location_id,
                    requested_quantity=needed_quantity,
                    task_subtype=MIN_MAX_REPLENISHMENT_TASK_SUBTYPE,
                    reference=f"REPLEN_MIN_MAX_{product_id}_{trigger_owner_id}_{location_id}",
                ),
                task_header_status=task_header_status,
                task_detail_status=task_detail_status,
                allocation_template_id=allocation_template_id,
                # needed_quantity already deducts open work: top up the rest.
                allow_additional_work=True,
            )
        else:
            logging.debug(f"No replenishment needed or already in progress for product {product_id} at location {location_id}.")
            session.commit()  # Release the trigger row and scope locks.
            return _result(
                "skipped",
                "No replenishment needed or already in progress.",
                location_id=location_id,
                product_id=product_id,
                owner_id=trigger_owner_id,
                current_quantity=int(current_quantity),
                incomplete_quantity=int(total_incomplete_quantity),
                min_level=int(min_level),
            )
    except ValueError as e:
        session.rollback()
        logging.error(f"Validation error calculating replenishment for L:{location_id} P:{product_id}: {str(e)}", exc_info=True)
        return _result(
            "error",
            f"An error occurred: {str(e)}",
            location_id=location_id,
            product_id=product_id,
            owner_id=owner_id,
            error_type="validation",
        )
    except SQLAlchemyError as e:
        session.rollback()
        logging.error(f"An error occurred calculating replenishment for L:{location_id} P:{product_id}: {str(e)}", exc_info=True)
        return _result(
            "error",
            f"An error occurred: {str(e)}",
            location_id=location_id,
            product_id=product_id,
            owner_id=owner_id,
            error_type="database",
        )
    # finally:
        # session.close() # Let the caller manage session lifecycle


def _build_dynamic_demand_query(
    *,
    order_statuses_to_consider,
    only_consider_orders_in_waves,
    wave_statuses_to_consider,
):
    from Web.engine.orders.demand import orderline_demand
    from Web.engine.waves.demand import assignment_demand

    if only_consider_orders_in_waves:
        demand = assignment_demand().subquery()
        remaining_qty = demand.c.unallocated_quantity
        query = db.session.query(
            Orderlines.product_id.label("product_id"),
            Orderlines.owner_id.label("owner_id"),
            func.sum(remaining_qty).label("remaining_quantity"),
        ).select_from(Orderlines).join(Orders, Orders.id == Orderlines.order_id).join(
            demand, demand.c.orderline_id == Orderlines.id,
        ).join(WaveOrderlines, WaveOrderlines.id == demand.c.wave_assignment_id).join(
            Waves, Waves.id == WaveOrderlines.wave_id,
        ).filter(WaveOrderlines.settled_at.is_(None), Waves.cancelled_at.is_(None))
        wave_statuses = _parse_csv_setting(wave_statuses_to_consider)
        if wave_statuses:
            query = query.filter(func.upper(Waves.status).in_(wave_statuses))
    else:
        demand = orderline_demand().subquery()
        remaining_qty = demand.c.unallocated_quantity
        query = db.session.query(
            Orderlines.product_id.label("product_id"),
            Orderlines.owner_id.label("owner_id"),
            func.sum(remaining_qty).label("remaining_quantity"),
        ).select_from(Orderlines).join(Orders, Orders.id == Orderlines.order_id).join(
            demand, demand.c.id == Orderlines.id,
        )
    query = query.filter(
        Orders.cancelled_at.is_(None),
        func.upper(func.trim(func.coalesce(Orders.status, ""))) != "CANCELLED",
        remaining_qty > 0,
        ~db.session.query(ReplenishmentTriggerLevels.id)
            .filter(ReplenishmentTriggerLevels.item_id == Orderlines.product_id)
            .filter(ReplenishmentTriggerLevels.owner_id == Orderlines.owner_id).exists(),
    )
    order_statuses = _parse_csv_setting(order_statuses_to_consider)
    if order_statuses:
        query = query.filter(func.upper(Orders.status).in_(order_statuses))

    return query.group_by(
        Orderlines.product_id,
        Orderlines.owner_id,
    ).order_by(
        Orderlines.product_id.asc(),
        Orderlines.owner_id.asc(),
    )


def _eligible_dynamic_location_base_query(product_id=None, owner_id=None, area_id=None, *, for_destination=False):
    query = db.session.query(
        Locations.id.label("location_id"),
        Locations.sort_sequence.label("sort_sequence"),
    ).join(
        LocationTypes, Locations.location_type_id == LocationTypes.id
    ).filter(
        LocationTypes.pick_from == True,
    )

    if for_destination:
        query = query.outerjoin(LocationLocks, Locations.location_lock_id == LocationLocks.id).filter(
            or_(Locations.location_lock_id.is_(None), and_(LocationLocks.status == "ACTIVE", LocationLocks.in_lock.is_(False)))
        )

    static_trigger_query = db.session.query(ReplenishmentTriggerLevels.id).filter(
        ReplenishmentTriggerLevels.location_id == Locations.id,
    )
    query = query.filter(~static_trigger_query.exists())

    normalized_area_id = str(area_id or "").strip()
    if normalized_area_id:
        query = query.join(
            AreaZones, Locations.zone_id == AreaZones.zone_id
        ).filter(
            AreaZones.area_id == normalized_area_id
        )

    return query


def _get_eligible_dynamic_location_ids(product_id=None, owner_id=None, area_id=None):
    rows = _eligible_dynamic_location_base_query(product_id=product_id, owner_id=owner_id, area_id=area_id).all()
    return [row.location_id for row in rows]


def _sum_dynamic_current_quantity(product_id, owner_id, area_id=None):
    location_ids = _get_eligible_dynamic_location_ids(product_id=product_id, owner_id=owner_id, area_id=area_id)
    if not location_ids:
        return 0

    # Held units (short pick, pending a count) count as present: topping up
    # behind a suspected loss could flood the face with stock before the
    # count says whether the units are really gone.
    reserved = db.session.query(
        Allocations.inventory_id.label("inventory_id"),
        func.sum(Allocations.quantity).label("quantity"),
    ).filter(
        Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
        Allocations.allocation_type.is_distinct_from(SHORT_HOLD_ALLOCATION_TYPE),
    ).group_by(Allocations.inventory_id).subquery()
    return (db.session.query(func.sum(func.greatest(Inventory.quantity - func.coalesce(reserved.c.quantity, 0), 0)))
        .outerjoin(reserved, Inventory.id == reserved.c.inventory_id)
        .join(Locations, Inventory.location_id == Locations.id)
        .outerjoin(LocationLocks, Locations.location_lock_id == LocationLocks.id)
        .filter(
            Inventory.location_id.in_(location_ids),
            Inventory.condition.has(allocatable=True),
            Inventory.product_id == product_id,
            Inventory.owner_id == owner_id,
            or_(Locations.location_lock_id.is_(None), and_(LocationLocks.status == "ACTIVE", LocationLocks.out_lock.is_(False))),
        ).scalar() or 0)


def _sum_dynamic_open_replenishment_quantity(product_id, owner_id, area_id=None):
    location_ids = _get_eligible_dynamic_location_ids(product_id=product_id, owner_id=owner_id, area_id=area_id)
    if not location_ids:
        return 0

    return _open_replenishment_query(func.sum(_remaining_replenishment_quantity())).filter(
        TaskDetail.to_location_id.in_(location_ids),
        TaskDetail.product_id == product_id,
        Inventory.owner_id == owner_id,
    ).scalar() or 0


def _get_dynamic_location_snapshots(product_id, owner_id=None, area_id=None, *, location_id=None):
    location_rows = _eligible_dynamic_location_base_query(
        product_id=product_id,
        owner_id=owner_id,
        area_id=area_id,
        for_destination=True,
    )
    if location_id is not None:
        location_rows = location_rows.filter(Locations.id == location_id)
    location_rows = location_rows.order_by(
        Locations.sort_sequence.asc().nulls_last(),
        Locations.id.asc(),
    ).all()
    location_ids = [row.location_id for row in location_rows]
    snapshots = {
        row.location_id: {
            "location_id": row.location_id,
            "sort_sequence": row.sort_sequence,
            "product_ids": set(),
        }
        for row in location_rows
    }
    if not location_ids:
        return []

    inventory_rows = db.session.query(
        Inventory.location_id,
        Inventory.product_id,
    ).filter(
        Inventory.location_id.in_(location_ids),
        Inventory.quantity > 0,
    ).distinct().all()
    for row in inventory_rows:
        if row.location_id in snapshots and row.product_id:
            snapshots[row.location_id]["product_ids"].add(row.product_id)

    open_replenishment_rows = _open_replenishment_query(
        TaskDetail.to_location_id.label("location_id"),
        TaskDetail.product_id.label("product_id"),
    ).filter(
        TaskDetail.to_location_id.in_(location_ids),
        TaskDetail.product_id.isnot(None),
    ).distinct().all()
    for row in open_replenishment_rows:
        if row.location_id in snapshots and row.product_id:
            snapshots[row.location_id]["product_ids"].add(row.product_id)

    return list(snapshots.values())


def _sort_dynamic_location_snapshots(snapshots, product_id, destination_strategy):
    strategy = _normalize_destination_strategy(destination_strategy)

    def location_sort(snapshot):
        product_ids = snapshot["product_ids"]
        has_same_product = product_id in product_ids
        is_empty = len(product_ids) == 0

        if strategy == "TOP_UP_FIRST":
            bucket = 0 if has_same_product else 1 if is_empty else 2
        elif strategy == "EMPTY_FIRST":
            bucket = 0 if is_empty else 1 if has_same_product else 2
        else:
            bucket = 0

        return (
            bucket,
            snapshot["sort_sequence"] is None,
            snapshot["sort_sequence"] if snapshot["sort_sequence"] is not None else 0,
            snapshot["location_id"],
        )

    return sorted(snapshots, key=location_sort)


def _choose_dynamic_destination(
    product_id, owner_id, area_id, max_skus_per_location, destination_strategy, exclude_location_ids=(),
):
    max_skus = max(int(max_skus_per_location or 1), 1)
    snapshots = _sort_dynamic_location_snapshots(
        _get_dynamic_location_snapshots(product_id, owner_id=owner_id, area_id=area_id),
        product_id,
        destination_strategy,
    )
    excluded = set(exclude_location_ids or ())

    for snapshot in snapshots:
        if snapshot["location_id"] in excluded:
            continue
        product_ids = snapshot["product_ids"]
        sku_count = len(product_ids)
        if sku_count > max_skus:
            continue
        if product_id in product_ids or sku_count < max_skus:
            _lock_dynamic_destination_scope(snapshot["location_id"])
            # The candidate list predates the lock. Another generator may have
            # filled its last SKU slot while this transaction waited.
            refreshed = _get_dynamic_location_snapshots(
                product_id, owner_id=owner_id, area_id=area_id, location_id=snapshot["location_id"],
            )
            if not refreshed:
                continue
            product_ids = refreshed[0]["product_ids"]
            if len(product_ids) <= max_skus and (product_id in product_ids or len(product_ids) < max_skus):
                return snapshot["location_id"]

    return None


def _iter_dynamic_demand_rows(query, page_size):
    """Read successive pages without retaining a cursor across task commits."""
    last_key = None
    while True:
        page = query
        if last_key is not None:
            product_id, owner_id = last_key
            page = page.filter(or_(
                Orderlines.product_id > product_id,
                and_(Orderlines.product_id == product_id, Orderlines.owner_id > owner_id),
            ))
        rows = page.limit(page_size).all()
        if not rows:
            return
        for row in rows:
            yield row
        last_key = (rows[-1].product_id, rows[-1].owner_id)
        if len(rows) < page_size:
            return


def generate_dynamic_replenishments(
    *,
    order_statuses_to_consider="",
    only_consider_orders_in_waves=True,
    wave_statuses_to_consider="",
    area_id=None,
    max_skus_per_location=1,
    destination_strategy="TOP_UP_FIRST",
    task_header_status=DEFAULT_REPLENISHMENT_TASK_HEADER_STATUS,
    task_detail_status=DEFAULT_REPLENISHMENT_TASK_DETAIL_STATUS,
    allocation_template_id=None,
    batch_size=500,
    max_units_per_location=0,
):
    """
    Generate demand-led replenishment tasks into eligible dynamic pickable locations.

    batch_size limits demand groups that create work. Covered or blocked groups
    are scanned past so they cannot indefinitely hide later demand.

    max_units_per_location caps the product's units (stock plus open
    replenishment) sent to one destination; demand beyond it spills into the
    next eligible location. 0 means no cap: all demand goes to one location.
    """
    unit_cap = max(int(max_units_per_location or 0), 0)
    task_header_status = _normalize_task_header_status(task_header_status)
    task_detail_status = _normalize_task_detail_status(task_detail_status)
    allocation_template_id = _normalize_allocation_template_id(allocation_template_id)
    destination_strategy = _normalize_destination_strategy(destination_strategy)
    report = {"processed": 0, "tasks_created": 0, "errors": 0, "skipped": 0, "results": [], "messages": []}

    try:
        batch_limit = max(int(batch_size or 500), 1)
        created_groups = 0
        demand_query = _build_dynamic_demand_query(
            order_statuses_to_consider=order_statuses_to_consider,
            only_consider_orders_in_waves=only_consider_orders_in_waves,
            wave_statuses_to_consider=wave_statuses_to_consider,
        )

        for demand in _iter_dynamic_demand_rows(demand_query, batch_limit):
            report["processed"] += 1
            product_id = demand.product_id
            owner_id = demand.owner_id
            tried_location_ids = set()
            group_results = []
            while True:
                # Serialize arithmetic as well as task creation. Open work at any
                # destination must be reread after another run for this demand
                # commits, and after each destination this run tasks.
                _lock_replenishment_scope("DYNAMIC_DEMAND", product_id, owner_id)
                refreshed_demand = demand_query.filter(
                    Orderlines.product_id == product_id, Orderlines.owner_id == owner_id,
                ).first()
                requested_order_quantity = int(refreshed_demand.remaining_quantity or 0) if refreshed_demand else 0
                current_dynamic_quantity = int(_sum_dynamic_current_quantity(product_id, owner_id, area_id=area_id) or 0)
                open_dynamic_quantity = int(_sum_dynamic_open_replenishment_quantity(product_id, owner_id, area_id=area_id) or 0)
                replenishment_quantity = requested_order_quantity - current_dynamic_quantity - open_dynamic_quantity

                if replenishment_quantity <= 0:
                    if not group_results:
                        group_results.append(_result(
                            "skipped",
                            "Dynamic demand already covered by dynamic stock or open replenishments.",
                            product_id=product_id,
                            owner_id=owner_id,
                            requested_order_quantity=requested_order_quantity,
                            current_dynamic_quantity=current_dynamic_quantity,
                            open_dynamic_quantity=open_dynamic_quantity,
                        ))
                    break

                to_location_id = _choose_dynamic_destination(
                    product_id,
                    owner_id,
                    area_id,
                    max_skus_per_location,
                    destination_strategy,
                    exclude_location_ids=tried_location_ids,
                )
                if not to_location_id:
                    if not any(item.get("status") == "created" for item in group_results):
                        group_results.append(_result(
                            "skipped",
                            "No eligible dynamic replenishment destination location found."
                            if not tried_location_ids else
                            "Eligible dynamic destinations are full for this product.",
                            product_id=product_id,
                            owner_id=owner_id,
                            requested_quantity=int(replenishment_quantity),
                        ))
                    break
                tried_location_ids.add(to_location_id)

                task_quantity = int(replenishment_quantity)
                if unit_cap:
                    held_at_destination = int(_sum_current_quantity(to_location_id, product_id, owner_id) or 0) + int(
                        _sum_incomplete_replenishment_quantity(to_location_id, product_id, owner_id) or 0
                    )
                    task_quantity = min(task_quantity, unit_cap - held_at_destination)
                    if task_quantity <= 0:
                        continue

                created = create_replenishment_task(
                    ReplenishmentRequest(
                        product_id=product_id,
                        owner_id=owner_id,
                        to_location_id=to_location_id,
                        requested_quantity=task_quantity,
                        task_subtype=DYNAMIC_REPLENISHMENT_TASK_SUBTYPE,
                        reference=f"REPLEN_DYNAMIC_{product_id}_{to_location_id}",
                    ),
                    task_header_status=task_header_status,
                    task_detail_status=task_detail_status,
                    allocation_template_id=allocation_template_id,
                    allow_additional_work=True,
                )
                group_results.append(created)
                # Without a cap the whole shortfall went to one destination; a
                # failure or shortfall in reserve also stops the spill.
                if not unit_cap or created.get("status") != "created" or int(created.get("remaining_quantity") or 0) > 0:
                    break

            created_results = [item for item in group_results if item.get("status") == "created"]
            if created_results:
                result = dict(created_results[-1])
                result["task_header_count"] = sum(int(item.get("task_header_count", 1)) for item in created_results)
                result["task_header_ids"] = [
                    header_id for item in created_results for header_id in item.get("task_header_ids") or []
                ]
                result["to_location_ids"] = [item.get("location_id") for item in created_results]
                if len(created_results) > 1:
                    result["message"] = " ".join(item.get("message", "") for item in created_results)
            else:
                result = group_results[-1]

            # Also release demand/destination locks when a group was skipped.
            db.session.commit()
            logging.debug(result)
            report["results"].append(result)
            report["messages"].append(result.get("message", ""))

            status = result.get("status")
            if status == "created":
                report["tasks_created"] += int(result.get("task_header_count", 1))
                created_groups += 1
            elif status == "error":
                report["errors"] += 1
            elif status == "skipped":
                report["skipped"] += 1

            if created_groups >= batch_limit:
                break

    except SQLAlchemyError as e:
        db.session.rollback()
        error_msg = f"An error occurred during dynamic replenishment generation: {str(e)}"
        logging.error(error_msg, exc_info=True)
        report["messages"].append(error_msg)
        report["results"].append(_result("error", error_msg, error_type="database"))
        report["errors"] += 1

    summary = f"Dynamic replenishment generation complete. Processed: {report['processed']}, Tasks Created: {report['tasks_created']}, Skipped: {report['skipped']}, Errors: {report['errors']}."
    logging.info(summary)
    report["summary"] = summary
    report["destination_strategy"] = destination_strategy
    return report


def generate_min_max_replenishments(
    task_header_status=DEFAULT_REPLENISHMENT_TASK_HEADER_STATUS,
    task_detail_status=DEFAULT_REPLENISHMENT_TASK_DETAIL_STATUS,
    allocation_template_id=None,
):
    """
    Identify all locations where the inventory is below the minimum level
    and generate replenishment tasks for those locations and products.
    """
    session = db.session
    task_header_status = _normalize_task_header_status(task_header_status)
    task_detail_status = _normalize_task_detail_status(task_detail_status)
    allocation_template_id = _normalize_allocation_template_id(allocation_template_id)
    report = {"processed": 0, "tasks_created": 0, "errors": 0, "skipped": 0, "results": [], "messages": []}
    try:
        # Get all replenishment trigger levels
        trigger_levels = db.session.query(
                ReplenishmentTriggerLevels.location_id,
                ReplenishmentTriggerLevels.item_id,
                ReplenishmentTriggerLevels.owner_id,
            ).all()

        for trigger in trigger_levels:
            report["processed"] += 1
            location_id = trigger.location_id
            product_id = trigger.item_id
            owner_id = trigger.owner_id

            result = calculate_replenishments_by_product_and_location(
                location_id,
                product_id,
                owner_id=owner_id,
                task_header_status=task_header_status,
                task_detail_status=task_detail_status,
                allocation_template_id=allocation_template_id,
            )
            logging.debug(result)
            report["results"].append(result)
            report["messages"].append(result.get("message", ""))

            status = result.get("status")
            if status == "created":
                report["tasks_created"] += int(result.get("task_header_count", 1))
            elif status == "error":
                report["errors"] += 1
            elif status == "skipped":
                report["skipped"] += 1

    except SQLAlchemyError as e:
        # session.rollback() # Rollback handled in calculate_replenishments_by_product_and_location
        error_msg = f"An error occurred during replenishment generation: {str(e)}"
        logging.error(error_msg, exc_info=True)
        report["messages"].append(error_msg)
        report["results"].append(_result("error", error_msg, error_type="database"))
        report["errors"] += 1
    # finally:
        # session.close() # Caller should manage session
    
    summary = f"Min/max replenishment generation complete. Processed: {report['processed']}, Tasks Created: {report['tasks_created']}, Skipped: {report['skipped']}, Errors: {report['errors']}."
    logging.info(summary)
    report["summary"] = summary
    return report


generate_replenishments = generate_min_max_replenishments


def process_replenishment_queue_rows(queue_ids):
    """Allocate reopened replenishment requests now, against current demand.

    Called when a stock change reopens FAILED replenishment rows. A min/max
    pick face is re-evaluated (stock, open work, trigger levels) and tasked
    through the normal path; a request no longer needed is closed. Dynamic
    replenishment rows stay UNPROCESSED for the next dynamic generation run,
    which recalculates their order demand.
    """
    from Web.engine.allocation.allocate_orders import _append_log

    results = []
    for queue_id in queue_ids or []:
        row = db.session.get(AllocationQueue, int(queue_id))
        if row is None or row.orderline_id is not None or row.status != QueueStatus.UNPROCESSED:
            continue
        trigger = (
            db.session.query(ReplenishmentTriggerLevels.owner_id)
            .filter(
                ReplenishmentTriggerLevels.location_id == row.to_location_id,
                ReplenishmentTriggerLevels.item_id == row.product_id,
                or_(ReplenishmentTriggerLevels.owner_id == row.owner_id, ReplenishmentTriggerLevels.owner_id.is_(None)),
            )
            .order_by(ReplenishmentTriggerLevels.owner_id.is_(None))
            .first()
        )
        if trigger is None:
            results.append({"queue_id": int(queue_id), "status": "waiting_for_dynamic_run"})
            continue
        template_id = row.allocation_template_id
        db.session.commit()
        result = calculate_replenishments_by_product_and_location(
            row.to_location_id, row.product_id, trigger.owner_id, allocation_template_id=template_id,
        )
        row = db.session.get(AllocationQueue, int(queue_id))
        if row is not None and row.status == QueueStatus.UNPROCESSED and result.get("status") == "skipped":
            row.status = QueueStatus.COMPLETED
            _append_log(row, f"Closed: {result.get('message') or 'replenishment no longer needed'}")
            db.session.commit()
        results.append({"queue_id": int(queue_id), "status": result.get("status"), "message": result.get("message")})
    return results
