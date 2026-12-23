"""Read-only stock checks. Return one bounded sample per rule, with the full count."""

from sqlalchemy import func, select

from Web.database import db
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES
from Web.engine.orders.demand import orderline_demand
from Web.models import Allocations, ConditionCode, Inspections, Inventory, TaskDetail, TaskHeader


def integrity_report(limit=25):
    active = Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES)
    units = func.sum(Allocations.quantity)
    locations = func.count(func.distinct(Inventory.location_id))
    planned = func.sum(TaskDetail.planned_quantity)
    demand = orderline_demand().subquery().c
    coverage = demand.allocated_quantity + demand.shipped_quantity
    checks = {
        "Stock reserved above on-hand": select(Inventory.id, units, Inventory.quantity)
        .join(Allocations, Allocations.inventory_id == Inventory.id)
        .where(active)
        .group_by(Inventory.id, Inventory.quantity)
        .having(units > Inventory.quantity),
        "Order line shipped and reserved above demand": select(demand.id, coverage, demand.fulfilment_quantity).where(
            coverage > demand.fulfilment_quantity
        ),
        "Container in multiple locations": select(Inventory.container_id, locations, 1)
        .where(Inventory.container_id.isnot(None), Inventory.quantity > 0)
        .group_by(Inventory.container_id)
        .having(locations > 1),
        "Serial stock with invalid quantity": select(Inventory.id, Inventory.quantity, 1).where(
            Inventory.serial_number.isnot(None), Inventory.quantity != 1
        ),
        "Open task quantity above allocation": select(Allocations.id, planned, Allocations.quantity)
        .join(TaskDetail, TaskDetail.allocation_id == Allocations.id)
        .join(TaskHeader, TaskDetail.task_header_id == TaskHeader.id)
        .where(
            Allocations.status == "ALLOCATED",
            TaskHeader.status.notin_(("CANCELLED", "COMPLETE")),
            TaskDetail.status.notin_(("COMPLETE", "SHORT", "CANCELLED")),
        )
        .group_by(Allocations.id, Allocations.quantity)
        .having(planned > Allocations.quantity),
        "Open pick linked to a released allocation": select(TaskDetail.id, TaskDetail.planned_quantity, 0)
        .join(TaskHeader, TaskDetail.task_header_id == TaskHeader.id)
        .join(Allocations, TaskDetail.allocation_id == Allocations.id)
        .where(
            TaskHeader.task_type.in_(("PICK", "MULTI_PICK")),
            TaskHeader.status.notin_(("CANCELLED", "COMPLETE")),
            TaskDetail.status.notin_(("COMPLETE", "CANCELLED", "SHORT")),
            ~active,
        ),
        "Open inspection on allocatable stock": select(Inspections.id, Inventory.quantity, 0)
        .join(Inventory, Inventory.id == Inspections.inventory_id)
        .join(ConditionCode, ConditionCode.code == Inventory.condition_code)
        .where(
            Inspections.status.in_(("PENDING", "IN_PROGRESS")),
            Inventory.quantity > 0,
            ConditionCode.allocatable.is_(True),
        ),
    }
    results = []
    for rule, query in checks.items():
        rows = db.session.execute(
            query.add_columns(func.count().over()).order_by(query.selected_columns[0]).limit(limit)
        ).all()
        results.append(
            dict(
                rule=rule,
                count=rows[0][3] if rows else 0,
                examples=[
                    dict(id=str(key), actual=str(actual), expected=str(expected)) for key, actual, expected, _ in rows
                ],
            )
        )
    return results
