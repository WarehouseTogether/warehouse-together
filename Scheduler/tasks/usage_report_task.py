"""Send the weekly usage report. See docs/operations/usage-reports.md."""

from Scheduler.decorators import scheduled_task


@scheduled_task(
    name="Usage Report",
    description=(
        "Sends the weekly usage report when it is due. Checks every hour. "
        "Turn it off at Admin → Global Settings → Usage reports, not here."
    ),
)
def usage_report(config):
    from Web.database import db
    from Web.services import usage_reports

    try:
        result = usage_reports.send_if_due()
    finally:
        db.session.remove()
    return {"success": True, **result}
