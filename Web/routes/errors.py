"""
Custom error handlers.

Provides user-friendly error pages for common HTTP errors:
- 403 Forbidden
- 404 Not Found
- 500 Internal Server Error
"""

from flask import render_template, current_app, jsonify, request


def register_error_handlers(app):
    """Register custom error handlers with the Flask app.

    Args:
        app: The Flask application instance
    """

    def _wants_json_error() -> bool:
        path = request.path or ""
        if (
            path.startswith("/api/")
            or path.startswith("/pages/")
            or path.startswith("/wave_management/")
        ):
            return True
        accept = (request.headers.get("Accept") or "").lower()
        if "application/json" in accept:
            return True
        if request.is_json:
            return True
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return True
        return False

    def _error_details_enabled() -> bool:
        return bool(current_app.debug or current_app.config.get("EXPOSE_ERROR_DETAILS", False))

    def _json_error(code: int, status: str, message: str, errors=None):
        return jsonify({
            "code": code,
            "status": status,
            "message": message,
            "errors": errors or {},
        }), code

    def _abort_payload(error, default):
        """Message and errors from abort(): flask-smorest puts them in ``error.data``,
        plain Flask ``abort(code, description)`` in ``error.description``."""
        data = getattr(error, "data", None)
        data = data if isinstance(data, dict) else {}
        return data.get("message") or getattr(error, "description", None) or default, data.get("errors")

    @app.errorhandler(403)
    def forbidden_error(error):
        message, errors = _abort_payload(error, "Forbidden")
        current_app.logger.info(f"Handling 403 error. Description: {message}")
        if _wants_json_error():
            return _json_error(403, "Forbidden", message, errors)
        return render_template('error.html', error=message), 403

    @app.errorhandler(404)
    def not_found_error(error):
        message, errors = _abort_payload(error, "Not found")
        if _wants_json_error():
            if "requested url was not found" in message.lower():
                message = "Not found"
            return _json_error(404, "Not Found", message, errors)
        return render_template('error.html', error=message), 404

    @app.errorhandler(429)
    def rate_limit_error(error):
        message, errors = _abort_payload(error, "Too many requests")
        if _wants_json_error():
            return _json_error(429, "Too Many Requests", message, errors)
        return render_template('error.html', error=message), 429

    @app.errorhandler(500)
    def internal_error(error):
        current_app.logger.error("Unhandled server error", exc_info=True)
        if _wants_json_error():
            errors = None
            if _error_details_enabled():
                original = getattr(error, "original_exception", None)
                errors = {"internal": str(original or error)}
            return _json_error(500, "Internal Server Error", "Internal server error", errors)
        return render_template('error.html', error='An internal server error occurred. Please try again later.'), 500
