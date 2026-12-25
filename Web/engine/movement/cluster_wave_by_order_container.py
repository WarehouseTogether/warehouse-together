"""
Wave clustering by order and container volume.

Groups allocated inventory from wave orders into containers based on:
- Order (one or more containers per order)
- Walk sequence within the order (location sort order)
- Container volume capacity
- Product cubic dimensions

Optionally, a whole pallet becomes its own task, picked without repacking it.
"""
import logging
from typing import List, Dict, Optional

from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError

from Web.database import db
from Web.models import (
    Waves,
    WaveOrderlines,
    Orderlines,
    Allocations,
    TaskHeader,
    TaskDetail,
    Inventory,
    Locations,
    Containers,
    ContainerTypes,
    utc_now,
)
from Web.engine.allocation.split_allocation import split_allocation, calculate_allocation_volume

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def parse_container_types(container_list_str: str) -> List[ContainerTypes]:
    """
    Parse comma-separated container type IDs and return sorted by capacity (smallest first).
    
    Args:
        container_list_str: Comma-separated container type IDs (e.g., "TOTE_60L,BOX_120L")
        
    Returns:
        List of ContainerTypes sorted by cube (smallest to largest)
        
    Raises:
        ValueError: If any container type not found or has no cube value
    """
    if not container_list_str or not container_list_str.strip():
        raise ValueError("Container list cannot be empty")
    
    container_ids = [c.strip() for c in container_list_str.split(',') if c.strip()]
    
    if not container_ids:
        raise ValueError("No valid container IDs found in list")
    
    containers = []
    for container_id in container_ids:
        container_type = db.session.query(ContainerTypes).filter(
            ContainerTypes.id == container_id
        ).first()
        
        if not container_type:
            raise ValueError(f"Container type '{container_id}' not found")
        
        # Use calculated_cube property which handles both explicit and calculated cube
        if container_type.calculated_cube is None or container_type.calculated_cube <= 0:
            raise ValueError(f"Container type '{container_id}' has no valid cube dimension")
        
        containers.append(container_type)
    
    # Sort by cube capacity (smallest first for efficient packing)
    containers.sort(key=lambda c: c.calculated_cube)
    
    return containers


def get_wave_allocations_by_order_and_walk_sequence(wave_id: int) -> List[Allocations]:
    """
    Get all allocations for orders in a wave, ordered by order ID then walk sequence.
    
    Args:
        wave_id: Wave ID to fetch allocations for
        
    Returns:
        List of allocations ordered by order_id, location sort sequence, then allocation.id
        
    Note:
        Only returns allocations with status='ALLOCATED' (not yet picked or packed)
    """
    # Fetch allocations with their inventory locations, ordered by order then walk sequence
    allocations = (
        db.session.query(Allocations)
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .join(Locations, Inventory.location_id == Locations.id)
        .join(Orderlines, Allocations.orderline_id == Orderlines.id)
        .join(WaveOrderlines, WaveOrderlines.id == Allocations.wave_assignment_id)
        .filter(
            WaveOrderlines.wave_id == wave_id,
            Allocations.status == 'ALLOCATED',
            ~db.session.query(TaskDetail.id).join(TaskHeader).filter(
                TaskDetail.allocation_id == Allocations.id,
                func.upper(TaskHeader.task_type) == "PICK",
                func.upper(TaskHeader.status) != "CANCELLED",
                func.upper(TaskDetail.status) != "CANCELLED",
            ).correlate(Allocations).exists(),
        )
        .order_by(
            Orderlines.order_id.asc(),
            Locations.sort_sequence.asc(),
            Allocations.id.asc()
        )
        .with_for_update(of=Allocations)
        .all()
    )
    
    return allocations


def normalize_task_type(task_type: Optional[str], default: str = "PICK") -> str:
    normalized = str(task_type or default).strip().upper()
    return normalized or default


def cluster_wave_by_order_container(
    wave_id: int,
    allowed_containers: str,
    created_task_type: str = "PICK",
    task_header_status: str = "PLANNED",
    task_detail_status: str = "PLANNED",
    created_task_subtype: Optional[str] = None,
    full_pallet_subtype: Optional[str] = None,
) -> Dict[str, any]:
    """
    Cluster allocations in a wave into containers ensuring each order has its own container(s).
    
    This function:
    1. Validates clustering has been requested for the wave
    2. Fetches allocations ordered by order_id then walk sequence
    3. Groups allocations into containers, ensuring a new container starts for each new order
    4. Splits allocations when necessary to fit container capacity
    5. Creates TaskHeader and TaskDetail records for each container
    6. Clears the clustering request and recomputes lifecycle status
    
    Args:
        wave_id: ID of the wave to cluster
        allowed_containers: Comma-separated list of container type IDs
        created_task_type: Task type for created clustered container tasks (default: "PICK")
        task_header_status: Status to set for created task headers (default: "PLANNED")
        task_detail_status: Status to set for created task details (default: "PLANNED")
        created_task_subtype: Optional subtype for the container tasks, so one handset process can claim them
        full_pallet_subtype: When set, an allocation that takes everything in its source container
            gets its own task with this subtype, and the container moves as it is
        
    Returns:
        Dict with statistics:
        {
            "success": bool,
            "wave_id": int,
            "containers_created": int,
            "task_headers_created": int,
            "task_details_created": int,
            "allocations_split": int,
            "total_volume_packed": int,
            "errors": List[str]
        }
        
    Raises:
        ValueError: If wave not found, wrong status, or invalid parameters
    """
    report = {
        "success": False,
        "wave_id": wave_id,
        "containers_created": 0,
        "task_headers_created": 0,
        "task_details_created": 0,
        "allocations_split": 0,
        "total_volume_packed": 0,
        "errors": []
    }
    
    try:
        # 1. Validate wave exists and has correct status
        from Web.engine.waves.demand import lock_line_commitments

        def _validate(wave):
            if not wave:
                raise ValueError(f"Wave {wave_id} not found")
            if wave.cancelled_at is not None or wave.closed_at is not None:
                raise ValueError(f"Wave {wave_id} is finished or cancelled")
            if wave.clustering_requested_at is None:
                raise ValueError(f"Wave {wave_id} has no clustering request")

        def _wave_line_ids():
            return {
                line_id for (line_id,) in
                db.session.query(WaveOrderlines.orderline_id).filter(WaveOrderlines.wave_id == wave_id).all()
            }

        # Lock order: orders, then order lines, then the wave (see
        # Web.engine.inventory.locking). Check the wave unlocked first so an
        # unclusterable wave fails without taking any locks.
        _validate(db.session.query(Waves).filter(Waves.id == wave_id).first())
        locked_line_ids = _wave_line_ids()
        lock_line_commitments(db.session, locked_line_ids)
        wave = db.session.query(Waves).filter(Waves.id == wave_id).with_for_update().populate_existing().first()
        _validate(wave)
        # Lines added between the read and the wave lock are rare; lock them too.
        added_line_ids = _wave_line_ids() - locked_line_ids
        if added_line_ids:
            lock_line_commitments(db.session, added_line_ids)

        after_status = "READY"
        if wave.released_at is not None:
            task_header_status = task_detail_status = "RELEASED"

        # Before release a wave clusters only once it is fully allocated. A
        # released wave clusters whatever is allocated and uncovered, so a
        # reallocated line gets its pick task while another line is short.
        if wave.clustering_requested_at is not None and wave.released_at is None:
            from Web.engine.lifecycle.signals import compute_wave_readiness

            signals = compute_wave_readiness(wave)
            if not signals.get("all_orderlines_allocated"):
                logger.info(
                    f"Wave {wave_id} has a clustering request but is not fully allocated yet"
                )
                report["success"] = True
                return report
        
        # 2. Parse and validate container types
        container_types = parse_container_types(allowed_containers)
        logger.info(f"Wave {wave_id}: Using {len(container_types)} container types: {[c.id for c in container_types]}")
        
        # 3. Get allocations by order and walk sequence
        allocations = get_wave_allocations_by_order_and_walk_sequence(wave_id)
        if not allocations:
            logger.warning(f"Wave {wave_id} has no allocations to cluster")
            try:
                from Web.engine.lifecycle import update_wave_header

                update_wave_header(
                    wave_id,
                    {"clustering_requested_at": None, "status": after_status},
                    lock=False,
                )
                db.session.commit()
            except Exception:
                db.session.rollback()
                raise
            report["success"] = True
            return report
        
        logger.info(f"Wave {wave_id}: Clustering {len(allocations)} allocations by order")
        
        # Fill containers in walk order, splitting before adding any quantity
        # that exceeds capacity (including the very first allocation).
        container_sequence = 0
        allocation_batch_id = allocations[0].id
        current_container_volume = 0
        current_task_header = None
        current_order_id = None
        container_capacity = 0

        for allocation in allocations:
            order_id = allocation.orderline.order_id
            if order_id != current_order_id:
                current_task_header = None
            current_order_id = order_id
            # Picking for an order on hold waits until the hold is lifted.
            on_hold = allocation.orderline.order.held_at is not None
            if full_pallet_subtype and _takes_whole_container(allocation):
                pallet_header = _create_task_header_for_container(
                    wave_id, allocation.inventory.container_id, None, wave.priority, created_task_type,
                    "PLANNED" if on_hold else task_header_status,
                    order=allocation.orderline.order,
                    task_subtype=full_pallet_subtype,
                )
                _add_allocation_to_task(pallet_header, allocation, wave.priority,
                                        "PLANNED" if on_hold else task_detail_status)
                report["task_headers_created"] += 1
                report["task_details_created"] += 1
                report["total_volume_packed"] += calculate_allocation_volume(allocation)
                continue
            product_cube = allocation.inventory.product.cube or 0
            if product_cube > container_types[-1].calculated_cube:
                raise ValueError(f"One unit of allocation {allocation.id} exceeds the largest container capacity")

            while True:
                allocation_volume = calculate_allocation_volume(allocation)
                if current_task_header is None:
                    container_type = next(
                        (kind for kind in container_types if kind.calculated_cube >= allocation_volume),
                        container_types[-1],
                    )
                    container_capacity = container_type.calculated_cube
                    container_sequence += 1
                    current_task_header = _create_task_header_for_container(
                        wave_id, f"W{wave_id}_A{allocation_batch_id}_C{container_sequence:03d}",
                        container_type.id, wave.priority, created_task_type,
                        "PLANNED" if on_hold else task_header_status,
                        order=allocation.orderline.order,
                        task_subtype=created_task_subtype,
                    )
                    current_container_volume = 0
                    report["task_headers_created"] += 1
                    report["containers_created"] += 1

                available = container_capacity - current_container_volume
                quantity_that_fits = int(available // product_cube) if product_cube > 0 else allocation.quantity
                if quantity_that_fits <= 0:
                    current_task_header = None
                    continue

                remainder = None
                if quantity_that_fits < allocation.quantity:
                    allocation, remainder = split_allocation(allocation.id, quantity_that_fits)
                    report["allocations_split"] += 1
                _add_allocation_to_task(current_task_header, allocation, wave.priority,
                                        "PLANNED" if on_hold else task_detail_status)
                packed_volume = calculate_allocation_volume(allocation)
                current_container_volume += packed_volume
                report["task_details_created"] += 1
                report["total_volume_packed"] += packed_volume
                if remainder is None:
                    break
                allocation = remainder
                current_task_header = None

        # 5. Clear the pending clustering request and let lifecycle derive the
        # canonical status. Imported lazily to avoid a hard module-import cycle.
        try:
            from Web.engine.lifecycle import update_wave_header

            with db.session.begin_nested():
                update_wave_header(
                    wave_id,
                    {"clustering_requested_at": None, "status": after_status},
                    lock=False,
                )
        except Exception as exc:
            logger.warning(
                f"Lifecycle recompute after clustering wave {wave_id} failed "
                f"(non-fatal): {exc}",
                exc_info=True,
            )
        db.session.commit()

        report["success"] = True
        logger.info(
            f"Wave {wave_id} clustered successfully: "
            f"{report['containers_created']} containers, "
            f"{report['task_details_created']} task details, "
            f"{report['allocations_split']} allocations split"
        )
        
    except SQLAlchemyError as e:
        db.session.rollback()
        error_msg = f"Database error clustering wave {wave_id}: {str(e)}"
        logger.error(error_msg, exc_info=True)
        report["errors"].append(error_msg)
    except Exception as e:
        db.session.rollback()
        error_msg = f"Error clustering wave {wave_id}: {str(e)}"
        logger.error(error_msg, exc_info=True)
        report["errors"].append(error_msg)
    
    return report


def _takes_whole_container(allocation: Allocations) -> bool:
    """True when the allocation is everything in its source container, so it can move as it is."""
    inventory = allocation.inventory
    if not inventory.container_id or allocation.quantity != inventory.quantity:
        return False
    other_stock = db.session.query(Inventory.id).filter(
        Inventory.container_id == inventory.container_id, Inventory.id != inventory.id, Inventory.quantity != 0,
    )
    nested = db.session.query(Containers.id).filter(Containers.parent_container_id == inventory.container_id)
    return other_stock.first() is None and nested.first() is None


def _create_task_header_for_container(
    wave_id: int,
    container_lpn: str,
    container_type_id: Optional[str],
    priority: int = 50,
    task_type: str = "PICK",
    status: str = "PLANNED",
    order=None,
    task_subtype: Optional[str] = None,
) -> TaskHeader:
    """
    Create a TaskHeader for a container in a wave.

    Args:
        wave_id: Wave ID
        container_lpn: Container LPN
        container_type_id: Container type ID
        priority: Task priority
        task_type: Task type for the created header
        status: Task header status (default: "PLANNED")
        task_subtype: Optional task subtype

    Returns:
        Created TaskHeader
    """
    reference = f"WAVE_{wave_id}_{container_lpn}"

    # Ensure the container exists in the containers registry
    existing_container = db.session.get(Containers, container_lpn)
    if not existing_container:
        new_container = Containers(
            id=container_lpn,
            type_id=container_type_id,
            planned_outbound_shipment_id=getattr(order, "planned_outbound_shipment_id", None),
            # Location is derived from inventory; no direct assignment here.
            created_at=utc_now()
        )
        db.session.add(new_container)
        db.session.flush()
    elif getattr(order, "planned_outbound_shipment_id", None) and not existing_container.planned_outbound_shipment_id:
        existing_container.planned_outbound_shipment_id = order.planned_outbound_shipment_id

    header = TaskHeader(
        task_type=normalize_task_type(task_type),
        task_subtype=str(task_subtype or "").strip().upper() or None,
        status=status,
        priority=priority,
        reference=reference,
        wave_id=wave_id,
        container_id=container_lpn,
        notes=(
            f"Clustered order container for wave {wave_id}, "
            f"order: {getattr(order, 'id', None)}, type: {container_type_id}"
        ),
    )

    db.session.add(header)
    db.session.flush()  # Get ID

    return header


def _add_allocation_to_task(
    task_header: TaskHeader,
    allocation: Allocations,
    priority: int,
    status: str = "PLANNED"
) -> TaskDetail:
    """
    Add an allocation as a TaskDetail to a TaskHeader.

    Args:
        task_header: TaskHeader to add to
        allocation: Allocation to add
        priority: Task priority
        status: Task detail status (default: "PLANNED")

    Returns:
        Created TaskDetail
    """
    inventory = allocation.inventory
    if not inventory:
        raise ValueError(f"Allocation {allocation.id} has no linked inventory")

    sequence_no = len(task_header.details) + 1

    detail = TaskDetail(
        sequence=sequence_no,
        status=status,
        product_id=inventory.product_id,
        planned_quantity=allocation.quantity,
        from_location_id=inventory.location_id,
        to_location_id=None,  # Set by user/system during packing
        from_container_id=inventory.container_id,
        to_container_id=task_header.container_id,  # Target container for this pick
        allocation_id=allocation.id,
        orderline_id=allocation.orderline_id,
        wave_assignment_id=allocation.wave_assignment_id,
    )

    task_header.details.append(detail)
    db.session.flush()

    return detail
