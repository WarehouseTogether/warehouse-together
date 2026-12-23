import sys
from pathlib import Path
from flask import request, current_app, jsonify
from flask_security import roles_required
from typing import Optional as TypingOptional
import requests
import os

# Add repo root to sys.path to ensure Scheduler is importable
REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Assuming scheduler_bp is created in Web/scheduler_ui/__init__.py
from . import scheduler_bp 

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _relay(method: str, path: str, json_data: TypingOptional[dict] = None):
    # Build scheduler daemon URL from environment variables
    scheduler_port = os.getenv('SCHEDULER_DAEMON_PORT', '5001')
    base = current_app.config.get("SCHEDULER_DAEMON_URL", f"http://localhost:{scheduler_port}/scheduler")
    
    # URL encode the path to handle spaces and special characters
    from urllib.parse import quote
    # We only want to quote the variable parts, not the slashes. 
    # quote(path, safe='/') is perfect for this.
    encoded_path = quote(path, safe='/')
    
    if base.endswith('/') and encoded_path.startswith('/'):
        url = base + encoded_path[1:]
    else:
        url = base + encoded_path
        
    # Ensure POST/PATCH/PUT have a body to avoid 400 errors from some servers
    if method in ["POST", "PATCH", "PUT"] and json_data is None:
        json_data = {}
        
    current_app.logger.debug(f"Relaying {method} to {url}")
    
    headers = {}
    scheduler_api_key = os.getenv("SCHEDULER_API_KEY")
    if scheduler_api_key:
        headers["X-API-Key"] = scheduler_api_key

    try:
        resp = requests.request(method, url, json=json_data, headers=headers, timeout=5)
    except Exception as e:
        current_app.logger.error(f"Connection error to scheduler daemon at {url}: {e}")
        raise RuntimeError(f"Could not connect to scheduler daemon: {e}")

    if resp.status_code >= 400:
        try:
            error_details = resp.json().get("message", resp.text)
        except requests.exceptions.JSONDecodeError:
            error_details = resp.text
        current_app.logger.error(f"Daemon API error {resp.status_code} at {url}: {error_details}")
        raise RuntimeError(f"Daemon API error {resp.status_code}: {error_details}")
    return resp


def _sync_library_impl():
    """Sync scheduler task registry and initialize discovered task settings."""
    try:
        synced_task_count = None

        # First refresh daemon task registry so New Job options reflect current files.
        sync_resp = _relay("POST", "/task-registry/discover")
        sync_payload = sync_resp.json() if sync_resp.content else {}
        if isinstance(sync_payload, dict):
            synced_task_count = sync_payload.get("task_count")

        # Import discovery functions
        from Scheduler.discovery import discover_task_settings, reconcile_job_settings
        
        # Get the tasks directory from repo root
        scheduler_root = REPO_ROOT / "Scheduler" / "tasks"
        
        # Discover settings in task files
        discovered_settings = discover_task_settings(scheduler_root)
        
        # Get current jobs from scheduler
        resp = _relay("GET", "/jobs")
        current_jobs = {job['id']: job for job in resp.json()}
        
        settings_initialized = 0
        settings_updated = 0
        settings_added = 0
        settings_refreshed = 0
        settings_removed = 0
        
        for job_id, job_data in current_jobs.items():
            func_ref = job_data.get("func_ref", "")
            module_ref = func_ref.split(":", 1)[0]

            if not module_ref.startswith("Scheduler.tasks."):
                continue

            task_file = module_ref.removeprefix("Scheduler.tasks.").replace(".", "/") + ".py"
            discovered_for_job = discovered_settings.get(task_file, {})

            try:
                try:
                    resp = _relay("GET", f"/jobs/{job_id}/settings")
                    existing_settings = resp.json()
                except Exception:
                    existing_settings = {}

                final_settings, summary = reconcile_job_settings(existing_settings, discovered_for_job)

                if summary["changed"]:
                    _relay("POST", f"/jobs/{job_id}/settings", json_data=final_settings)
                    settings_added += summary["added"]
                    settings_refreshed += summary["updated"]
                    settings_removed += summary["removed"]

                    if not existing_settings and final_settings:
                        settings_initialized += 1
                    else:
                        settings_updated += 1

            except Exception as exc:
                current_app.logger.warning(f"Error reconciling settings for job '{job_id}': {exc}")
        
        if synced_task_count is not None:
            message = (
                f"Library sync complete ({synced_task_count} tasks found). "
                f"Settings sync complete: {settings_initialized} jobs initialized, "
                f"{settings_updated} jobs reconciled, {settings_added} settings added, "
                f"{settings_refreshed} settings refreshed, {settings_removed} settings removed."
            )
        else:
            message = (
                f"Library sync complete. Settings sync complete: {settings_initialized} jobs initialized, "
                f"{settings_updated} jobs reconciled, {settings_added} settings added, "
                f"{settings_refreshed} settings refreshed, {settings_removed} settings removed."
            )
        return jsonify({"message": message})
            
    except Exception as exc:
        # Return the actual error message instead of a generic 500
        error_msg = str(exc)
        status_code = 500
        if "Daemon API error" in error_msg:
            status_code = 502
        return jsonify({"message": error_msg}), status_code


@scheduler_bp.route("/discover-settings")
@roles_required("admin")
def discover_settings():
    """Backward-compatible route for syncing scheduler library/settings."""
    return _sync_library_impl()


@scheduler_bp.route("/sync-library", methods=["POST"])
@roles_required("admin")
def sync_library():
    """Sync scheduler task library and settings for admin UI."""
    return _sync_library_impl()


# ---------------------------------------------------------------------------
# API Proxy Routes for React GUI
# ---------------------------------------------------------------------------

def _api_relay(method: str, path: str, json_data: TypingOptional[dict] = None):
    """Helper for API routes to catch relay errors and return them cleanly."""
    try:
        resp = _relay(method, path, json_data)
        return jsonify(resp.json()), resp.status_code
    except RuntimeError as e:
        # The RuntimeError message from _relay contains the daemon's error or a connection error
        return jsonify({"message": str(e)}), 502 # Bad Gateway
    except Exception as e:
        current_app.logger.exception(f"Unexpected error in API relay for {path}")
        return jsonify({"message": f"Internal proxy error: {str(e)}"}), 500

@scheduler_bp.route("/jobs", methods=["GET"])
@roles_required("admin")
def api_list_jobs():
    return _api_relay("GET", "/jobs")

@scheduler_bp.route("/task-registry", methods=["GET"])
@roles_required("admin")
def api_get_task_registry():
    return _api_relay("GET", "/task-registry")

@scheduler_bp.route("/task-registry/discover", methods=["POST"])
@roles_required("admin")
def api_discover_task_registry():
    return _api_relay("POST", "/task-registry/discover")

@scheduler_bp.route("/jobs", methods=["POST"])
@roles_required("admin")
def api_add_job():
    data = request.get_json(force=True)
    return _api_relay("POST", "/jobs", json_data=data)

@scheduler_bp.route("/jobs/<job_id>", methods=["GET"])
@roles_required("admin")
def api_get_job(job_id):
    return _api_relay("GET", f"/jobs/{job_id}")

@scheduler_bp.route("/jobs/<job_id>", methods=["PATCH"])
@roles_required("admin")
def api_update_job(job_id):
    data = request.get_json(force=True)
    return _api_relay("PATCH", f"/jobs/{job_id}", json_data=data)

@scheduler_bp.route("/jobs/<job_id>", methods=["DELETE"])
@roles_required("admin")
def api_delete_job(job_id):
    return _api_relay("DELETE", f"/jobs/{job_id}")

@scheduler_bp.route("/jobs/<job_id>/run", methods=["POST"])
@roles_required("admin")
def api_run_job(job_id):
    return _api_relay("POST", f"/jobs/{job_id}/run")

@scheduler_bp.route("/jobs/<job_id>/pause", methods=["POST"])
@roles_required("admin")
def api_pause_job(job_id):
    return _api_relay("POST", f"/jobs/{job_id}/pause")

@scheduler_bp.route("/jobs/<job_id>/resume", methods=["POST"])
@roles_required("admin")
def api_resume_job(job_id):
    return _api_relay("POST", f"/jobs/{job_id}/resume")

@scheduler_bp.route("/jobs/<job_id>/rename", methods=["POST"])
@roles_required("admin")
def api_rename_job(job_id):
    data = request.get_json(force=True)
    return _api_relay("POST", f"/jobs/{job_id}/rename", json_data=data)

@scheduler_bp.route("/jobs/<job_id>/settings", methods=["GET"])
@roles_required("admin")
def api_get_job_settings(job_id):
    return _api_relay("GET", f"/jobs/{job_id}/settings")

@scheduler_bp.route("/jobs/<job_id>/settings", methods=["POST"])
@roles_required("admin")
def api_update_job_settings(job_id):
    data = request.get_json(force=True)
    return _api_relay("POST", f"/jobs/{job_id}/settings", json_data=data)
 
