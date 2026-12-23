"""
API key authentication for the print worker.

The print worker now uses the same global API key system as the scheduler:
- admin browser session, or
- active key from engine.api_keys passed in X-API-Key
"""

from functools import wraps

from flask import current_app, jsonify, request
from flask_security import current_user



def _is_admin_session() -> bool:
    """Return True when the request is from an authenticated admin user."""
    return bool(
        getattr(current_user, "is_authenticated", False)
        and getattr(current_user, "has_role", lambda *_: False)("admin")
    )


def _get_provided_api_key() -> str:
    """Read the configured API key header from the request."""
    header_name = current_app.config.get("API_KEY_HEADER_NAME", "X-API-Key")
    return (request.headers.get(header_name) or "").strip()


def _validate_global_api_key() -> bool:
    """Validate the request against the shared API key store."""
    from Web.api.auth_utils import authenticate_api_key
    from Web.api.scopes import check_request_capability
    if authenticate_api_key(_get_provided_api_key()):
        check_request_capability()
        return True
    return False


def api_key_or_admin_required(f):
    """Allow access via admin session or normal global API key."""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        if _is_admin_session():
            return f(*args, **kwargs)

        if not _get_provided_api_key():
            return jsonify({"error": "Authentication required"}), 403

        if not _validate_global_api_key():
            return jsonify({"error": "Invalid or inactive API key"}), 401

        return f(*args, **kwargs)

    return decorated_function


def api_key_required(f):
    """Require a valid normal global API key."""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not _get_provided_api_key():
            return jsonify({"error": "Missing X-API-Key header"}), 401

        if not _validate_global_api_key():
            return jsonify({"error": "Invalid or inactive API key"}), 401

        return f(*args, **kwargs)

    return decorated_function
