"""The administrator's view of usage reports, and the off switch."""

from flask import Blueprint, jsonify

from Web.admin.security import protect_admin_blueprint
from Web.services import usage_reports

usage_reports_bp = Blueprint("usage_reports", __name__, url_prefix="/gui/admin/usage-reports")
protect_admin_blueprint(usage_reports_bp)

ACTIONS = {
    "on": usage_reports.turn_on,
    "off": usage_reports.turn_off,
    "notice-shown": usage_reports.notice_shown,
    "dismiss-notice": usage_reports.dismiss_notice,
}


@usage_reports_bp.get("")
def show():
    return jsonify(usage_reports.status())


@usage_reports_bp.post("/<action>")
def change(action):
    if action not in ACTIONS:
        return jsonify(error="Unknown action"), 404
    ACTIONS[action]()
    return jsonify(on=usage_reports.is_on())
