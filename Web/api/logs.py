"""
Unified Logging API

Provides REST API endpoints for accessing all application logs.
"""

import json
import re
from collections import deque
from datetime import datetime
from pathlib import Path
from flask import jsonify, request
from flask.views import MethodView
from flask_security import roles_required
from flask_smorest import Blueprint, abort
from typing import List, Dict, Any, Optional
from Web.logging_config import redact_handset_credentials

# Import auth utils
try:
    from .auth_utils import require_session_or_api_key
except ImportError:
    # Fallback if auth_utils doesn't exist
    def require_session_or_api_key(f):
        return f

blp = Blueprint(
    'logs', __name__, url_prefix='/api/logs',
    description='Unified logging API for all services'
)

# Project root
PROJECT_ROOT = Path(__file__).parent.parent.parent
LOGS_DIR = PROJECT_ROOT / "logs"

# Available log services
LOG_SERVICES = {
    "web": "Web Server",
    "handset": "Handset Server",
    "scheduler": "Scheduler Daemon",
    "print_worker": "Print Worker",
    "engines": "Engine Operations",
}

PLAIN_TEXT_LOG_PATTERN = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) "
    r"\[(?P<level>[A-Z]+)\] (?P<logger>[^:]+): (?P<message>.*)$"
)


def get_log_files(service: str) -> List[Path]:
    """Return log files for a service, newest canonical file first."""
    files = [LOGS_DIR / service / f"{service}.log"]

    if service == "print_worker":
        # The standalone print worker currently writes plain-text logs here.
        # Keep reading it so Admin -> Logs shows the operational worker output,
        # not just the web app's legacy placeholder log.
        files.append(PROJECT_ROOT / "print_worker" / "logs" / "print-worker.log")
        files.append(LOGS_DIR / "print-worker.log")

    seen = set()
    existing_files = []
    for path in files:
        resolved = path.resolve()
        if resolved in seen or not path.exists() or not path.is_file():
            continue
        seen.add(resolved)
        existing_files.append(path)
    return existing_files


def parse_json_log_line(line: str) -> Optional[Dict[str, Any]]:
    """Parse a JSON log line, returning dict or None if invalid"""
    try:
        return json.loads(line.strip())
    except (json.JSONDecodeError, ValueError):
        return None


def parse_plain_text_log_line(line: str, service: str, source: Path) -> Optional[Dict[str, Any]]:
    """Parse legacy Python formatter log lines used by the print worker."""
    match = PLAIN_TEXT_LOG_PATTERN.match(line.strip())
    if not match:
        return None

    timestamp = match.group("timestamp")
    try:
        timestamp = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S,%f").isoformat()
    except ValueError:
        pass

    logger_name = match.group("logger").strip()
    return {
        "timestamp": timestamp,
        "level": match.group("level"),
        "service": service,
        "logger": logger_name,
        "message": match.group("message"),
        "module": logger_name.rsplit(".", 1)[-1],
        "function": "",
        "line": None,
        "source_file": str(source),
    }


def parse_log_line(line: str, service: str, source: Path) -> Optional[Dict[str, Any]]:
    entry = parse_json_log_line(line)
    if entry:
        if not entry.get("service") or entry.get("service") == "unknown":
            entry["service"] = service
        entry.setdefault("source_file", str(source))
        return redact_handset_credentials(entry)
    return redact_handset_credentials(parse_plain_text_log_line(line, service, source))


def log_sort_value(entry: Dict[str, Any]) -> str:
    timestamp = entry.get("timestamp")
    return str(timestamp or "")


def is_log_noise(entry: Dict[str, Any]) -> bool:
    """Suppress historical logger setup chatter from the operator-facing view."""
    message = str(entry.get("message") or "").strip().lower()
    return message.endswith("logger initialized") or message.endswith("logger initialised")


def get_log_entries(
    service: str,
    level: str = None,
    limit: int = 100,
    search: str = None
) -> List[Dict[str, Any]]:
    """
    Get log entries for a service.

    Args:
        service: Service name (web, handset, scheduler, etc.)
        level: Filter by log level (INFO, WARNING, ERROR, etc.)
        limit: Maximum number of entries to return
        search: Search term to filter messages

    Returns:
        List of log entry dictionaries
    """
    log_files = get_log_files(service)

    if not log_files:
        return []

    entries = []
    per_file_limit = max(limit * len(log_files), limit)

    for log_file in log_files:
        matching_entries = deque(maxlen=per_file_limit)
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                # Stream the file instead of readlines() so a large operational
                # log cannot create a one-request memory spike.
                for line in f:
                    if not line:
                        continue
                    entry = parse_log_line(line, service, log_file)
                    if not entry:
                        continue
                    if is_log_noise(entry):
                        continue

                    # Apply filters
                    if level and entry.get('level') != level:
                        continue

                    if search:
                        search_lower = search.lower()
                        message = entry.get('message', '').lower()
                        logger = entry.get('logger', '').lower()
                        if search_lower not in message and search_lower not in logger:
                            continue

                    matching_entries.append(entry)

            entries.extend(matching_entries)
        except Exception as e:
            entries.append({"error": f"Failed to parse log file {log_file}: {str(e)}"})

    entries.sort(key=log_sort_value, reverse=True)

    return entries[:limit]


def count_log_entries(service: str) -> int:
    count = 0
    for log_file in get_log_files(service):
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                count += sum(
                    1
                    for line in f
                    if (entry := parse_log_line(line, service, log_file)) and not is_log_noise(entry)
                )
        except Exception:
            continue
    return count


@blp.route('/services', methods=['GET'])
class LogServicesView(MethodView):
    """List available log services"""

    @require_session_or_api_key
    @roles_required("admin")
    def get(self):
        """Get list of available logging services"""
        services = []
        for key, name in LOG_SERVICES.items():
            log_files = get_log_files(key)
            exists = bool(log_files)
            count = count_log_entries(key) if exists else 0

            services.append({
                "id": key,
                "name": name,
                "exists": exists,
                "entry_count": count,
                "type": "json_lines"
            })

        return jsonify({"services": services})


@blp.route('/<service>', methods=['GET'])
class LogEntriesView(MethodView):
    """Get log entries for a specific service"""

    @require_session_or_api_key
    @roles_required("admin")
    def get(self, service: str):
        """
        Get log entries for a service.

        Query params:
        - level: Filter by level (INFO, WARNING, ERROR, etc.)
        - limit: Max entries (default: 100, max: 1000)
        - search: Search term for message/logger
        """
        if service not in LOG_SERVICES:
            abort(404, message="Service not found")

        level = request.args.get('level')
        limit = min(int(request.args.get('limit', 100)), 1000)
        search = request.args.get('search')

        entries = get_log_entries(service, level, limit, search)

        return jsonify({
            "service": service,
            "service_name": LOG_SERVICES[service],
            "type": "json_lines",
            "filters": {
                "level": level,
                "search": search,
                "limit": limit
            },
            "count": len(entries),
            "entries": entries
        })


@blp.route('/stats', methods=['GET'])
class LogStatsView(MethodView):
    """Get overall logging statistics"""

    @require_session_or_api_key
    @roles_required("admin")
    def get(self):
        """Get statistics about all logs"""
        stats = {
            "total_size_bytes": 0,
            "services": {}
        }

        for service_id, service_name in LOG_SERVICES.items():
            log_dir = LOGS_DIR / service_id

            if not log_dir.exists():
                log_files = get_log_files(service_id)
                if not log_files:
                    stats["services"][service_id] = {
                        "name": service_name,
                        "exists": False
                    }
                    continue
                total_size = sum(f.stat().st_size for f in log_files)
                file_count = len(log_files)
            else:
                # Calculate directory size
                total_size = sum(
                    f.stat().st_size
                    for f in log_dir.rglob('*')
                    if f.is_file()
                )
                extra_files = [
                    f for f in get_log_files(service_id)
                    if not str(f).startswith(str(log_dir))
                ]
                total_size += sum(f.stat().st_size for f in extra_files)

                file_count = sum(1 for f in log_dir.rglob('*') if f.is_file()) + len(extra_files)

            stats["services"][service_id] = {
                "name": service_name,
                "exists": True,
                "size_bytes": total_size,
                "size_mb": round(total_size / (1024 * 1024), 2),
                "file_count": file_count
            }

            stats["total_size_bytes"] += total_size

        stats["total_size_mb"] = round(stats["total_size_bytes"] / (1024 * 1024), 2)

        return jsonify(stats)
