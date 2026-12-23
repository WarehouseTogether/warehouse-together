from __future__ import annotations

"""Flask blueprint exposing a minimal REST API for the SimpleScheduler.

This mirrors just enough of APScheduler's HTTP API so that the existing
admin UI in the Web app continues to work unchanged.
"""

from flask import Blueprint, jsonify, request
import hmac
from typing import Any, Dict
from pathlib import Path
from datetime import datetime

from .simple_scheduler import SimpleScheduler
from .models import upsert_job_from_payload, delete_job as db_delete_job, set_job_paused, update_job_fields, rename_job_row
from .config import get_api_key
from .settings_manager import replace_setting_definition


def create_api_blueprint(scheduler: SimpleScheduler) -> Blueprint:
    """Return a Blueprint exposing /scheduler endpoints for *scheduler*."""

    bp = Blueprint("scheduler_api", __name__, url_prefix="/scheduler")

    @bp.before_request
    def _require_scheduler_api_key():
        if request.endpoint == "scheduler_api.health":
            return None

        expected_key = get_api_key()
        if not expected_key:
            return jsonify({"message": "Scheduler API key is not configured"}), 503

        provided_key = (
            request.headers.get("X-Scheduler-API-Key")
            or request.headers.get("X-API-Key")
        )
        if not provided_key or not hmac.compare_digest(provided_key, expected_key):
            return jsonify({"message": "Scheduler API key required"}), 401

    # ------------------------------------------------------------------
    # Helper – serialise a Job instance to a JSON-safe dict
    # ------------------------------------------------------------------

    def _job_to_dict(job):  # type: ignore[valid-type]
        started = job.started_at
        now = datetime.utcnow()
        return {
            "id": job.id,
            "func_ref": job.func_ref,
            "trigger": job.trigger,
            "seconds": job.seconds,
            "paused": job.paused,
            "last_success": job.last_success.isoformat() + "Z" if job.last_success else None,
            "running": job.running,
            "running_seconds": int((now - started).total_seconds()) if started else 0,
            "overdue": bool(not job.running and not job.paused and job.next_run_time
                            and (now - job.next_run_time).total_seconds() > 60),
            "history": job.history,
            "history_available": scheduler.history_available,
            "consecutive_failures": job.consecutive_failures,
            "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None,
            "func": job.func_ref,  # for backwards-compat with UI
        }

    # ------------------------------------------------------------------
    # Collection routes – list & create jobs
    # ------------------------------------------------------------------

    @bp.route("/health", methods=["GET"])
    def health():
        if not scheduler.running:
            return jsonify({"status": "stopped"}), 503
        jobs = scheduler.get_jobs()
        return jsonify({
            "status": "ok",
            "jobs": len(jobs),
            "active_jobs": len([job for job in jobs if not job.paused]),
        })

    @bp.route("/jobs", methods=["GET"])
    def list_jobs():
        jobs = [_job_to_dict(j) for j in scheduler.get_jobs()]
        return jsonify(jobs)

    @bp.route("/task-registry", methods=["GET"])
    def get_task_registry():
        """Return the registry of available @scheduled_task functions."""
        from .decorators import job_registry
        return jsonify(job_registry)

    @bp.route("/task-registry/discover", methods=["POST"])
    def discover_task_registry():
        """Rebuild task registry by re-discovering scheduler task modules."""
        try:
            from .decorators import job_registry
            from .discovery import discover_tasks

            tasks_pkg_dir = Path(__file__).resolve().parent / "tasks"
            discover_tasks(tasks_pkg_dir, "Scheduler.tasks", force_refresh=True)

            return jsonify({
                "message": f"Task library synchronized ({len(job_registry)} tasks discovered).",
                "task_count": len(job_registry),
                "task_registry": job_registry,
            })
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500

    @bp.route("/jobs", methods=["POST"])
    def add_job():
        data: Dict[str, Any] = request.get_json(force=True)
        try:
            scheduler.add_job(
                id=data["id"],
                func=data["func"],
                trigger=data.get("trigger", "interval"),
                seconds=data.get("seconds"),
                args=data.get("args", []),
                kwargs=data.get("kwargs", {}),
                replace_existing=data.get("replace_existing", False),
            )
            # Persist/overwrite row in DB so jobs survive restarts
            upsert_job_from_payload(data)
            return jsonify({"message": "job added"}), 201
        except Exception as exc:  # pylint: disable=broad-except
            return jsonify({"message": str(exc)}), 400

    # ------------------------------------------------------------------
    # Single job info & updates
    # ------------------------------------------------------------------

    @bp.route("/jobs/<job_id>", methods=["GET"])
    def get_job(job_id):
        try:
            job = next((j for j in scheduler.get_jobs() if j.id == job_id), None)
            if not job:
                return jsonify({"message": "job not found"}), 404
            return jsonify(_job_to_dict(job))
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500

    @bp.route("/jobs/<job_id>", methods=["PATCH"])
    def update_job(job_id):
        try:
            data: Dict[str, Any] = request.get_json(force=True)
            seconds = data.get("seconds")
            trigger = data.get("trigger")
            job = scheduler.update_job(job_id, seconds=seconds, trigger=trigger)
            # Persist changes
            update_job_fields(job_id, trigger=job.trigger, seconds=job.seconds)
            return jsonify(_job_to_dict(job))
        except KeyError:
            return jsonify({"message": "job not found"}), 404
        except Exception as exc:
            return jsonify({"message": str(exc)}), 400

    @bp.route("/jobs/<job_id>/rename", methods=["POST"])
    def rename_job(job_id):
        try:
            data: Dict[str, Any] = request.get_json(force=True)
            new_id = data["new_id"]
            replace_existing = bool(data.get("replace_existing", False))
            job = scheduler.rename_job(job_id, new_id, replace_existing=replace_existing)
            # Persist PK change
            rename_job_row(job_id, new_id, replace_existing=replace_existing)
            return jsonify(_job_to_dict(job))
        except KeyError:
            return jsonify({"message": "job not found"}), 404
        except Exception as exc:
            return jsonify({"message": str(exc)}), 400

    # ------------------------------------------------------------------
    # Per-job action routes
    # ------------------------------------------------------------------

    @bp.route("/jobs/<job_id>/run", methods=["POST"])
    def run_job(job_id):
        try:
            scheduler.run_job(job_id)
            return jsonify({"message": "job triggered"})
        except KeyError:
            return jsonify({"message": f"Job '{job_id}' not found in memory"}), 404
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500

    @bp.route("/jobs/<job_id>/pause", methods=["POST"])
    def pause_job(job_id):
        try:
            scheduler.pause_job(job_id)
            set_job_paused(job_id, True)
            return jsonify({"message": "job paused"})
        except KeyError:
            return jsonify({"message": f"Job '{job_id}' not found in memory"}), 404
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500

    @bp.route("/jobs/<job_id>/resume", methods=["POST"])
    def resume_job(job_id):
        try:
            scheduler.resume_job(job_id)
            set_job_paused(job_id, False)
            return jsonify({"message": "job resumed"})
        except KeyError:
            return jsonify({"message": f"Job '{job_id}' not found in memory"}), 404
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500

    @bp.route("/jobs/<job_id>", methods=["DELETE"])
    def delete_job(job_id):
        try:
            scheduler.remove_job(job_id)
            db_delete_job(job_id)
            return jsonify({"message": "job deleted"})
        except Exception as exc:
            return jsonify({"message": str(exc)}), 404

    # ------------------------------------------------------------------
    # Settings routes - manage job configuration
    # ------------------------------------------------------------------
    
    @bp.route("/jobs/<job_id>/settings", methods=["GET"])
    def get_job_settings(job_id):
        """Get settings for a specific scheduler job."""
        try:
            from .models import ScheduledJob
            
            # First check if the job exists in the scheduler memory
            job_in_memory = next((j for j in scheduler.get_jobs() if j.id == job_id), None)
            
            # Then look for settings in the database
            job_in_db = ScheduledJob.query.filter_by(id=job_id).first()
            
            if not job_in_db:
                if job_in_memory:
                    # Job exists in memory but not DB yet, return empty settings
                    return jsonify({})
                return jsonify({"message": "Job not found"}), 404
            
            return jsonify(job_in_db.settings or {})
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500

    @bp.route("/jobs/<job_id>/settings", methods=["POST"])
    def update_job_settings(job_id):
        """Update settings for a specific scheduler job."""
        try:
            from .models import ScheduledJob
            from Web.database import db
            
            job = ScheduledJob.query.filter_by(id=job_id).first()
            if not job:
                return jsonify({"message": "Job not found"}), 404
            
            settings_data = request.get_json(force=True)
            if not isinstance(settings_data, dict):
                return jsonify({"message": "Settings must be a JSON object"}), 400
            job.settings = settings_data
            db.session.commit()
            
            return jsonify({"message": "Settings updated successfully"})
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500
    
    @bp.route("/jobs/<job_id>/settings", methods=["PUT"])
    def create_job_setting(job_id):
        """Create a new setting for a scheduler job."""
        try:
            from .models import ScheduledJob
            from Web.database import db
            
            job = ScheduledJob.query.filter_by(id=job_id).first()
            if not job:
                return jsonify({"message": "Job not found"}), 404
            
            data = request.get_json(force=True)
            setting_name = data.get("name")
            setting_type = data.get("type", "String")
            default_value = data.get("default_value")
            description = data.get("description", "")
            
            if not setting_name:
                return jsonify({"message": "Setting name is required"}), 400
            
            # Create the setting structure
            new_setting = {
                "default": default_value,
                "value": default_value,
                "type": setting_type,
                "description": description
            }
            job.settings = replace_setting_definition(job.settings, setting_name, new_setting)
            
            db.session.commit()
            
            return jsonify({
                "message": "Setting created successfully",
                "setting": new_setting
            }), 201
            
        except Exception as exc:
            return jsonify({"message": str(exc)}), 500

    return bp 
