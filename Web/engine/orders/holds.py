"""Put an order on hold, and take it off again. Callers own the commit.

A held order is left out of waves and allocation, its unstarted picking is
paused, and it cannot be put on a shipment or dispatched. Picking already under
way may finish: stopping a picker mid-tote would leave stock in limbo.
"""

from sqlalchemy import func, select

from Web.database import db
from Web.models import Orderlines, Orders, TaskDetail, TaskHeader, Waves, utc_now

FINISHED_DETAILS = ("COMPLETE", "CANCELLED", "SHORT")


def held_only_task_ids(session, *, wave_ids):
    """Pick tasks in these waves whose remaining work is all for held orders."""
    rows = session.execute(
        select(TaskDetail.task_header_id)
        .join(TaskHeader, TaskHeader.id == TaskDetail.task_header_id)
        .join(Orderlines, Orderlines.id == TaskDetail.orderline_id)
        .join(Orders, Orders.id == Orderlines.order_id)
        .where(TaskHeader.wave_id.in_(list(wave_ids)), TaskHeader.task_type == "PICK",
               TaskDetail.status.notin_(FINISHED_DETAILS))
        .group_by(TaskDetail.task_header_id)
        .having(func.count() == func.count(Orders.held_at))
    )
    return {row[0] for row in rows}


def _wave_tasks(order_id):
    """The order's released-wave pick tasks that nobody has started, locked."""
    ids = [row[0] for row in db.session.execute(
        select(TaskHeader.id).distinct()
        .join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
        .join(Orderlines, Orderlines.id == TaskDetail.orderline_id)
        .join(Waves, Waves.id == TaskHeader.wave_id)
        .where(Orderlines.order_id == order_id, TaskHeader.task_type == "PICK",
               Waves.released_at.isnot(None), Waves.cancelled_at.is_(None))
    )]
    return (
        TaskHeader.query.filter(TaskHeader.id.in_(ids)).order_by(TaskHeader.id).with_for_update().populate_existing().all()
        if ids else []
    )


def hold_order(order_id, reason, held_by=None):
    from .documents import OrderConflict, get_order

    reason = str(reason or "").strip()
    if not reason:
        raise ValueError("Say why the order is on hold")
    order = get_order(order_id)
    if order.cancelled_at is not None or str(order.status or "").upper() in ("CANCELLED", "SHIPPED"):
        raise OrderConflict(f"Order {order.id} is already {str(order.status).lower()}")
    order.held_at = order.held_at or utc_now()
    order.held_by = held_by
    order.hold_reason = reason
    db.session.flush()
    tasks = _wave_tasks(order_id)
    held = held_only_task_ids(db.session, wave_ids={task.wave_id for task in tasks}) if tasks else set()
    paused = started = 0
    for task in tasks:
        status = str(task.status or "").upper().replace(" ", "_")
        if status == "RELEASED" and task.id in held:
            task.status = "PLANNED"
            paused += 1
        elif status in ("RELEASED", "ASSIGNED", "IN_PROGRESS"):
            started += 1
    db.session.flush()
    message = f"Order {order.id} is on hold."
    if started:
        message += " Picking that has started, or is shared with other orders, will carry on, but this order cannot ship."
    return {"order_id": order.id, "held_at": order.held_at.isoformat(), "reason": reason, "paused_tasks": paused,
            "tasks_carrying_on": started, "message": message}


def release_order(order_id):
    from .documents import get_order

    order = get_order(order_id)
    order.held_at = order.held_by = order.hold_reason = None
    db.session.flush()
    tasks = _wave_tasks(order_id)
    held = held_only_task_ids(db.session, wave_ids={task.wave_id for task in tasks}) if tasks else set()
    resumed = 0
    for task in tasks:
        if task.status == "PLANNED" and task.id not in held:
            task.status = "RELEASED"
            for detail in task.details:
                if detail.status == "PLANNED":
                    detail.status = "RELEASED"
            resumed += 1
    db.session.flush()
    return {"order_id": order.id, "resumed_tasks": resumed, "message": f"Order {order.id} is off hold."}
