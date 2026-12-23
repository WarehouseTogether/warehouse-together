"""Page operations for the printing admin pages."""

from __future__ import annotations

from typing import Any, Dict, Mapping

from Web.database import db


def _job_id(params: Mapping[str, Any]) -> int:
    value = params.get("job_id", params.get("id"))
    try:
        job_id = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("A print job is required") from None
    if job_id < 1:
        raise ValueError("A print job is required")
    return job_id


def reprint_job(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Queue the stored content of a finished job again on the same printer.

    Uses the same printer checks and queueing function as ``POST /api/printing/jobs``,
    so the print worker picks the copy up like any other raw job.
    """
    from Web.engine.printing.service import (
        PrintingServiceError,
        queue_raw_print_job,
        resolve_printer,
        resolve_request_identity,
    )
    from Web.printing.models import PrintJob

    job = db.session.get(PrintJob, _job_id(params))
    if job is None:
        raise ValueError("Print job not found")
    if job.status in ("queued", "processing"):
        raise ValueError(f'Print job #{job.id} is still {job.status}; wait for it to finish before reprinting')
    if not job.raw_content:
        raise ValueError(f"Print job #{job.id} has no stored print content")
    if job.printer_id is None:
        raise ValueError(f"Print job #{job.id} has no printer")
    try:
        printer = resolve_printer(printer_id=job.printer_id, required_kind=None)
        metadata = dict(job.job_metadata or {})
        metadata["reprint_of"] = job.id
        new_job = queue_raw_print_job(
            printer,
            bytes(job.raw_content),
            content_type=job.content_type or "application/zpl",
            copies=job.copies or 1,
            priority=job.priority or 0,
            requested_by=resolve_request_identity(),
            metadata=metadata,
        )
    except PrintingServiceError as exc:
        db.session.rollback()
        raise ValueError(exc.message) from None
    return {"id": new_job.id, "reprint_of": job.id, "status": new_job.status}


OPERATIONS = {
    "printing.reprint_job": reprint_job,
}
