from flask import jsonify
from flask_security import current_user


def require_admin_json():
    """Return a JSON error unless the current user is an authenticated admin."""
    try:
        if not getattr(current_user, "is_authenticated", False):
            return jsonify({"error": "Authentication required"}), 401
        if current_user.has_role("admin"):
            return None
    except Exception:
        return jsonify({"error": "Authentication required"}), 401
    return jsonify({"error": "Admin access required"}), 403


def protect_admin_blueprint(blueprint):
    @blueprint.before_request
    def _require_admin_for_blueprint():
        return require_admin_json()

