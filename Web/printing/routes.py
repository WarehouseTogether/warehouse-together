"""API routes for printer configuration and print jobs."""

from datetime import datetime

from flask import Blueprint, current_app, jsonify, request
from flask_security import login_required, roles_required
from sqlalchemy import asc, desc, or_

from Web.database import db

from .auth import api_key_or_admin_required
from .models import PrintJob, Printer
from .notifications import _print_job_wait_condition, worker_poll_age

printing_bp = Blueprint("printing", __name__, url_prefix="/api/printing")


# ============================================================================
# PRINTERS
# ============================================================================


@printing_bp.route("/printers", methods=["GET"])
@login_required
def list_printers():
    """List configured printers available to signed-in users."""
    from Web.engine.printing.service import printer_query

    active_only = request.args.get("active_only", "true").lower() == "true"
    kind = (request.args.get("kind") or "").strip().lower()

    printers = printer_query(active=True if active_only else None, kind=kind).all()

    return jsonify({"printers": [p.to_dict() for p in printers]})


@printing_bp.route("/printers/<int:printer_id>", methods=["GET"])
@api_key_or_admin_required
def get_printer(printer_id):
    """Get printer details."""
    printer = Printer.query.get_or_404(printer_id)
    return jsonify(printer.to_dict())


@printing_bp.route("/printers", methods=["POST"])
@roles_required("admin")
def create_printer():
    """Create new printer configuration."""
    data = request.json

    if not data.get("code"):
        return jsonify({"error": "Printer code is required"}), 400
    if not data.get("name"):
        return jsonify({"error": "Printer name is required"}), 400
    if not data.get("kind"):
        return jsonify({"error": "Printer kind is required"}), 400
    if not data.get("connection_type"):
        return jsonify({"error": "Connection type is required"}), 400
    if not data.get("driver"):
        return jsonify({"error": "Driver is required"}), 400

    existing = Printer.query.filter_by(code=data["code"]).first()
    if existing:
        return jsonify({"error": f'Printer with code "{data["code"]}" already exists'}), 400

    try:
        printer = Printer(
            code=data["code"],
            name=data["name"],
            description=data.get("description"),
            kind=data["kind"],
            connection_type=data["connection_type"],
            host=data.get("host"),
            port=data.get("port"),
            queue_name=data.get("queue_name"),
            driver=data["driver"],
            dpi=data.get("dpi"),
            media_width_mm=data.get("media_width_mm"),
            media_height_mm=data.get("media_height_mm"),
            is_active=bool(data.get("is_active", True)),
            settings=data.get("settings", {}),
        )
        db.session.add(printer)
        db.session.commit()

        current_app.logger.info("Created printer %s (ID: %s)", printer.code, printer.id)

        return jsonify({"id": printer.id, "message": "Printer created successfully"}), 201

    except Exception as e:
        db.session.rollback()
        current_app.logger.error("Error creating printer: %s", e)
        return jsonify({"error": "Failed to create printer"}), 500


@printing_bp.route("/printers/<int:printer_id>", methods=["PUT"])
@roles_required("admin")
def update_printer(printer_id):
    """Update printer configuration."""
    printer = Printer.query.get_or_404(printer_id)
    data = request.json

    try:
        for field in [
            "name",
            "description",
            "kind",
            "connection_type",
            "host",
            "port",
            "queue_name",
            "driver",
            "dpi",
            "media_width_mm",
            "media_height_mm",
            "is_active",
            "settings",
        ]:
            if field in data:
                setattr(printer, field, data[field])

        db.session.commit()

        return jsonify({"success": True, "message": "Printer updated successfully"})

    except Exception as e:
        db.session.rollback()
        current_app.logger.error("Error updating printer %s: %s", printer_id, e)
        return jsonify({"error": "Failed to update printer"}), 500


@printing_bp.route("/printers/<int:printer_id>", methods=["DELETE"])
@roles_required("admin")
def delete_printer(printer_id):
    """Soft delete a printer (sets is_active to false)."""
    printer = Printer.query.get_or_404(printer_id)

    try:
        printer.is_active = False
        db.session.commit()

        return jsonify({"success": True, "message": "Printer deactivated successfully"})

    except Exception as e:
        db.session.rollback()
        current_app.logger.error("Error deleting printer %s: %s", printer_id, e)
        return jsonify({"error": "Failed to delete printer"}), 500


# ============================================================================
# PRINT JOBS
# ============================================================================


@printing_bp.route("/jobs", methods=["POST"])
@login_required
def create_print_job():
    """Queue a raw print job."""
    from Web.engine.printing.service import PrintingServiceError, create_print_job as enqueue_print_job

    data = request.json or {}

    if not data.get("printer_id"):
        return jsonify({"error": "Printer ID is required"}), 400

    try:
        job = enqueue_print_job(data)
        return jsonify({
            "id": job.id,
            "status": job.status,
            "message": "Print job queued successfully",
        }), 201
    except PrintingServiceError as exc:
        db.session.rollback()
        return jsonify({"error": exc.message}), 400 if exc.status_code == 422 else exc.status_code

    except Exception as e:
        db.session.rollback()
        current_app.logger.error("Error creating print job: %s", e)
        return jsonify({"error": "Failed to create print job"}), 500


@printing_bp.route("/jobs", methods=["GET"])
@api_key_or_admin_required
def list_print_jobs():
    """List recent print jobs."""
    limit = request.args.get("limit", 50, type=int)
    limit = max(1, min(limit, 200))
    status = request.args.get("status")
    printer_id = request.args.get("printer_id", type=int)
    wait_for_jobs = request.args.get("wait", "false").lower() == "true"
    wait_timeout = request.args.get("timeout", 30, type=float)
    wait_timeout = max(0.0, min(wait_timeout, 60.0))

    def build_query():
        query = PrintJob.query
        if status:
            query = query.filter_by(status=status)
        if printer_id:
            query = query.filter_by(printer_id=printer_id)
        if status == "queued":
            query = query.filter(
                or_(PrintJob.scheduled_at.is_(None), PrintJob.scheduled_at <= datetime.utcnow())
            )
        return query

    def order_query(query):
        if status == "queued":
            return query.order_by(desc(PrintJob.priority), asc(PrintJob.created_at), asc(PrintJob.id))
        return query.order_by(desc(PrintJob.created_at))

    query = build_query()
    jobs = order_query(query).limit(limit).all()

    if status == "queued" and request.args.get("worker_poll") == "1":
        worker_poll_age(record=True)

    # Optional long-wait for workers so they can wake quickly without tight polling.
    if wait_for_jobs and status == "queued" and not jobs:
        with _print_job_wait_condition:
            _print_job_wait_condition.wait(timeout=wait_timeout)
        jobs = order_query(build_query()).limit(limit).all()

    return jsonify({"jobs": [j.to_dict() for j in jobs]})


@printing_bp.route("/jobs/<int:job_id>", methods=["GET"])
@api_key_or_admin_required
def get_print_job(job_id):
    """Get print job details."""
    job = PrintJob.query.get_or_404(job_id)
    return jsonify(job.to_dict(include_raw_content=True))


@printing_bp.route("/jobs/<int:job_id>", methods=["PATCH"])
@api_key_or_admin_required
def update_print_job(job_id):
    """Update print job status."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "A JSON object is required"}), 400

    try:
        status = data.get("status")
        expected = data.get("expected_status")
        # Older workers omitted expected_status when reporting a send failure.
        if status == "failed" and expected is None:
            expected = "processing"
        if (expected, status) not in (("queued", "processing"), ("processing", "completed"),
                                      ("processing", "failed")):
            return jsonify({"error": "Invalid print job transition"}), 400
        job = PrintJob.query.filter_by(id=job_id).with_for_update().first()
        if job is None:
            return jsonify({"error": "Print job not found"}), 404
        if job.status != expected:
            db.session.rollback()
            return jsonify({"error": "Print job status changed", "current_status": job.status}), 409
        job.status = status
        if status == "processing":
            job.started_at = datetime.utcnow()
        else:
            job.completed_at = datetime.utcnow()
            job.error_message = str(data.get("error_message") or "")[:2000] if status == "failed" else None

        db.session.commit()
        job = PrintJob.query.filter(PrintJob.id == job_id).first()

        current_app.logger.info("Updated job %s status to '%s'", job_id, job.status)

        return jsonify({
            "success": True,
            "message": "Job updated successfully",
            "job": job.to_dict(),
        })

    except Exception as e:
        db.session.rollback()
        current_app.logger.error("Error updating job %s: %s", job_id, e)
        return jsonify({"error": "Failed to update job"}), 500


@printing_bp.route("/jobs/<int:job_id>/cancel", methods=["POST"])
@roles_required("admin")
def cancel_print_job(job_id):
    """Cancel a queued print job."""
    job = PrintJob.query.filter_by(id=job_id).with_for_update().first_or_404()

    if job.status != "queued":
        return jsonify({"error": f'Cannot cancel job with status "{job.status}"'}), 400

    try:
        job.status = "cancelled"
        db.session.commit()

        return jsonify({"success": True, "message": "Print job cancelled"})

    except Exception as e:
        db.session.rollback()
        current_app.logger.error("Error cancelling job %s: %s", job_id, e)
        return jsonify({"error": "Failed to cancel job"}), 500
