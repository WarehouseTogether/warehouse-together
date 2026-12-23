"""Ask for locations to be counted, and cancel requests nobody has started.

Callers own the commit. Each location gets one count task, which the Location
Count handset process hands out.
"""

from Web.engine.inventory.service import SHORT_HOLD_ALLOCATION_TYPE
from Web.engine.tasks.service import ensure_committing_location_count_task
from Web.models import Allocations, Inventory, Locations, Products, TaskDetail, TaskHeader

MAX_LOCATIONS = 200


def request_counts(session, *, location_id=None, to_location_id=None, product_id=None, priority=None, note=None):
    start, end, product = (str(value or "").strip() for value in (location_id, to_location_id, product_id))
    if product and (start or end):
        raise ValueError("Choose locations or a product, not both")
    if not product and not start:
        raise ValueError("Choose a location or a product to count")
    if product:
        if session.get(Products, product) is None:
            raise ValueError(f"Product {product} not found")
        rows = (
            session.query(Inventory.location_id).filter(Inventory.product_id == product, Inventory.quantity > 0)
            .distinct().order_by(Inventory.location_id).limit(MAX_LOCATIONS + 1).all()
        )
        if not rows:
            raise ValueError(f"There is no stock of {product} to count")
    else:
        for value in filter(None, (start, end)):
            if session.get(Locations, value) is None:
                raise ValueError(f"Location {value} not found")
        if end and end < start:
            start, end = end, start
        rows = (
            session.query(Locations.id)
            .filter(Locations.id.collate("C").between(start, end) if end else Locations.id == start)
            .order_by(Locations.id).limit(MAX_LOCATIONS + 1).all()
        )
    if len(rows) > MAX_LOCATIONS:
        raise ValueError(f"That covers more than {MAX_LOCATIONS} locations; ask for a smaller run")
    text = "Count requested" + (f" for {product}" if product else "") + (f": {note.strip()}" if note and note.strip() else "")
    created, already = [], []
    for (location,) in rows:
        result = ensure_committing_location_count_task(session, location_id=location, note=text, priority=priority)
        (created if result["count_task_created"] else already).append(location)
    message = f"{len(created)} count{'' if len(created) == 1 else 's'} added to the queue."
    if already:
        message += f" {len(already)} already waiting to be counted."
    return {"locations": created, "already_open": already, "message": message}


def cancel_counts(session, *, task_ids):
    ids = sorted(set(task_ids))
    tasks = (
        session.query(TaskHeader).filter(TaskHeader.id.in_(ids), TaskHeader.task_type == "COUNT")
        .order_by(TaskHeader.id).with_for_update().populate_existing().all()
    )
    if len(tasks) != len(ids):
        raise ValueError("One or more counts were not found")
    for task in tasks:
        if task.status not in ("PLANNED", "RELEASED", "ASSIGNED"):
            raise ValueError(f"Count {task.id} has been started or finished, so it cannot be cancelled")
        held = (
            session.query(Allocations.id).join(Inventory, Inventory.id == Allocations.inventory_id)
            .join(TaskDetail, TaskDetail.from_location_id == Inventory.location_id)
            .filter(TaskDetail.task_header_id == task.id, Allocations.status == "ALLOCATED",
                    Allocations.allocation_type == SHORT_HOLD_ALLOCATION_TYPE)
            .first()
        )
        if held:
            raise ValueError(f"Count {task.id} was raised by a short pick and is holding stock until it is counted")
    for task in tasks:
        for detail in task.details:
            detail.status = "CANCELLED"
        task.status = "CANCELLED"
    session.flush()
    return {"cancelled": ids, "message": f"{len(ids)} count{'' if len(ids) == 1 else 's'} cancelled"}
