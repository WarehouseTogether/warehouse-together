"""Live admin views over warehouse records. Never expose job bytes or integration payloads."""

import logging
import os
from datetime import datetime, timedelta

import requests
from flask import Blueprint, current_app, jsonify, request
from flask_security import current_user
from sqlalchemy import or_, func, select, String

from Web.admin.security import protect_admin_blueprint
from Web.database import db
from Web.engine.inventory.integrity import integrity_report
from Web.engine.lifecycle.config import get_lifecycle_config
from Web.models import (
    AllocationQueue,
    APIRequest,
    Inspections,
    InventoryLots,
    InventoryTransactionLog as Log,
    Orders,
    OutboundShipmentLines as Shipment,
    QueueStatus,
    TaskHeader,
    WarehouseEvent,
    Waves,
    utc_now,
)
from Web.printing.models import PrintJob
from Web.printing.notifications import notify_print_job_waiters, worker_poll_age

operations_bp = Blueprint("operations", __name__, url_prefix="/gui/admin/operations")
protect_admin_blueprint(operations_bp)
PRINT_TIMEOUT = timedelta(minutes=10)


@operations_bp.get("/handset")
def handset():
    origin = current_app.config.get("HANDSET_INTERNAL_URL") or os.getenv(
        "HANDSET_INTERNAL_URL", f"http://127.0.0.1:{os.getenv('HANDSET_SERVER_PORT', '8081')}"
    )
    try:
        response = requests.get(origin.rstrip("/") + "/health", timeout=2, allow_redirects=False)
        if response.status_code == 200 and response.json().get("status") == "ok":
            return jsonify(available=True)
    except (requests.RequestException, ValueError, AttributeError):
        pass
    return jsonify(available=False)


@operations_bp.get("/overview")
def overview():
    now = utc_now()
    cutoff = now - timedelta(hours=1)
    config = get_lifecycle_config()
    orders = Orders.query.filter(~Orders.status.in_(config["order"]["terminal_statuses"]))
    tasks = TaskHeader.query.filter(~TaskHeader.status.in_(("COMPLETE", "CANCELLED")))
    queue = AllocationQueue.query.filter(AllocationQueue.orderline_id.isnot(None))
    ready = queue.filter(AllocationQueue.status == QueueStatus.UNPROCESSED)
    inspections = Inspections.query.filter(Inspections.status.in_(("PENDING", "IN_PROGRESS")))
    metrics = {
        "Open orders": orders.count(),
        "Active waves": Waves.query.filter(~Waves.status.in_(config["wave"]["terminal_statuses"])).count(),
        "Open tasks": tasks.count(),
        "Awaiting allocation": ready.count(),
        "Short of stock": queue.filter(AllocationQueue.status == QueueStatus.FAILED).count(),
        "Open inspections": inspections.count(),
    }
    alerts = []

    def watch(query, title, page, field):
        rows = query.with_entities(field).order_by(field).limit(11).all()
        if rows:
            alerts.append(dict(title=title, page=page, ids=[str(r[0]) for r in rows[:10]], more=len(rows) > 10))

    watch(orders.filter(Orders.ship_by_date < now), "Past ship-by time", "order_headers", Orders.id)
    watch(
        tasks.filter(TaskHeader.status == "IN_PROGRESS", TaskHeader.creation_date < cutoff),
        "In progress · created over 1h ago",
        None,
        TaskHeader.id,
    )
    watch(inspections.filter(Inspections.created_at < cutoff), "Inspection open over 1h", "qc_queue", Inspections.id)
    watch(
        ready.filter(AllocationQueue.created_at < cutoff),
        "Pending allocation over 1h",
        "allocation_queue",
        AllocationQueue.id,
    )
    watch(
        queue.filter(AllocationQueue.status == QueueStatus.ERROR),
        "Allocation errors",
        "allocation_queue",
        AllocationQueue.id,
    )
    watch(
        queue.filter(
            AllocationQueue.status == QueueStatus.PROCESSING,
            func.coalesce(AllocationQueue.last_attempt_at, AllocationQueue.created_at) < now - timedelta(minutes=30),
        ),
        "Allocation processing over 30m",
        "allocation_queue",
        AllocationQueue.id,
    )

    stale = datetime.utcnow() - PRINT_TIMEOUT
    jobs = (
        PrintJob.query.with_entities(PrintJob.id, PrintJob.printer_id, PrintJob.status, PrintJob.copies)
        .filter(
            or_(
                PrintJob.status == "failed",
                (PrintJob.status == "processing") & (func.coalesce(PrintJob.started_at, PrintJob.created_at) < stale),
                (PrintJob.status == "queued") & (func.coalesce(PrintJob.scheduled_at, PrintJob.created_at) < stale),
            )
        )
        .order_by(PrintJob.created_at, PrintJob.id)
        .limit(51)
        .all()
    )
    return jsonify(
        worker_age=worker_poll_age(),
        metrics=metrics,
        alerts=alerts,
        checked=now.isoformat(),
        more_prints=len(jobs) > 50,
        prints=[dict(id=str(j.id), printer=j.printer_id, status=j.status, copies=j.copies) for j in jobs[:50]],
    )


@operations_bp.after_app_request
def log_integration_failure(response):
    # Use the route template only. Paths, query strings, headers and bodies can contain customer data.
    if (
        response.status_code >= 400
        and request.path.startswith("/api/")
        and request.headers.get(current_app.config.get("API_KEY_HEADER_NAME", "X-API-Key"))
    ):
        logging.getLogger("web.integration").warning(
            "API key request failed",
            extra={
                "route_template": request.url_rule.rule if request.url_rule else "Unmatched route",
                "http_status": response.status_code,
            },
        )
    return response


@operations_bp.get("/integrations")
def integrations():
    from Web.api.logs import get_log_entries

    failures = [
        dict(route=row["route_template"], code=row["http_status"], at=row["timestamp"])
        for row in get_log_entries("web", level="WARNING", search="API key request failed", limit=25)
        if row.get("logger") == "web.integration"
        and row.get("route_template")
        and row.get("http_status")
        and row.get("timestamp")
    ]
    cutoff = utc_now() - timedelta(hours=24)
    commands = (
        db.session.query(APIRequest.operation, APIRequest.status_code, func.count(), func.max(APIRequest.created_at))
        .filter(APIRequest.created_at >= cutoff)
        .group_by(APIRequest.operation, APIRequest.status_code)
        .order_by(func.max(APIRequest.created_at).desc())
        .limit(100)
    )
    events = (
        db.session.query(WarehouseEvent.event_type, func.count(), func.max(WarehouseEvent.occurred_at))
        .filter(WarehouseEvent.occurred_at >= cutoff)
        .group_by(WarehouseEvent.event_type)
        .order_by(func.max(WarehouseEvent.occurred_at).desc())
        .limit(100)
    )
    return jsonify(
        failures=failures,
        commands=[
            dict(name=name, code=code, count=count, last=last.isoformat()) for name, code, count, last in commands
        ],
        events=[dict(name=name, count=count, last=last.isoformat()) for name, count, last in events],
    )


@operations_bp.get("/integrity")
def integrity():
    return jsonify(integrity_report())


@operations_bp.get("/trace")
def trace():
    value = request.args.get("value", "").strip()
    kind = request.args.get("kind")
    if not value or len(value) > 255:
        return jsonify(error="Supply a reference up to 255 characters."), 400
    shipment_fields = {
        "inventory": Shipment.source_inventory_id_snapshot,
        "receipt": Shipment.receipt_id_snapshot,
        "lot": Shipment.lot_code_snapshot,
        "product": Shipment.product_id_snapshot,
        "shipment": Shipment.outbound_shipment_id,
        "order": Shipment.order_id_snapshot,
    }
    fields = {
        "receipt": [Log.from_receipt_id, Log.to_receipt_id],
        "container": [Log.from_container_id, Log.to_container_id],
        "product": [Log.from_product_id, Log.to_product_id],
        "request": [Log.request_id],
    }
    shipment_match = None
    if kind == "serial":
        match = func.upper(Log.serial_number) == func.upper(value)
        shipment_match = func.upper(Shipment.serial_number_snapshot) == func.upper(value)
    elif kind in ("shipment", "order"):
        shipment_match = shipment_fields[kind] == value
        match = Log.inventory_id.in_(select(Shipment.source_inventory_id_snapshot).where(shipment_match))
    elif kind in fields:
        match = or_(*(column == value for column in fields[kind]))
    elif kind in ("transaction", "inventory") and value.isascii() and value.isdigit() and int(value) < 2**63:
        match = (Log.transaction_id if kind == "transaction" else Log.inventory_id) == int(value)
    elif kind == "lot":
        lots = select(InventoryLots.id.cast(String)).where(InventoryLots.lot_code == value)
        match = or_(Log.old_row["lot_id"].astext.in_(lots), Log.new_row["lot_id"].astext.in_(lots))
    else:
        return jsonify(error="Invalid reference type or numeric ID."), 400
    if kind == "container":
        shipment_match = or_(
            Shipment.source_container_id_snapshot == value, Shipment.root_container_id_snapshot == value
        )
    elif kind in shipment_fields:
        shipment_match = shipment_fields[kind] == (int(value) if kind == "inventory" else value)
    shipments = []
    if shipment_match is not None:
        shipments = (
            db.session.query(
                Shipment.outbound_shipment_id,
                Shipment.order_id_snapshot,
                Shipment.owner_id_snapshot,
                Shipment.product_id_snapshot,
                Shipment.quantity,
                Shipment.status,
                Shipment.lot_code_snapshot,
                Shipment.serial_number_snapshot,
            )
            .filter(shipment_match)
            .order_by(Shipment.created_at.desc(), Shipment.id.desc())
            .limit(101)
            .all()
        )
    rows = (
        db.session.query(
            Log.changed_at,
            Log.transaction_id,
            Log.inventory_id,
            Log.change_type,
            Log.event_type,
            Log.from_location_id,
            Log.to_location_id,
            Log.from_quantity,
            Log.to_quantity,
            Log.from_product_id,
            Log.to_product_id,
            Log.from_container_id,
            Log.to_container_id,
            Log.serial_number,
            Log.changed_by_username,
            Log.from_receipt_id,
            Log.to_receipt_id,
        )
        .filter(match)
        .order_by(Log.changed_at.desc(), Log.id.desc())
        .limit(101)
        .all()
    )
    return jsonify(
        shipments=[dict(s._mapping) for s in shipments[:100]],
        more_shipments=len(shipments) > 100,
        more=len(rows) > 100,
        rows=[
            dict(
                row._mapping,
                changed_at=row.changed_at.isoformat(),
                transaction_id=str(row.transaction_id),
                inventory_id=str(row.inventory_id),
            )
            for row in rows[:100]
        ],
    )


@operations_bp.post("/prints/<int:job_id>")
def resolve_print(job_id):
    data = request.get_json(silent=True)
    if (
        not isinstance(data, dict)
        or data.get("action") not in ("printed", "replace")
        or data.get("checked") is not True
    ):
        return jsonify(error="Confirm physical output and worker state first."), 400
    job = PrintJob.query.filter_by(id=job_id).with_for_update().first_or_404()
    stalled = job.status == "processing" and (job.started_at or job.created_at) < datetime.utcnow() - PRINT_TIMEOUT
    if job.status != data.get("status") or not (stalled or job.status == "failed"):
        return jsonify(error="Job changed or is still active. Refresh before continuing."), 409
    action = data["action"]
    actor = str(current_user.id)
    resolution = dict(action=action, by=actor, at=utc_now().isoformat(), previous=job.status)
    if action == "replace":
        if not job.raw_content or not job.printer or not job.printer.is_active:
            return jsonify(error="Cannot resend without saved print data and an active printer."), 409
        replacement = PrintJob(
            job_type="raw",
            printer_id=job.printer_id,
            raw_content=job.raw_content,
            raw_content_size=len(job.raw_content),
            content_type=job.content_type,
            copies=job.copies,
            priority=job.priority,
            requested_by=actor,
            job_metadata={"replacement_for": str(job.id)},
        )
        db.session.add(replacement)
        db.session.flush()
        resolution["replacement"] = str(replacement.id)
        job.status = "cancelled"
    else:
        job.status = "completed"
    job.job_metadata = {**(job.job_metadata or {}), "resolution": resolution}
    job.completed_at = datetime.utcnow()
    db.session.commit()
    if action == "replace":
        notify_print_job_waiters()
    return jsonify(resolution)
