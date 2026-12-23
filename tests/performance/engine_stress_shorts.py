"""Short-pick scenarios for the engine stress test.

Stock goes missing from pick faces that already hold allocations, just before
picking, so pickers really do arrive at short shelves:

- an emptied face (everything gone);
- a partial shortfall (fewer units than are allocated);
- a chained shortage: the product's other faces are emptied too, so an inline
  reallocation lands on a shelf that is also short, or finds nothing at all.

Each wave runs one short policy: ``reallocate`` (inline reallocation onto the
picker's tote), ``requeue`` (the shortage goes back to allocation) or
``accept`` (the order line's fulfilment is reduced). Pickers also sometimes
report a short when the stock is really there (a "false short", such as a
damaged-looking item), which the following count must find with no variance.

Every short the API reports is recorded with its outcome, and the checks below
follow reallocation chains, holds, counts and fulfilment changes through the
API afterwards.
"""

from __future__ import annotations

import threading
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

FINISHED = {"COMPLETE", "SHORT", "CANCELLED"}
POLICIES = ("reallocate", "requeue", "accept")


@dataclass
class ShortEvent:
    kind: str                 # pick | replenishment | handset
    policy: str
    detail_id: int
    header_id: int
    orderline_id: str | None
    location_id: str
    product_id: str
    container_id: str | None
    planned: int
    picked: int
    false_short: bool
    at: str
    area_gate: str | None = None
    reallocated: bool = False
    replacement_detail_ids: list = field(default_factory=list)
    replacement_locations: list = field(default_factory=list)
    message: str | None = None
    held: int = 0
    count_task_id: int | None = None
    fulfilment_adjustment: object = None
    free_elsewhere: int | None = None   # system-free units at other pick faces when the short was reported
    skipped_in_use: int = 0             # candidate lines the planner skipped because another writer held them

    @property
    def short(self):
        return self.planned - self.picked


class ShortLedger:
    def __init__(self):
        self._lock = threading.Lock()
        self.events: list[ShortEvent] = []
        self.sabotage = Counter()
        self.handset = Counter()

    def add(self, event: ShortEvent):
        with self._lock:
            self.events.append(event)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def pick_face_ids(run) -> set:
    return set(run.pick_locations) | set(run.pallet_pick_locations)


def free_elsewhere(run, product_id: str, excluded_location: str) -> int:
    """System-free stock of a product on pick faces other than the shorted one."""
    faces = pick_face_ids(run)
    free = 0
    for row in run.api.paged("/api/inventory", **{"filter[product_id]": product_id, "filter[owner_id]": run.owner_id}):
        location = row.get("location_id")
        if location == excluded_location or location not in faces:
            continue
        free += max(0, int(row.get("quantity") or 0) - int(row.get("allocated_quantity") or 0)
                    - int(row.get("held_quantity") or 0))
    return free


# --------------------------------------------------------------------------- #
# Spare faces: free stock somewhere else, so inline reallocation has a choice
# --------------------------------------------------------------------------- #

def top_up_spare_faces(run) -> dict:
    """An operator tops up an empty pick face from bulk with a manual loose move.

    Demand-led replenishment only brings what the orders need, so without this
    no pick face ever holds free stock and every inline reallocation is declined.
    """
    from tests.performance.engine_stress_test import ApiError, stock_at

    args, rng = run.args, run.rng
    stats = Counter()
    occupied = {r.get("location_id") for r in run.api.paged("/api/inventory", **{"filter[owner_id]": run.owner_id})
                if int(r.get("quantity") or 0)}
    spare = [loc for loc in run.pick_locations if loc not in occupied]
    rng.shuffle(spare)
    bulk = set(run.bulk_locations)
    for product_id in run.products:
        if not spare or rng.random() >= args.topup_share:
            continue
        rows = [r for r in run.api.paged("/api/inventory", **{"filter[product_id]": product_id,
                                                              "filter[owner_id]": run.owner_id})
                if r.get("location_id") in bulk]
        for row in rows:
            key = (row["location_id"], product_id, row.get("container_id") or None)
            free = int(row.get("quantity") or 0) - int(row.get("allocated_quantity") or 0) - int(row.get("held_quantity") or 0)
            if free <= 0 or run.model.discrepancy(key):
                continue
            target = spare.pop()
            quantity = min(free, args.topup_units)
            with run.model.locations(row["location_id"], target):
                if run.model.discrepancy(key):
                    spare.append(target)
                    break
                try:
                    run.api.post("/api/move/move-loose", {
                        "from_location_id": row["location_id"], "item_code": product_id, "owner_id": run.owner_id,
                        "to_location_id": target, "quantity_to_move": quantity, "inventory_id": int(row["id"]),
                        **({"from_container": row["container_id"]} if row.get("container_id") else {}),
                    })
                except ApiError as error:
                    stats["refused"] += 1
                    run.fail("shorts.top_up", error, product=product_id)
                    break
            stats["faces"] += 1
            stats["units"] += quantity
            break
    run.shorts.sabotage.update({f"top_up_{k}": v for k, v in stats.items()})
    return dict(stats)


# --------------------------------------------------------------------------- #
# Sabotage: make allocated pick faces physically short before picking
# --------------------------------------------------------------------------- #

def sabotage_pick_faces(run) -> dict:
    from tests.performance.engine_stress_test import stock_at

    args, rng, ledger = run.args, run.rng, run.shorts
    faces = pick_face_ids(run)
    allocated = defaultdict(int)
    for wave_id in run.wave_ids:
        body = run.api.get(f"/api/waves/{wave_id}/allocations", **{"filter[allocation_status]": "ALLOCATED"})
        for row in (body.get("data") or {}).get("allocations") or []:
            if row.get("from_location_id") in faces:
                key = (row["from_location_id"], row["product_id"], row.get("from_container_id") or None)
                allocated[key] += int(row.get("allocation_quantity") or 0)
    stats = Counter(candidates=len(allocated))
    chosen = [key for key in allocated if rng.random() < args.sabotage_share]
    for key in chosen:
        location_id, product_id, container_id = key
        with run.model.locations(location_id):
            system = sum(int(r["quantity"]) for r in stock_at(run, location_id)
                         if r.get("product_id") == product_id and (r.get("container_id") or None) == container_id)
            physical = system + run.model.discrepancy(key)
            if physical <= 0:
                continue
            if rng.random() < args.empty_face_share:
                lose, scenario = physical, "emptied_faces"
            else:
                # Leave fewer units than are allocated, so the picks are short.
                keep = rng.randint(0, max(0, min(physical, allocated[key]) - 1))
                lose, scenario = physical - keep, "partial_faces"
            if lose <= 0:
                continue
            run.model.lose(key, lose)
            stats[scenario] += 1
            stats["units_removed"] += lose
        if rng.random() < args.chain_share:
            stats.update(empty_other_faces(run, product_id, location_id))
    ledger.sabotage.update(stats)
    return dict(stats)


def empty_other_faces(run, product_id: str, shorted_location: str) -> Counter:
    """Empty the product's other faces too, so a reallocation meets another short shelf."""
    from tests.performance.engine_stress_test import stock_at

    stats = Counter()
    faces = pick_face_ids(run)
    rows = [r for r in run.api.paged("/api/inventory", **{"filter[product_id]": product_id,
                                                          "filter[owner_id]": run.owner_id})
            if r.get("location_id") in faces and r.get("location_id") != shorted_location
            and int(r.get("quantity") or 0) > 0]
    for location_id in sorted({r["location_id"] for r in rows}):
        with run.model.locations(location_id):
            for row in stock_at(run, location_id):
                if row.get("product_id") != product_id:
                    continue
                key = (location_id, product_id, row.get("container_id") or None)
                physical = int(row["quantity"]) + run.model.discrepancy(key)
                if physical > 0:
                    run.model.lose(key, physical)
                    stats["chained_faces"] += 1
                    stats["units_removed"] += physical
    return stats


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #

def all_pick_details(run) -> tuple[dict, dict]:
    headers, details = {}, {}
    for wave_id in run.wave_ids:
        for header in run.api.paged("/api/tasks", **{"filter[wave_id]": wave_id, "filter[task_type]": "PICK",
                                                     "include": "details"}):
            headers[int(header["id"])] = header
            for detail in header.get("details") or []:
                details[int(detail["id"])] = {**detail, "header_id": int(header["id"])}
    return headers, details


def short_checks(run) -> tuple[list, dict]:
    ledger = run.shorts
    checks = []

    def check(name, ok, warning=False, **detail):
        checks.append({"check": name, "ok": bool(ok), **({"warning": True} if warning else {}), **detail})

    headers, details = all_pick_details(run)
    events = ledger.events

    # 1. Every reallocated detail replaces a real short from a different shelf on the same tote and line.
    chain_problems = []
    replacements = [d for d in details.values() if d.get("reallocated_from_task_detail_id")]
    for replacement in replacements:
        original = details.get(int(replacement["reallocated_from_task_detail_id"]))
        problem = {}
        if original is None:
            problem["original"] = "missing"
        else:
            if replacement.get("from_location_id") == original.get("from_location_id"):
                problem["same_location"] = replacement.get("from_location_id")
            if replacement.get("orderline_id") != original.get("orderline_id"):
                problem["orderline"] = [original.get("orderline_id"), replacement.get("orderline_id")]
            if replacement["header_id"] != original["header_id"]:
                problem["header"] = [original["header_id"], replacement["header_id"]]
            if str(original.get("status")).upper() != "SHORT":
                problem["original_status"] = original.get("status")
        header = headers.get(replacement["header_id"]) or {}
        if replacement.get("to_container_id") != header.get("container_id"):
            problem["tote"] = [header.get("container_id"), replacement.get("to_container_id")]
        if str(replacement.get("status")).upper() not in FINISHED:
            problem["status"] = replacement.get("status")
        if problem:
            chain_problems.append({"detail": replacement["id"], **problem})
    depth = Counter()
    for replacement in replacements:
        hops, current = 0, replacement
        while current and current.get("reallocated_from_task_detail_id") and hops < 20:
            hops += 1
            current = details.get(int(current["reallocated_from_task_detail_id"]))
        depth[hops] += 1
    check("reallocated picks come from another shelf, on the same tote and order line, and finish",
          not chain_problems, replacements=len(replacements), chain_depths=dict(depth), problems=chain_problems[:20])

    # 2. What the API said it reallocated is what the tasks show.
    reported_problems = []
    for event in [e for e in events if e.reallocated]:
        missing = [i for i in event.replacement_detail_ids if int(i) not in details]
        same_shelf = event.location_id in event.replacement_locations
        quantity = sum(int(float(details[int(i)].get("planned_quantity") or 0))
                       for i in event.replacement_detail_ids if int(i) in details)
        if missing or same_shelf or quantity != event.short:
            reported_problems.append({"detail": event.detail_id, "missing": missing, "same_shelf": same_shelf,
                                      "short": event.short, "replacement_planned": quantity})
    check("each reported reallocation covers exactly the shortage, with real replacement picks",
          not reported_problems, reallocations=sum(e.reallocated for e in events), problems=reported_problems[:20])

    # 3. Reallocation declined although free stock sat on other faces: worth a look, not necessarily a bug.
    missed = [{"detail": e.detail_id, "product": e.product_id, "short": e.short, "free_elsewhere": e.free_elsewhere,
               "skipped_in_use": e.skipped_in_use, "area_gate": e.area_gate, "message": e.message}
              for e in events if e.policy == "reallocate" and e.kind == "pick" and not e.reallocated
              and e.short and (e.free_elsewhere or 0) >= e.short]
    # Declines the engine now explains as busy stock are expected under contention, not a missed reallocation.
    unexplained = [m for m in missed if not m["skipped_in_use"]]
    check("reallocation used free stock on other faces when it existed (or said it was busy)", not unexplained,
          warning=True, declined_with_free_stock=missed[:20], explained_as_busy=len(missed) - len(unexplained))

    # 4. No short-pick hold survives the counts.
    held = [{"inventory": r["id"], "location": r.get("location_id"), "held": r.get("held_quantity")}
            for r in run.api.paged("/api/inventory", **{"filter[owner_id]": run.owner_id})
            if int(r.get("held_quantity") or 0)]
    check("no short-pick holds remain after counting", not held, holds=held[:20])

    # 5. Every shelf reported short was counted afterwards.
    uncounted = []
    first_short = {}
    for event in events:
        if event.short and event.held:
            first_short[event.location_id] = min(first_short.get(event.location_id, event.at), event.at)
    for location_id, at in first_short.items():
        results = run.api.get("/api/counts/results", **{"filter[location_id]": location_id,
                                                        "filter[counted_at_from]": at, "page[size]": 1})
        if not (results.get("data") or []):
            uncounted.append(location_id)
    check("every shelf with a short-pick hold was counted after the short", not uncounted,
          held_locations=len(first_short), uncounted=uncounted[:20])

    # 6. Accepted shorts reduced the order line's fulfilment by exactly the short.
    accepted = Counter()
    for event in events:
        if event.policy == "accept" and event.kind == "pick" and event.short and event.orderline_id:
            accepted[event.orderline_id] += event.short
    fulfilment_problems = []
    accept_orders = {line.rsplit("-L", 1)[0] for line in accepted}
    for order_id in sorted(accept_orders):
        order = run.api.get(f"/api/orders/{order_id}")["data"]
        for line in order.get("orderlines") or order.get("lines") or []:
            reduction = int(line.get("ordered_quantity") or 0) - int(line.get("fulfilment_quantity") or 0)
            if line["id"] in accepted and reduction != accepted[line["id"]]:
                fulfilment_problems.append({"line": line["id"], "accepted_short": accepted[line["id"]],
                                            "fulfilment_reduced_by": reduction})
    check("accepted shorts reduced fulfilment by exactly the short", not fulfilment_problems,
          lines=len(accepted), problems=fulfilment_problems[:20])

    # 7. Shorts on lines that were not accepted left fulfilment alone.
    untouched_problems = []
    other_lines = {e.orderline_id for e in events
                   if e.kind == "pick" and e.policy != "accept" and e.short and e.orderline_id} - set(accepted)
    for order_id in sorted({line.rsplit("-L", 1)[0] for line in other_lines}):
        order = run.api.get(f"/api/orders/{order_id}")["data"]
        for line in order.get("orderlines") or order.get("lines") or []:
            if line["id"] in other_lines and int(line.get("fulfilment_quantity") or 0) != int(line.get("ordered_quantity") or 0):
                untouched_problems.append({"line": line["id"], "ordered": line.get("ordered_quantity"),
                                           "fulfilment": line.get("fulfilment_quantity")})
    check("reallocated and requeued shorts kept the order line's full fulfilment target", not untouched_problems,
          lines=len(other_lines), problems=untouched_problems[:20])

    return checks, scoreboard(ledger)


def scoreboard(ledger: ShortLedger) -> dict:
    by = defaultdict(Counter)
    messages = Counter()
    for event in ledger.events:
        group = by[f"{event.kind}:{event.policy}"]
        group["shorts"] += 1
        group["units_short"] += event.short
        group["false_shorts"] += event.false_short
        group["to_zero"] += event.picked == 0
        group["reallocated"] += event.reallocated
        group["held_units"] += event.held
        group["count_tasks"] += event.count_task_id is not None
        group["declined_busy"] += bool(event.skipped_in_use) and not event.reallocated
        if event.area_gate:
            group["area_gated"] += 1
        if event.message and not event.reallocated:
            messages[event.message.split(" at ")[0][:120]] += 1
    return {"sabotage": dict(ledger.sabotage), "by_kind_and_policy": {k: dict(v) for k, v in by.items()},
            "handset": dict(ledger.handset), "declined_reasons": dict(messages.most_common(10)),
            "events": [asdict(e) for e in ledger.events[:400]]}
