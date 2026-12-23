"""Serial picking for FULL serial-tracked products.

The picker scans one serial per unit picked (``picked_serial`` or
``picked_serials``). Each scanned unit is given its own quantity-1 allocation
on the line that holds it, then moved:

- **confirm**: the allocated line has that serial;
- **swap**: another equivalent serial line in the same location holds it. The
  unit's allocation moves onto that line through the pick inventory swap
  (``Web.engine.tasks.swap``). Swapping onto unallocated stock needs no
  setting for FULL products; exchanging with another order's serial needs
  ``allow_inventory_swap``. Packed or shipment stock is never a target;
- **stamp**: the allocated line has no serial (stock from before the switch to
  FULL) and the serial is not on hand. One unit moves onto a new line carrying
  the serial, so the audit log records it arriving with its serial.

Anything else is rejected. The line decides: serial lines are identified by
their own serial in every mode, and only FULL products swap or stamp.

Lock order: :func:`lock_pick_serials` takes the serial bucket locks before
the pick takes any commitment, allocation, stock or location lock. Planning
flushes but never commits; the caller completes the pick in one transaction.
"""

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from Web.engine.inventory import serials as serial_rules
from Web.engine.tasks.swap import InventorySwapError, SwapTarget, swap_allocation_source
from Web.models import Allocations, Inventory, TaskDetail
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES


class SerialPickError(InventorySwapError):
    """The scanned serials cannot be picked against this step.

    ``serial_errors`` lists the serials concerned, as for
    ``serials.SerialValidationError``.
    """

    def __init__(self, message: str, serial_errors=None):
        super().__init__(message)
        self.serial_errors = list(serial_errors or [])


def picked_serial_list(picked_serial: Any = None, picked_serials: Any = None) -> Optional[List[Any]]:
    """The scanned serials, or ``None`` when the picker named none."""
    if picked_serials is not None:
        if picked_serial is not None:
            raise SerialPickError("Name the scanned serials once: picked_serial or picked_serials")
        if isinstance(picked_serials, (str, bytes)) or not isinstance(picked_serials, (list, tuple)):
            raise SerialPickError("picked_serials must be a list with one serial per unit")
        return list(picked_serials)
    if picked_serial is None or (isinstance(picked_serial, str) and not picked_serial.strip()):
        return None
    return [picked_serial]


def lock_pick_serials(session: Session, detail_ids: Iterable[int], scans: Sequence[Any]) -> Tuple[str, List[str]]:
    """Normalise the scans and take their serial locks, before any other pick lock."""
    ids = [int(value) for value in detail_ids]
    products = sorted({
        product_id
        for (product_id,) in session.query(TaskDetail.product_id).filter(TaskDetail.id.in_(ids)).all()
        if product_id is not None
    })
    if len(products) != 1:
        raise SerialPickError("Scanned serials must all be for one product")
    try:
        serials = serial_rules.normalise_serials(list(scans), product_id=products[0], session=session)
    except serial_rules.SerialError as error:
        raise SerialPickError(str(error)) from error
    serial_rules.lock_serials(session, products[0], serials)
    # Whether units are stamped or swapped depends on the product being FULL:
    # hold its mode until commit, before any stock lock.
    serial_rules.lock_product_serial_mode(session, products[0])
    return products[0], serials


def _source(session: Session, allocation_id: int) -> Tuple[Allocations, Inventory]:
    allocation = session.get(Allocations, int(allocation_id))
    if allocation is None or getattr(allocation, "status", "ALLOCATED") not in ACTIVE_ALLOCATION_STATUSES:
        raise SerialPickError("The pick allocation changed; refresh the task and try again")
    row = session.get(Inventory, int(allocation.inventory_id))
    if row is None:
        raise SerialPickError("Allocated inventory row not found for this task detail")
    return allocation, row


def _is_full(session: Session, product_id: str) -> bool:
    return serial_rules.product_capture_mode(product_id, session) == serial_rules.SERIAL_CAPTURE_FULL


def assert_unit_identified(session: Session, detail: TaskDetail, quantity: int, *, task_type: str) -> None:
    """A FULL pick of a serial line must scan its serial (``picked_serial`` or ``picked_serials``).

    Naming the line (``picked_inventory_id``) doesn't identify the unit: the
    serial is what the picker has in hand. Picks of FULL stock without a
    serial (from before the switch) may still be confirmed by quantity; the
    unit gets its serial at carton close or count.
    """
    if int(quantity or 0) <= 0 or not detail.allocation_id or str(task_type or "").upper() != "PICK":
        return
    from Web.engine.tasks import service as task_service

    _, source = task_service._get_allocation_source(session, detail)
    if getattr(source, "serial_number", None) is None:
        return
    if not _is_full(session, source.product_id):
        return
    raise SerialPickError(
        f"Product {source.product_id} tracks every unit by serial; scan the serial of each unit picked "
        "(picked_serial or picked_serials)"
    )


def _take_one_unit(session: Session, allocation: Allocations) -> Tuple[int, Optional[int]]:
    """Split one unit off ``allocation``; returns (unit allocation id, remainder id or None)."""
    if int(allocation.quantity or 0) <= 1:
        return int(allocation.id), None
    from Web.engine.allocation.split_allocation import split_allocation

    unit, rest = split_allocation(allocation_id=int(allocation.id), first_quantity=1)
    return int(unit.id), int(rest.id)


def plan_detail_units(
    session: Session,
    detail: TaskDetail,
    serials: Sequence[str],
    *,
    user_id: Optional[int],
    allow_inventory_swap: bool = False,
    allow_swaps: bool = True,
    excluded_partner_ids: Iterable[int] = (),
) -> Dict[str, Any]:
    """Give each scanned unit its own allocation on the line holding it.

    ``serials`` are normalised and already locked. Returns the units in scan
    order, the allocation left for the rest of the step (``None`` when every
    unit was scanned) and the swap moves made. The detail keeps pointing at its
    original allocation, which becomes the first unit.
    """
    if not detail.allocation_id:
        raise SerialPickError("Serial picking needs an allocation-backed pick")
    original_allocation_id = int(detail.allocation_id)
    current: Optional[int] = original_allocation_id
    units: List[Dict[str, Any]] = []
    swap_moves: List[Dict[str, Any]] = []
    try:
        for serial in serials:
            try:
                current = _plan_unit(
                    session, detail, serial, current, units, swap_moves,
                    user_id=user_id, allow_inventory_swap=allow_inventory_swap, allow_swaps=allow_swaps,
                    excluded_partner_ids=excluded_partner_ids,
                )
            except InventorySwapError as error:
                serial_rules.attach_serial_error(error, serial=serial)
                raise
    finally:
        detail.allocation_id = original_allocation_id
    session.flush()
    return {"units": units, "remaining_allocation_id": current, "swap_moves": swap_moves}


def _plan_unit(
    session: Session,
    detail: TaskDetail,
    serial: str,
    current: Optional[int],
    units: List[Dict[str, Any]],
    swap_moves: List[Dict[str, Any]],
    *,
    user_id: Optional[int],
    allow_inventory_swap: bool,
    allow_swaps: bool,
    excluded_partner_ids: Iterable[int],
) -> Optional[int]:
    """Plan one scanned unit; returns the allocation left for the remaining units."""
    if current is None:
        raise SerialPickError("More serials were scanned than units remain on this pick")
    allocation, source = _source(session, current)
    product_id = detail.product_id or source.product_id
    if source.serial_number is not None and serial_rules.serial_key(source.serial_number) == serial_rules.serial_key(serial):
        unit_id, rest = _take_one_unit(session, allocation)
        units.append(dict(allocation_id=unit_id, serial_number=source.serial_number, action="confirm"))
        return rest
    if not _is_full(session, product_id):
        expected = f"; this pick is for serial {source.serial_number}" if source.serial_number else ""
        raise SerialPickError(f"Product {product_id} does not record serials at picking{expected}")
    line = serial_rules.find_serial_line(session, product_id, serial)
    if line is None:
        if source.serial_number is not None:
            raise SerialPickError(f"Serial {serial} is not on hand; this pick is for serial {source.serial_number}")
        # Stock from before the switch to FULL: the unit takes its serial now.
        unit_id, rest = _take_one_unit(session, allocation)
        units.append(dict(allocation_id=unit_id, serial_number=serial, action="stamp"))
        return rest
    if not allow_swaps:
        raise SerialPickError(
            f"Serial {line.serial_number} is not the allocated stock; a swap cannot be combined with a short pick"
        )
    unit_id, rest = _take_one_unit(session, allocation)
    detail.allocation_id = unit_id
    session.flush()
    result = swap_allocation_source(
        session,
        detail,
        user_id=user_id,
        allow_inventory_swap=allow_inventory_swap,
        target=SwapTarget(
            kind="inventory",
            inventory_id=int(line.id),
            named_by="picked_serial",
            serial=line.serial_number,
            # FULL: pickers take the unit at the front of the bin.
            setting_exempt_when_unallocated=True,
        ),
        excluded_partner_ids=excluded_partner_ids,
    )
    swap_moves.extend(result["moves"])
    units.append(dict(
        allocation_id=unit_id,
        serial_number=line.serial_number,
        action="exchange" if result.get("exchanged") else "swap",
    ))
    return rest


def move_detail_units(
    session: Session,
    plan: Dict[str, Any],
    *,
    to_location_id: str,
    to_container: Optional[str],
    change_source: str,
    reason_code: Optional[str] = None,
    commit: bool = False,
) -> Dict[str, Any]:
    """Move each planned unit; stamped units arrive on a new line with their serial.

    Units whose allocation reserves its whole line (a serial line: confirmed,
    swapped or exchanged) move in place together with one UPDATE. Stamped
    units, from stock that predates FULL, each split off a new line.
    """
    from Web.engine.inventory.service import (
        active_allocation_totals,
        commit_allocations,
        move_allocated,
        move_allocated_lines,
    )

    units = plan["units"]
    unit_ids = [int(unit["allocation_id"]) for unit in units]
    sizes = {
        int(allocation_id): (int(allocated), int(line_id), int(on_line or 0))
        for allocation_id, allocated, line_id, on_line in session.query(
            Allocations.id, Allocations.quantity, Inventory.id, Inventory.quantity,
        )
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(Allocations.id.in_(unit_ids))
    } if unit_ids else {}
    totals = active_allocation_totals(session, [line_id for _, line_id, _ in sizes.values()])

    def whole_line(index: int) -> bool:
        allocation_id = unit_ids[index]
        if units[index]["action"] == "stamp" or unit_ids.count(allocation_id) != 1 or allocation_id not in sizes:
            return False
        allocated, line_id, on_line = sizes[allocation_id]
        return allocated == 1 == on_line and totals.get(line_id) == 1

    results: List[Optional[Dict[str, Any]]] = [None] * len(units)
    in_place = [index for index in range(len(units)) if whole_line(index)]
    in_place_set = set(in_place)
    for index, unit in enumerate(units):
        if index in in_place_set:
            continue
        results[index] = move_allocated(
            unit["allocation_id"],
            1,
            to_location_id,
            to_container,
            change_source=change_source,
            reason_code=reason_code,
            auto_commit=False,
            serial_number=unit["serial_number"] if unit["action"] == "stamp" else None,
        )
    lines_moved = move_allocated_lines(
        [unit_ids[index] for index in in_place],
        to_location_id,
        to_container,
        change_source=change_source,
        reason_code=reason_code,
    )
    for index, result in zip(in_place, lines_moved):
        results[index] = result
    if commit:
        commit_allocations(session, [result["allocation_id"] for result in results])
    moved = [{**unit, "moved_inventory_id": result["moved_inventory_id"]} for unit, result in zip(units, results)]
    remaining_id = plan["remaining_allocation_id"]
    remaining = session.get(Allocations, remaining_id) if remaining_id is not None else None
    return {
        "moved_quantity": len(moved),
        "allocation_id": moved[0]["allocation_id"] if moved else None,
        "remaining_allocation_id": remaining_id,
        "remaining_allocation_qty": int(remaining.quantity) if remaining is not None else None,
        "serial_units": moved,
    }


def assign_batch_serials(
    session: Session,
    contexts: Sequence[Dict[str, Any]],
    serials: Sequence[str],
) -> Dict[int, List[str]]:
    """Share a batch's serials among its details, one per assigned unit.

    A serial that is a detail's own allocated line goes to that detail; the
    rest fill the remaining units in batch order.
    """
    capacity = {int(c["detail"].id): int(c["assigned"]) for c in contexts}
    own_serial: Dict[int, Optional[str]] = {}
    for context in contexts:
        _, source = _source(session, context["detail"].allocation_id)
        own_serial[int(context["detail"].id)] = (
            serial_rules.serial_key(source.serial_number) if source.serial_number is not None else None
        )
    assignment: Dict[int, List[str]] = defaultdict(list)
    left = []
    for serial in serials:
        owner = next(
            (detail_id for detail_id, key in own_serial.items()
             if key == serial_rules.serial_key(serial) and capacity[detail_id] > 0),
            None,
        )
        if owner is None:
            left.append(serial)
            continue
        assignment[owner].append(serial)
        capacity[owner] -= 1
    for serial in left:
        owner = next((int(c["detail"].id) for c in contexts if capacity[int(c["detail"].id)] > 0), None)
        if owner is None:
            raise SerialPickError("More serials were scanned than units are being picked")
        assignment[owner].append(serial)
        capacity[owner] -= 1
    return dict(assignment)
