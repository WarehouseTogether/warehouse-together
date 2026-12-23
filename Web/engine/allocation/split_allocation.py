"""
Allocation splitting utilities for warehouse operations.

Provides functions to split allocations into smaller quantities,
commonly needed for containerization, partial picks, and clustering.
"""
from typing import Optional, Tuple

from Web.database import db
from Web.models import Allocations, utc_now
from Web.engine.quantities import whole_quantity
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES


def copy_allocation(
    allocation: Allocations,
    *,
    quantity: int,
    inventory_id: Optional[int] = None,
    last_updated=None,
) -> Allocations:
    """A new (unsaved) allocation for the same reservation as ``allocation``.

    It keeps the order line, queue, wave, status and dates; ``inventory_id``
    defaults to the same stock line.
    """
    return Allocations(
        allocation_type=allocation.allocation_type,
        inventory_id=allocation.inventory_id if inventory_id is None else inventory_id,
        quantity=quantity,
        allocation_date=allocation.allocation_date,
        status=allocation.status,
        created_by=allocation.created_by,
        last_updated=last_updated or utc_now(),
        move_type=allocation.move_type,
        allocation_queue_id=allocation.allocation_queue_id,
        orderline_id=allocation.orderline_id,
        wave_assignment_id=allocation.wave_assignment_id,
    )


def split_allocation(
    allocation_id: int, first_quantity: int, *, locked: Optional[Allocations] = None,
) -> Tuple[Allocations, Allocations]:
    """
    Split an allocation into two allocations.
    
    Args:
        allocation_id: ID of the allocation to split
        first_quantity: Quantity for the first allocation (remainder goes to second)
        locked: The allocation row when the caller already locked and refreshed it
    
    Returns:
        Tuple of (first_allocation, second_allocation)
        
    Raises:
        ValueError: If allocation not found, quantity invalid, or split would create invalid allocations
    """
    first_quantity = whole_quantity(first_quantity, "first_quantity")
    if locked is not None and locked.id == allocation_id:
        # The caller already holds this row's lock and refreshed it.
        allocation = locked
    else:
        # Refresh a row that the API may have read before this lock was acquired.
        allocation = db.session.query(Allocations).with_for_update().filter(
            Allocations.id == allocation_id
        ).populate_existing().first()
    
    if not allocation:
        raise ValueError(f"Allocation {allocation_id} not found")

    if allocation.status not in ACTIVE_ALLOCATION_STATUSES:
        raise ValueError(f"Allocation {allocation_id} is not active (status={allocation.status})")
    
    if first_quantity <= 0:
        raise ValueError("first_quantity must be greater than 0")
    
    if first_quantity >= allocation.quantity:
        raise ValueError(f"first_quantity ({first_quantity}) must be less than total allocation quantity ({allocation.quantity})")
    
    second_quantity = allocation.quantity - first_quantity
    
    # Update the original allocation to the first quantity
    allocation.quantity = first_quantity
    updated_at = utc_now()
    allocation.last_updated = updated_at
    
    # Create a new allocation for the remainder
    new_allocation = copy_allocation(allocation, quantity=second_quantity, last_updated=updated_at)
    
    db.session.add(new_allocation)
    db.session.flush()  # Get the new allocation ID
    
    return allocation, new_allocation


def calculate_allocation_volume(allocation: Allocations) -> int:
    """
    Calculate the total cubic volume for an allocation.
    
    Args:
        allocation: The allocation to calculate volume for
        
    Returns:
        Total cubic volume (product.cube * quantity)
        Returns 0 if product cube is not set
    """
    if not allocation.inventory or not allocation.inventory.product:
        return 0
    
    product_cube = allocation.inventory.product.cube or 0
    return product_cube * allocation.quantity
