"""
Configurable-page SQL preview routes.

Handles table SQL preview and column reconciliation:
- /gui/page/<name>/preview-sql - Preview table SQL results
- /gui/page/<name>/reconcile-columns-proposed - Propose reconciled columns
"""

from flask import Blueprint, jsonify, request, current_app
from flask_security import current_user, login_required
from Web.page_system.access import get_live_version, get_page_by_name, parse_page_config
from Web.page_system.operations import regenerate_table_columns, preview_table_data, PageOpsError
from urllib.parse import unquote

gui_sql_preview_bp = Blueprint('gui_sql_preview', __name__)


@gui_sql_preview_bp.before_request
def _require_admin_for_sql_preview():
    try:
        if getattr(current_user, "is_authenticated", False) and current_user.has_role("admin"):
            return None
    except Exception:
        current_app.logger.exception("Error evaluating admin role for SQL preview")
        return jsonify({"error": "Internal server error"}), 500
    return jsonify({"error": "Admin access required"}), 403


@gui_sql_preview_bp.route('/gui/page/<page_name>/preview-sql', methods=['POST'])
@login_required
def gui_preview_table_sql(page_name):
    """Return preview headers, rows, and types for a table page's SQL.

    Accepts JSON body { "config": <full_page_config> }. If not provided, uses the live page config.
    """
    try:
        page_name = unquote(page_name)
        payload = request.get_json(silent=True) or {}
        config = payload.get('config')

        if not isinstance(config, dict):
            # Load live config
            page_obj = get_page_by_name(page_name)
            if not page_obj:
                return jsonify({"error": "Page not found"}), 404
            page_version = get_live_version(page_obj)
            if not page_version:
                return jsonify({"error": "No live version found"}), 404
            config = parse_page_config(page_version)

        headers, rows, types, error = preview_table_data(config)
        if error:
            return jsonify({"error": error}), 400

        safe_rows = []
        if rows:
            safe_rows = [list(r) for r in rows]

        return jsonify({
            "headers": list(headers or []),
            "rows": safe_rows,
            "types": list(types or [])
        })

    except Exception as e:
        current_app.logger.exception("Error previewing table SQL")
        return jsonify({"error": str(e)}), 500


@gui_sql_preview_bp.route('/gui/page/<page_name>/reconcile-columns-proposed', methods=['POST'])
@login_required
def gui_reconcile_columns_proposed(page_name):
    """Propose a reconciled columns dictionary based on SQL preview, without saving.

    Accepts JSON body { "config": <full_page_config> }. Uses same rules as legacy reconcile_headers.
    """
    try:
        page_name = unquote(page_name)
        payload = request.get_json(silent=True) or {}
        config = payload.get('config')

        if not isinstance(config, dict):
            page_obj = get_page_by_name(page_name)
            if not page_obj:
                return jsonify({"error": "Page not found"}), 404
            page_version = get_live_version(page_obj)
            if not page_version:
                return jsonify({"error": "No live version found"}), 404
            config = parse_page_config(page_version)

        try:
            merged = regenerate_table_columns(config)
        except PageOpsError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify({"columns": merged})

    except Exception as e:
        current_app.logger.exception("Error proposing reconciled columns")
        return jsonify({"error": str(e)}), 500
