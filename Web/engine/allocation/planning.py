"""Plan which stock lines cover a demand: the one candidate walk for allocation.

Used by the allocator's template and default paths and by inline short-pick
reallocation, so the step rules, checks and locking can't drift apart.

A plan is a list of steps, each with an ordered candidate source (inventory
ids, optionally with an availability hint from the search). Candidates are
locked in batches with one ``FOR UPDATE SKIP LOCKED`` statement per batch:
each batch is the shortest run of candidates whose hinted availability covers
what is still needed. Rows another worker holds are skipped. Each locked row
is rechecked (product, owner, condition, location lock, optional exclusions)
and its free quantity recomputed before any of it is planned.

Step rules:

- ``must_fully_allocate``: the step must cover everything still needed. If it
  falls short its stock is dropped from the plan and planning stops (no later
  step runs); the caller reports the stop.
- ``STOP_ON_MATCH`` / ``CONTINUE_IF_NO_MATCH``: stop after a step that found
  anything.
- ``CONTINUE_IF_REMAINING`` (default): go on while anything is still needed.

Planning writes nothing; the caller creates the allocations.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Tuple

from sqlalchemy import func

from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES
from Web.models import Allocations, Inventory, Locations

Candidate = Tuple[int, Optional[int]]  # (inventory_id, hinted available quantity or None)


@dataclass
class PlanStep:
    candidates: Callable[[], Iterable[Candidate]]
    progression_mode: str = "CONTINUE_IF_REMAINING"
    must_fully_allocate: bool = False
    label: str = ""


@dataclass
class Plan:
    lines: List[Tuple[Inventory, int]] = field(default_factory=list)
    locations: Dict[int, Locations] = field(default_factory=dict)
    remaining: int = 0
    stopped_at: Optional[str] = None  # label of a must_fully_allocate step that fell short
    # Candidates skipped because another transaction held them (or they
    # vanished): a shortfall with any of these may be contention, not stock.
    skipped_in_use: int = 0


def lock_candidates(
    session, inventory_ids: List[int], product_id: str, owner_id: str,
) -> Dict[int, Tuple[Inventory, int, Optional[str]]]:
    """Lock the candidates no one else holds (one SKIP LOCKED statement).

    Returns ``{inventory_id: (row, free quantity, skip reason or None)}``; a
    row of another product or owner has a reason, one not fulfillable has 0.
    """
    from Web.engine.inventory.conditions import is_fulfillable

    rows = (
        session.query(Inventory)
        .filter(Inventory.id.in_(inventory_ids))
        .order_by(Inventory.id)
        .with_for_update(skip_locked=True, of=Inventory)
        .populate_existing()
        .all()
    )
    if not rows:
        return {}
    allocated = {
        int(inventory_id): int(quantity or 0)
        for inventory_id, quantity in session.query(Allocations.inventory_id, func.sum(Allocations.quantity))
        .filter(Allocations.inventory_id.in_([int(row.id) for row in rows]), Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .group_by(Allocations.inventory_id)
        .all()
    }
    result: Dict[int, Tuple[Inventory, int, Optional[str]]] = {}
    for row in rows:
        reason = None
        if str(row.product_id) != str(product_id):
            reason = f"product {row.product_id} does not match {product_id}."
        elif str(row.owner_id) != str(owner_id):
            reason = f"owner {row.owner_id} does not match {owner_id}."
        free = 0
        if reason is None and is_fulfillable(session, row):
            free = max(int(row.quantity or 0) - allocated.get(int(row.id), 0), 0)
        result[int(row.id)] = (row, free, reason)
    return result


def plan_candidates(
    session,
    *,
    product_id: str,
    owner_id: str,
    quantity: int,
    steps: Iterable[PlanStep],
    excluded_location_id: Optional[str] = None,
    require_pick_from: bool = False,
    log: Optional[Callable[[str], None]] = None,
    before_batch: Optional[Callable[[], object]] = None,
) -> Plan:
    from Web.engine.location_lock import location_lock_blocks_allocation

    note = log or (lambda _message: None)
    plan = Plan(remaining=int(quantity))
    planned: Dict[int, int] = {}
    order: List[int] = []
    rows: Dict[int, Inventory] = {}
    location_cache: Dict[str, Optional[Locations]] = {}

    def location_problem(row: Inventory) -> Optional[str]:
        key = str(row.location_id)
        if key not in location_cache:
            location_cache[key] = session.query(Locations).filter(Locations.id == row.location_id).first()
        location = location_cache[key]
        if location is None:
            return "location not found"
        if excluded_location_id and key == str(excluded_location_id):
            return "excluded location"
        if location_lock_blocks_allocation(getattr(location, "location_lock", None)):
            return f"Location {key} is locked; cannot allocate stock from this location"
        if require_pick_from:
            location_type = getattr(location, "location_type", None)
            if location_type is None or not bool(getattr(location_type, "pick_from", False)):
                return "not a pick location"
        return None

    def batches(source: Iterator[Candidate], need: Callable[[], int]):
        while need() > 0:
            batch: List[int] = []
            covered = 0
            for inventory_id, hint in source:
                batch.append(int(inventory_id))
                covered += max(int(hint), 0) if hint is not None else 1
                if covered >= need():
                    break
            if not batch:
                return
            yield batch

    for step in steps:
        if plan.remaining <= 0:
            break
        step_lines: Dict[int, int] = {}
        step_need = [plan.remaining]
        for batch in batches(iter(step.candidates()), lambda: step_need[0]):
            if before_batch is not None:
                before_batch()
            locked = lock_candidates(session, batch, product_id, owner_id)
            for inventory_id in batch:
                if step_need[0] <= 0:
                    break
                entry = locked.get(inventory_id)
                if entry is None:
                    note(f"Skipped candidate inventory {inventory_id}: inventory row not found or in use.")
                    plan.skipped_in_use += 1
                    continue
                row, free, reason = entry
                if reason is not None:
                    note(f"Skipped candidate inventory {inventory_id}: {reason}")
                    continue
                problem = location_problem(row)
                if problem is not None:
                    if problem not in ("excluded location", "not a pick location"):
                        note(f"Skipped candidate inventory {inventory_id}: {problem}")
                    continue
                available = free - planned.get(inventory_id, 0) - step_lines.get(inventory_id, 0)
                if available <= 0:
                    continue
                take = min(step_need[0], available)
                step_lines[inventory_id] = step_lines.get(inventory_id, 0) + take
                rows[inventory_id] = row
                step_need[0] -= take
        found = plan.remaining - step_need[0]
        if step.must_fully_allocate and step_need[0] > 0:
            plan.stopped_at = step.label
            break
        for inventory_id, take in step_lines.items():
            if inventory_id not in planned:
                order.append(inventory_id)
            planned[inventory_id] = planned.get(inventory_id, 0) + take
        plan.remaining = step_need[0]
        mode = str(step.progression_mode or "CONTINUE_IF_REMAINING").strip().upper()
        if mode in ("STOP_ON_MATCH", "CONTINUE_IF_NO_MATCH") and found > 0:
            break

    plan.lines = [(rows[inventory_id], planned[inventory_id]) for inventory_id in order]
    plan.locations = {
        inventory_id: location_cache.get(str(rows[inventory_id].location_id))
        for inventory_id in order
    }
    return plan
