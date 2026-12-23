"""Optional jobs. Installing the code does not enable scheduled writes."""

from Scheduler.decorators import scheduled_task


@scheduled_task(
    name="Inventory integrity",
    description="Count stock anomalies without changing inventory. See Operations for examples.",
)
def inventory_integrity():
    from Web.engine.inventory.integrity import integrity_report

    return {"issues": sum(check["count"] for check in integrity_report(limit=1))}


@scheduled_task(
    name="Reconcile warehouse lifecycle", description="Recalculate non-terminal order and wave statuses in batches."
)
def reconcile_lifecycle():
    from Web.engine.lifecycle.service import reconcile_active

    return reconcile_active()
