"""Pick inventory swap.

Lets a picker take equivalent stock instead of the exact inventory line or
licence plate (LP) a pick allocation points at. The allocation is moved onto
the stock actually taken, in the same transaction as the pick, so a failed
pick leaves the original allocation untouched.

See ``docs/features/pick-inventory-swap.md``.

Entry points:

- :func:`resolve_swap_target` turns the picker's ``picked_*`` arguments into a
  :class:`SwapTarget` (or ``None`` when nothing was named).
- :func:`swap_allocation_source` moves the task detail's allocation (and, for
  a container pick or an exchange, the other allocations involved) onto the
  target. It flushes but never commits.
- :func:`assert_no_swap_for_short` rejects naming different stock on a short.

Serial picking (``Web.engine.tasks.serial_pick``) builds a
``SwapTarget(kind="inventory", named_by="picked_serial", ...)`` per scanned
unit, setting ``setting_exempt_when_unallocated`` for ``FULL`` products;
:func:`_resolve_serial_target` does the same for a direct ``picked_serial``.
Everything after target resolution (equivalence, locking, exchange, audit) is
shared.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import func
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from Web.models import Allocations, Containers, Inventory, OutboundShipmentLines, Products, TaskDetail
from Web.engine.location_lock import assert_location_allows_allocation
from Web.engine.waves.demand import lock_line_commitments
from Web.engine.tasks.service import (
    TERMINAL_TASK_DETAIL_STATUSES,
    _append_header_note,
    _get_allocation_source,
    _normalized_status,
    _source_attributes_key,
    _to_decimal,
    _utc_now,
)


from Web.engine.allocation_statuses import (  # noqa: E402
    ACTIVE_ALLOCATION_STATUSES,
    COMMITTED_STATUS as COMMITTED_ALLOCATION_STATUS,
)
# Allocation types that are not customer-order picks. Swaps never touch them.
NON_ORDER_ALLOCATION_TYPES = {
    "REPLENISHMENT", "REPLENISH", "REPLEN", "PRODUCTION", "WORK_ORDER", "KITTING",
}
# A task detail "has not started" while no stock was confirmed against it.
NOT_STARTED_DETAIL_STATUSES = {"", "PLANNED", "RELEASED", "ASSIGNED"}
REFRESH_MESSAGE = "Stock changed while swapping the pick source; refresh the task and try again"
SWAP_DISABLED_MESSAGE = (
    "Picked stock is not the allocated stock and inventory swaps are not enabled "
    "(allow_inventory_swap); pick the allocated stock or short pick"
)
EVENT_RESOURCE = "allocations"
EVENT_OPERATION = "source_swapped"


class InventorySwapError(ValueError):
    """The named stock cannot replace the allocated stock."""


class InventorySwapNotAllowed(InventorySwapError):
    """Inventory swaps are switched off for this pick."""


class InventorySwapConflict(InventorySwapError):
    """Stock or allocations changed between planning and locking."""


@dataclass(frozen=True)
class SwapTarget:
    """The stock the picker says they actually took."""

    kind: str  # "inventory" or "container"
    inventory_id: Optional[int] = None
    container_id: Optional[str] = None
    named_by: str = "picked_inventory_id"
    serial: Optional[str] = None
    # FULL serial products may swap onto unallocated stock with the setting
    # off (a later phase sets this when resolving a serial).
    setting_exempt_when_unallocated: bool = False


@dataclass(frozen=True)
class _Move:
    allocation_id: int
    from_inventory_id: int
    to_inventory_id: int
    kind: str  # "swap" or "exchange"
    exchanged_with_allocation_id: Optional[int] = None


@dataclass
class _Plan:
    mode: str  # "line" or "container"
    moves: List[_Move] = field(default_factory=list)

    @property
    def has_exchange(self) -> bool:
        return any(move.kind == "exchange" for move in self.moves)

    def signature(self) -> Tuple[Any, ...]:
        return (self.mode, tuple(sorted(
            (m.allocation_id, m.from_inventory_id, m.to_inventory_id, m.kind, m.exchanged_with_allocation_id)
            for m in self.moves
        )))

    def allocation_ids(self) -> List[int]:
        return sorted({move.allocation_id for move in self.moves})

    def inventory_ids(self) -> List[int]:
        ids = set()
        for move in self.moves:
            ids.add(move.from_inventory_id)
            ids.add(move.to_inventory_id)
        return sorted(ids)


# ---------------------------------------------------------------------------
# Target resolution
# ---------------------------------------------------------------------------

def _clean_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _resolve_serial_target(session: Session, detail: TaskDetail, picked_serial: str) -> SwapTarget:
    """Resolve ``picked_serial`` to the serial line holding the unit.

    FULL products may swap onto an unallocated serial line with the setting
    off. Picks through ``complete_pick_step`` use ``Web.engine.tasks.serial_pick``,
    which also splits multi-unit allocations and stamps stock without a serial.
    """
    from Web.engine.inventory import serials as serial_rules

    product_id = detail.product_id
    if product_id is None and detail.allocation_id:
        product_id = _get_allocation_source(session, detail)[1].product_id
    try:
        serial = serial_rules.normalise_serial(picked_serial, product_id=product_id, session=session)
    except serial_rules.SerialError as error:
        raise InventorySwapError(str(error)) from error
    line = serial_rules.find_serial_line(session, product_id, serial)
    if line is None:
        raise InventorySwapError(f"Serial {serial} is not on hand for product {product_id}")
    return SwapTarget(
        kind="inventory",
        inventory_id=int(line.id),
        named_by="picked_serial",
        serial=line.serial_number,
        setting_exempt_when_unallocated=(
            serial_rules.product_capture_mode(product_id, session) == serial_rules.SERIAL_CAPTURE_FULL
        ),
    )


def resolve_swap_target(
    session: Session,
    detail: TaskDetail,
    *,
    picked_inventory_id: Any = None,
    picked_container_id: Any = None,
    picked_serial: Any = None,
) -> Optional[SwapTarget]:
    """Return the stock the picker named, or ``None`` when nothing was named."""
    container_id = _clean_text(picked_container_id)
    serial = _clean_text(picked_serial)
    named = [
        name for name, value in (
            ("picked_inventory_id", picked_inventory_id),
            ("picked_container_id", container_id),
            ("picked_serial", serial),
        )
        if value is not None
    ]
    if not named:
        return None
    if len(named) > 1:
        raise InventorySwapError(
            f"Name the picked stock once: {', '.join(named)} were all given"
        )
    if serial is not None:
        return _resolve_serial_target(session, detail, serial)
    if container_id is not None:
        return SwapTarget(kind="container", container_id=container_id, named_by="picked_container_id")
    if isinstance(picked_inventory_id, bool) or not str(picked_inventory_id).strip().isdigit():
        raise InventorySwapError("picked_inventory_id must be an inventory line id")
    inventory_id = int(str(picked_inventory_id).strip())
    return SwapTarget(kind="inventory", inventory_id=inventory_id, named_by="picked_inventory_id")


def _names_current_source(target: SwapTarget, source: Inventory) -> bool:
    if target.kind == "inventory":
        return int(target.inventory_id) == int(source.id)
    return source.container_id is not None and str(target.container_id) == str(source.container_id)


def assert_no_swap_for_short(
    session: Session,
    detail: TaskDetail,
    *,
    picked_inventory_id: Any = None,
    picked_container_id: Any = None,
    picked_serial: Any = None,
) -> None:
    """Reject a short pick that names stock other than the allocated stock."""
    target = resolve_swap_target(
        session, detail,
        picked_inventory_id=picked_inventory_id,
        picked_container_id=picked_container_id,
        picked_serial=picked_serial,
    )
    if target is None or not detail.allocation_id:
        return
    _, source = _get_allocation_source(session, detail)
    if not _names_current_source(target, source):
        raise InventorySwapError(
            "An inventory swap cannot be combined with a short pick; pick the allocated stock "
            "or confirm the full quantity from the swapped stock"
        )


# ---------------------------------------------------------------------------
# Equivalence and eligibility
# ---------------------------------------------------------------------------

def _lot_attributes(row: Inventory) -> Tuple[Tuple[str, Any], ...]:
    lot = getattr(row, "lot", None)
    attributes = getattr(lot, "attributes", None) if lot is not None else None
    return _source_attributes_key(dict(attributes) if isinstance(attributes, dict) else None)


def _receipt_tracked(session: Session, product_id: Any) -> bool:
    product = session.get(Products, product_id) if product_id is not None else None
    return bool(getattr(product, "receipt_tracked", False))


def equivalence_mismatches(session: Session, allocated: Inventory, picked: Inventory) -> List[str]:
    """Return the fields on which ``picked`` differs from ``allocated``."""
    checks = [
        ("product", allocated.product_id, picked.product_id),
        ("owner", allocated.owner_id, picked.owner_id),
        ("location", allocated.location_id, picked.location_id),
        ("lot", allocated.lot_id, picked.lot_id),
        ("expiry", allocated.expiry_date, picked.expiry_date),
        ("condition", allocated.condition_code or "GOOD", picked.condition_code or "GOOD"),
        ("lot attributes", _lot_attributes(allocated), _lot_attributes(picked)),
    ]
    if _receipt_tracked(session, allocated.product_id):
        checks.append(("receipt", allocated.receipt_id, picked.receipt_id))
    return [name for name, left, right in checks if left != right]


def _equivalence_key(session: Session, row: Inventory) -> Tuple[Any, ...]:
    return (
        row.product_id, row.owner_id, row.location_id, row.lot_id, row.expiry_date,
        row.condition_code or "GOOD", _lot_attributes(row),
        row.receipt_id if _receipt_tracked(session, row.product_id) else None,
    )


def _assert_equivalent(session: Session, allocated: Inventory, picked: Inventory) -> None:
    mismatches = equivalence_mismatches(session, allocated, picked)
    if mismatches:
        raise InventorySwapError(
            f"Picked stock (inventory {picked.id}) does not match the allocated stock "
            f"(inventory {allocated.id}): {', '.join(mismatches)} differ"
        )


def _assert_location_pickable(session: Session, location_id: str) -> None:
    try:
        assert_location_allows_allocation(session, location_id, operation="swap pick stock in this location")
    except ValueError as error:
        raise InventorySwapError(str(error)) from error


def _active_allocated_qty(session: Session, inventory_id: int, exclude_allocation_ids: Iterable[int] = ()) -> int:
    query = session.query(func.coalesce(func.sum(Allocations.quantity), 0)).filter(
        Allocations.inventory_id == inventory_id,
        Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
    )
    excluded = [int(value) for value in exclude_allocation_ids]
    if excluded:
        query = query.filter(Allocations.id.notin_(excluded))
    return int(query.scalar() or 0)


def _active_allocations(session: Session, inventory_ids: Sequence[int]) -> List[Allocations]:
    if not inventory_ids:
        return []
    return (
        session.query(Allocations)
        .filter(Allocations.inventory_id.in_(list(inventory_ids)), Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .order_by(Allocations.id)
        .all()
    )


def _open_details_for_allocation(session: Session, allocation_id: int) -> List[TaskDetail]:
    return [
        detail
        for detail in session.query(TaskDetail).filter(TaskDetail.allocation_id == allocation_id).order_by(TaskDetail.id).all()
        if _normalized_status(detail.status) != "CANCELLED"
    ]


def _order_allocation_problem(allocation: Allocations) -> Optional[str]:
    if allocation.status not in ACTIVE_ALLOCATION_STATUSES:
        return f"allocation {allocation.id} is not active"
    if allocation.orderline_id is None:
        return f"allocation {allocation.id} is not for an order"
    if str(allocation.allocation_type or "").strip().upper() in NON_ORDER_ALLOCATION_TYPES:
        return f"allocation {allocation.id} is a {allocation.allocation_type} allocation"
    if allocation.status == COMMITTED_ALLOCATION_STATUS:
        return f"allocation {allocation.id} is already picked or packed"
    return None


def _detail_started(detail: TaskDetail) -> bool:
    return (
        _to_decimal(detail.actual_quantity) > 0
        or _normalized_status(detail.status) not in NOT_STARTED_DETAIL_STATUSES
    )


def _packed_container(session: Session, container_id: Optional[str]) -> Optional[str]:
    """Return the packed carton holding ``container_id`` (itself or an ancestor)."""
    seen = set()
    current = container_id
    while current and current not in seen:
        seen.add(current)
        container = session.get(Containers, current)
        if container is None:
            return None
        if container.packing_close is not None:
            return str(current)
        current = container.parent_container_id
    return None


def _stock_state_problem(session: Session, row: Inventory) -> Optional[str]:
    """Why stock is no longer in its pick-source state (packed, say)."""
    packed = _packed_container(session, row.container_id)
    if packed:
        return f"inventory {row.id} is in packed carton {packed}"
    return None


def _shipment_problem(session: Session, allocation: Allocations) -> Optional[str]:
    on_shipment = (
        session.query(OutboundShipmentLines.id)
        .filter(OutboundShipmentLines.allocation_id == int(allocation.id))
        .first()
    )
    if on_shipment is not None:
        return f"allocation {allocation.id} is on an outbound shipment"
    return None


def _exchange_partner_problem(
    session: Session,
    allocation: Allocations,
    excluded_partner_ids: Iterable[int] = (),
) -> Optional[str]:
    """Why another order's allocation may not trade sources with this pick.

    A partner must be unstarted order pick work whose stock is still in its
    pick-source state: not in a packed carton and not on a shipment. This
    matters most for allocations with no task (packed or staged stock).
    """
    if int(allocation.id) in set(int(value) for value in excluded_partner_ids):
        return f"allocation {allocation.id} belongs to the same batch pick"
    problem = _unstarted_allocation_problem(session, allocation)
    if problem:
        return problem
    problem = _shipment_problem(session, allocation)
    if problem:
        return problem
    row = session.get(Inventory, int(allocation.inventory_id))
    if row is not None:
        return _stock_state_problem(session, row)
    return None


def _unstarted_allocation_problem(
    session: Session,
    allocation: Allocations,
    *,
    allowed_detail_id: Optional[int] = None,
    header_id: Optional[int] = None,
) -> Optional[str]:
    """Why ``allocation`` may not be re-pointed on behalf of another pick."""
    problem = _order_allocation_problem(allocation)
    if problem:
        return problem
    for other_detail in _open_details_for_allocation(session, int(allocation.id)):
        if allowed_detail_id is not None and int(other_detail.id) == int(allowed_detail_id):
            continue
        header = other_detail.header
        if str(getattr(header, "task_type", "") or "").strip().upper() != "PICK":
            return f"allocation {allocation.id} belongs to a {header.task_type} task"
        if header_id is not None and int(other_detail.task_header_id) != int(header_id):
            return f"allocation {allocation.id} belongs to another task"
        if _detail_started(other_detail):
            return f"task detail {other_detail.id} for allocation {allocation.id} has already started"
        if other_detail.orderline_id != allocation.orderline_id:
            return f"task detail {other_detail.id} does not match allocation {allocation.id}"
    return None


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def _plan_line_move(
    session: Session,
    allocation: Allocations,
    source: Inventory,
    picked: Inventory,
    excluded_partner_ids: Iterable[int] = (),
) -> _Plan:
    """Move ``allocation`` to ``picked``, exchanging with another order if needed."""
    if int(picked.id) == int(source.id):
        return _Plan(mode="line")
    _assert_equivalent(session, source, picked)
    _assert_location_pickable(session, picked.location_id)
    state_problem = _stock_state_problem(session, picked)
    if state_problem:
        raise InventorySwapError(f"Picked stock cannot be swapped onto: {state_problem}")
    needed = int(allocation.quantity or 0)
    if int(picked.quantity or 0) <= 0:
        raise InventorySwapError(f"Picked stock (inventory {picked.id}) has no quantity")
    free = int(picked.quantity or 0) - _active_allocated_qty(session, int(picked.id))
    if free >= needed:
        return _Plan(mode="line", moves=[_Move(int(allocation.id), int(source.id), int(picked.id), "swap")])

    reasons = []
    for candidate in _active_allocations(session, [int(picked.id)]):
        if int(candidate.id) == int(allocation.id):
            continue
        if int(candidate.quantity or 0) != needed:
            reasons.append(f"allocation {candidate.id} is for {candidate.quantity}, not {needed}")
            continue
        problem = _exchange_partner_problem(session, candidate, excluded_partner_ids)
        if problem:
            reasons.append(problem)
            continue
        # The original line must hold the incoming allocation once ours leaves.
        source_free = int(source.quantity or 0) - _active_allocated_qty(
            session, int(source.id), exclude_allocation_ids=[int(allocation.id)],
        )
        if source_free < int(candidate.quantity or 0):
            reasons.append(f"inventory {source.id} cannot hold allocation {candidate.id}")
            continue
        return _Plan(mode="line", moves=[
            _Move(int(allocation.id), int(source.id), int(picked.id), "exchange", int(candidate.id)),
            _Move(int(candidate.id), int(picked.id), int(source.id), "exchange", int(allocation.id)),
        ])
    detail_text = f" ({'; '.join(reasons)})" if reasons else ""
    raise InventorySwapError(
        f"Picked stock (inventory {picked.id}) has {max(free, 0)} unallocated, {needed} needed, "
        f"and no other order's allocation can be exchanged{detail_text}"
    )


def _container_rows(session: Session, container_id: str) -> List[Inventory]:
    return (
        session.query(Inventory)
        .filter(Inventory.container_id == container_id, Inventory.quantity > 0)
        .order_by(Inventory.id)
        .all()
    )


def _container_pick_allocations(
    session: Session,
    detail: TaskDetail,
    source: Inventory,
) -> Optional[Dict[int, List[Allocations]]]:
    """Return allocations by row when this detail picks its whole source LP.

    A pick is a container pick when every stock line in the source LP is fully
    allocated, and every one of those allocations is unstarted pick work on
    this task (the picker takes the LP as a unit). Otherwise it is a pick from
    a container.
    """
    if source.container_id is None or _to_decimal(detail.actual_quantity) > 0:
        return None
    rows = _container_rows(session, source.container_id)
    if not rows or any(row.location_id != source.location_id for row in rows):
        return None
    allocations = _active_allocations(session, [int(row.id) for row in rows])
    by_row: Dict[int, List[Allocations]] = defaultdict(list)
    for allocation in allocations:
        by_row[int(allocation.inventory_id)].append(allocation)
    for row in rows:
        if sum(int(a.quantity or 0) for a in by_row[int(row.id)]) != int(row.quantity or 0):
            return None
    for allocation in allocations:
        if _unstarted_allocation_problem(
            session, allocation, allowed_detail_id=int(detail.id), header_id=int(detail.task_header_id),
        ):
            return None
        # Untasked reservations on the LP mean this task is not taking it whole.
        if not any(
            int(d.task_header_id) == int(detail.task_header_id)
            for d in _open_details_for_allocation(session, int(allocation.id))
        ):
            return None
    return {int(row.id): by_row[int(row.id)] for row in rows}


def _plan_container_pick(
    session: Session,
    source_rows: Dict[int, List[Allocations]],
    source_container_id: str,
    picked_container_id: str,
    picked_rows: List[Inventory],
    excluded_partner_ids: Iterable[int] = (),
) -> _Plan:
    for row in picked_rows:
        state_problem = _stock_state_problem(session, row)
        if state_problem:
            raise InventorySwapError(f"LP {picked_container_id} cannot be swapped onto: {state_problem}")
    originals = [session.get(Inventory, row_id) for row_id in source_rows]
    if len(picked_rows) != len(originals):
        raise InventorySwapError(
            f"LP {picked_container_id} holds {len(picked_rows)} stock lines but LP "
            f"{source_container_id} holds {len(originals)}; contents must match line for line"
        )
    picked_by_key: Dict[Tuple[Any, ...], List[Inventory]] = defaultdict(list)
    for row in picked_rows:
        picked_by_key[_equivalence_key(session, row)].append(row)
    originals_by_key: Dict[Tuple[Any, ...], List[Inventory]] = defaultdict(list)
    for row in originals:
        originals_by_key[_equivalence_key(session, row)].append(row)

    for key, rows in originals_by_key.items():
        candidates = picked_by_key.get(key, [])
        if len(candidates) != len(rows):
            row = rows[0]
            same_product = [p for p in picked_rows if p.product_id == row.product_id]
            if same_product:
                fields = equivalence_mismatches(session, row, same_product[0])
                reason = f"{', '.join(fields)} differ" if fields else "line counts differ"
            else:
                reason = f"no {row.product_id} stock"
            raise InventorySwapError(
                f"LP {picked_container_id} does not match LP {source_container_id} line for line: {reason}"
            )

    _assert_location_pickable(session, picked_rows[0].location_id)
    plan = _Plan(mode="container")
    for key, rows in originals_by_key.items():
        def needed(row):
            return sum(int(a.quantity or 0) for a in source_rows[int(row.id)])
        rows = sorted(rows, key=lambda r: (-needed(r), int(r.id)))
        candidates = sorted(
            picked_by_key[key],
            key=lambda r: (-(int(r.quantity or 0) - _active_allocated_qty(session, int(r.id))), int(r.id)),
        )
        for original, picked in zip(rows, candidates):
            need = needed(original)
            outgoing = source_rows[int(original.id)]
            incoming = _active_allocations(session, [int(picked.id)])
            incoming_qty = sum(int(a.quantity or 0) for a in incoming)
            free = int(picked.quantity or 0) - incoming_qty
            if free >= need:
                plan.moves.extend(
                    _Move(int(a.id), int(original.id), int(picked.id), "swap") for a in outgoing
                )
                continue
            # Exchange the whole line: the picked line's allocations come back
            # to the original line, which the outgoing allocations vacate.
            problems = [
                p for p in (_exchange_partner_problem(session, a, excluded_partner_ids) for a in incoming) if p
            ]
            if incoming_qty != need or problems or int(original.quantity or 0) < incoming_qty:
                reason = "; ".join(problems) if problems else (
                    f"{max(free, 0)} unallocated, {need} needed, and its {incoming_qty} allocated "
                    "cannot be exchanged"
                )
                raise InventorySwapError(
                    f"LP {picked_container_id} inventory {picked.id} cannot take the allocation: {reason}"
                )
            partner_in = int(incoming[0].id) if len(incoming) == 1 else None
            partner_out = int(outgoing[0].id) if len(outgoing) == 1 else None
            plan.moves.extend(
                _Move(int(a.id), int(original.id), int(picked.id), "exchange", partner_in) for a in outgoing
            )
            plan.moves.extend(
                _Move(int(a.id), int(picked.id), int(original.id), "exchange", partner_out) for a in incoming
            )
    return plan


def _plan_pick_from_container(
    session: Session,
    allocation: Allocations,
    source: Inventory,
    picked_container_id: str,
    picked_rows: List[Inventory],
    excluded_partner_ids: Iterable[int] = (),
) -> _Plan:
    candidates = [row for row in picked_rows if row.product_id == source.product_id]
    if not candidates:
        raise InventorySwapError(f"LP {picked_container_id} holds no {source.product_id} stock")
    equivalent = [row for row in candidates if not equivalence_mismatches(session, source, row)]
    if not equivalent:
        fields = equivalence_mismatches(session, source, candidates[0])
        raise InventorySwapError(
            f"No stock in LP {picked_container_id} matches the allocated stock: {', '.join(fields)} differ"
        )
    needed = int(allocation.quantity or 0)
    # Prefer a plain swap onto free stock over changing another order's pick.
    for row in equivalent:
        if int(row.quantity or 0) - _active_allocated_qty(session, int(row.id)) >= needed:
            return _plan_line_move(session, allocation, source, row, excluded_partner_ids)
    first_error = None
    for row in equivalent:
        try:
            return _plan_line_move(session, allocation, source, row, excluded_partner_ids)
        except InventorySwapError as error:
            first_error = first_error or error
    raise first_error


def _build_plan(
    session: Session,
    detail: TaskDetail,
    target: SwapTarget,
    excluded_partner_ids: Iterable[int] = (),
) -> Tuple[_Plan, Allocations, Inventory]:
    allocation, source = _get_allocation_source(session, detail)
    problem = _order_allocation_problem(allocation)
    if problem:
        raise InventorySwapError(f"Cannot swap this pick's stock: {problem}")
    if _names_current_source(target, source):
        return _Plan(mode="line"), allocation, source

    if target.kind == "inventory":
        picked = session.get(Inventory, int(target.inventory_id))
        if picked is None:
            raise InventorySwapError(f"Picked inventory {target.inventory_id} not found")
        return _plan_line_move(session, allocation, source, picked, excluded_partner_ids), allocation, source

    picked_rows = _container_rows(session, target.container_id)
    if not picked_rows:
        raise InventorySwapError(f"LP {target.container_id} holds no stock")
    here = [row for row in picked_rows if row.location_id == source.location_id]
    if not here:
        raise InventorySwapError(
            f"LP {target.container_id} is not in location {source.location_id}; "
            "swaps must stay in the allocated location"
        )
    if len(here) != len(picked_rows):
        raise InventorySwapError(f"LP {target.container_id} is split across locations")

    container_allocations = _container_pick_allocations(session, detail, source)
    if container_allocations is not None:
        plan = _plan_container_pick(
            session, container_allocations, source.container_id, target.container_id, picked_rows,
            excluded_partner_ids,
        )
    else:
        plan = _plan_pick_from_container(
            session, allocation, source, target.container_id, picked_rows, excluded_partner_ids,
        )
    return plan, allocation, source


# ---------------------------------------------------------------------------
# Locking and applying
# ---------------------------------------------------------------------------

def _lock_plan(session: Session, detail: TaskDetail, plan: _Plan) -> None:
    """Lock commitments, details, allocations then stock, each in id order."""
    allocation_ids = plan.allocation_ids()
    allocations = session.query(Allocations).filter(Allocations.id.in_(allocation_ids)).all()
    details = (
        session.query(TaskDetail)
        .filter(TaskDetail.allocation_id.in_(allocation_ids))
        .all()
    )
    detail_ids = sorted({int(d.id) for d in details} | {int(detail.id)})
    # lock_pick_commitments locks the order lines behind PICK details; an
    # exchange partner may have no task yet, so lock every allocation's line
    # in the same sorted call.
    orderline_ids = {a.orderline_id for a in allocations} | {d.orderline_id for d in details}
    orderline_ids.add(detail.orderline_id)
    lock_line_commitments(session, [line_id for line_id in orderline_ids if line_id is not None])
    (
        session.query(TaskDetail)
        .filter(TaskDetail.id.in_(detail_ids))
        .order_by(TaskDetail.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    (
        session.query(Allocations)
        .filter(Allocations.id.in_(allocation_ids))
        .order_by(Allocations.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    (
        session.query(Inventory)
        .filter(Inventory.id.in_(plan.inventory_ids()))
        .order_by(Inventory.id)
        .with_for_update(of=Inventory)
        .populate_existing()
        .all()
    )


def _container_label(container_id: Optional[str]) -> str:
    return f"LP {container_id}" if container_id else "no LP"


def _apply_plan(
    session: Session,
    detail: TaskDetail,
    plan: _Plan,
    *,
    user_id: Optional[int],
    target: SwapTarget,
) -> List[Dict[str, Any]]:
    from Web.engine.integration.events import record_warehouse_event

    now = _utc_now()
    applied: List[Dict[str, Any]] = []
    vacated_rows: Dict[int, Inventory] = {}
    for move in plan.moves:
        allocation = session.get(Allocations, move.allocation_id)
        from_row = session.get(Inventory, move.from_inventory_id)
        to_row = session.get(Inventory, move.to_inventory_id)
        allocation.inventory_id = int(to_row.id)
        allocation.last_updated = now
        vacated_rows[int(from_row.id)] = from_row
        affected_details = [
            d for d in _open_details_for_allocation(session, int(allocation.id))
            if _normalized_status(d.status) not in TERMINAL_TASK_DETAIL_STATUSES
        ]
        for affected in affected_details:
            affected.from_location_id = to_row.location_id
            affected.from_container_id = to_row.container_id
        detail_ids = [int(d.id) for d in affected_details]
        summary = {
            "allocation_id": int(allocation.id),
            "task_detail_ids": detail_ids,
            "orderline_id": allocation.orderline_id,
            "product_id": to_row.product_id,
            "quantity": int(allocation.quantity or 0),
            "location_id": to_row.location_id,
            "from_inventory_id": int(from_row.id),
            "to_inventory_id": int(to_row.id),
            "from_container_id": from_row.container_id,
            "to_container_id": to_row.container_id,
            "kind": move.kind,
            "mode": plan.mode,
            "exchanged_with_allocation_id": move.exchanged_with_allocation_id,
            "initiated_by_task_detail_id": int(detail.id),
            "named_by": target.named_by,
            "user_id": user_id,
        }
        exchange_text = (
            f", exchanged with allocation {move.exchanged_with_allocation_id}"
            if move.exchanged_with_allocation_id else (", exchange" if move.kind == "exchange" else "")
        )
        note = (
            f"[{now.isoformat()}] Inventory swap ({plan.mode}{exchange_text}): allocation {allocation.id} "
            f"qty {summary['quantity']} at {to_row.location_id} moved from inventory {from_row.id} "
            f"({_container_label(from_row.container_id)}) to inventory {to_row.id} "
            f"({_container_label(to_row.container_id)}); picked on step {detail.id}"
            + (f" by user {user_id}" if user_id is not None else "")
        )
        for header in dict.fromkeys(d.header for d in affected_details):
            _append_header_note(header, note)
        if not affected_details:
            _append_header_note(detail.header, note)
        record_warehouse_event(
            session,
            resource=EVENT_RESOURCE,
            resource_id=int(allocation.id),
            operation=EVENT_OPERATION,
            data=summary,
            owner_id=to_row.owner_id,
        )
        applied.append(summary)
    session.flush()
    # A non-FULL serial stamped on a line is valid only while that line stays
    # allocated: apply the serial unpick rule to lines the swap vacated. Lines
    # that got an exchanged allocation back stay allocated and keep theirs.
    from Web.engine.inventory.serials import clear_unpicked_serials

    clear_unpicked_serials(session, [vacated_rows[row_id] for row_id in sorted(vacated_rows)])
    return applied


def swap_allocation_source(
    session: Session,
    detail: TaskDetail,
    *,
    user_id: Optional[int] = None,
    picked_inventory_id: Any = None,
    picked_container_id: Any = None,
    picked_serial: Any = None,
    allow_inventory_swap: bool = False,
    target: Optional[SwapTarget] = None,
    excluded_partner_ids: Iterable[int] = (),
) -> Dict[str, Any]:
    """Move ``detail``'s allocation onto the stock the picker actually took.

    The caller holds the detail's commitment and row locks. Returns a summary;
    ``swapped`` is false when the named stock is already the allocated stock.
    Flushes, never commits: the caller completes the pick in the same
    transaction and rolls back on any error. ``excluded_partner_ids`` are
    allocations that may never be exchange partners (a batch's own details).
    """
    excluded_partner_ids = frozenset(int(value) for value in excluded_partner_ids if value is not None)
    if target is None:
        target = resolve_swap_target(
            session, detail,
            picked_inventory_id=picked_inventory_id,
            picked_container_id=picked_container_id,
            picked_serial=picked_serial,
        )
    unchanged = {"swapped": False, "mode": None, "exchanged": False, "moves": []}
    if target is None:
        return unchanged
    if not detail.allocation_id:
        raise InventorySwapError("Inventory swaps need an allocation-backed pick")
    header = detail.header
    if str(getattr(header, "task_type", "") or "").strip().upper() != "PICK":
        raise InventorySwapError("Inventory swaps are only available on PICK tasks")

    _, current_source = _get_allocation_source(session, detail)
    if _names_current_source(target, current_source):
        return unchanged
    if not allow_inventory_swap and not target.setting_exempt_when_unallocated:
        raise InventorySwapNotAllowed(SWAP_DISABLED_MESSAGE)

    plan, _, _ = _build_plan(session, detail, target, excluded_partner_ids)
    if not plan.moves:
        return unchanged
    if not allow_inventory_swap and (plan.has_exchange or plan.mode != "line"):
        raise InventorySwapNotAllowed(SWAP_DISABLED_MESSAGE)

    try:
        _lock_plan(session, detail, plan)
    except DBAPIError as error:
        raise InventorySwapConflict(REFRESH_MESSAGE) from error
    try:
        locked_plan, _, _ = _build_plan(session, detail, target, excluded_partner_ids)
    except InventorySwapError as error:
        raise InventorySwapConflict(f"{REFRESH_MESSAGE} ({error})") from error
    if locked_plan.signature() != plan.signature():
        raise InventorySwapConflict(REFRESH_MESSAGE)

    moves = _apply_plan(session, detail, locked_plan, user_id=user_id, target=target)
    return {
        "swapped": True,
        "mode": locked_plan.mode,
        "exchanged": locked_plan.has_exchange,
        "moves": moves,
    }
