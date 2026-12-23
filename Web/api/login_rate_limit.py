"""Rate limiting shared by the JSON and HTML login endpoints."""

from __future__ import annotations

import hashlib

from flask import current_app, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address


limiter = Limiter(key_func=get_remote_address)


def _login_identity() -> str:
    """Return a stable, non-secret key for the account being authenticated."""
    payload = request.get_json(silent=True) if request.is_json else None
    email = payload.get("email") if isinstance(payload, dict) else request.form.get("email")
    normalized = str(email or "").strip().casefold()
    if normalized:
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return f"unknown:{get_remote_address()}"


def _account_limit() -> str:
    return current_app.config.get("LOGIN_RATE_LIMIT_ACCOUNT", "5 per minute; 20 per hour")


def _source_limit() -> str:
    # Retain the old setting as a fallback, but never share its budget between IPs.
    return current_app.config.get(
        "LOGIN_RATE_LIMIT_SOURCE", current_app.config.get("LOGIN_RATE_LIMIT_GLOBAL", "100 per minute")
    )


_account_login_limit = limiter.shared_limit(
    _account_limit,
    scope="login-account",
    key_func=_login_identity,
    methods=["POST"],
)
_source_login_limit = limiter.shared_limit(
    _source_limit,
    scope="login-source",
    key_func=get_remote_address,
    methods=["POST"],
)


_account_reset_limit = limiter.shared_limit(
    "5 per hour", scope="reset-account", key_func=_login_identity, methods=["POST"]
)
_source_reset_limit = limiter.shared_limit(
    "30 per hour", scope="reset-source", key_func=get_remote_address, methods=["POST"]
)


def login_rate_limited(view):
    """Apply account and source limits to POSTs on both login routes."""
    return _source_login_limit(_account_login_limit(view))


def init_app(app) -> None:
    """Initialize the limiter and protect Flask-Security's HTML login and reset routes."""
    limiter.init_app(app)

    login_view = app.view_functions.get("security.login")
    if login_view is None:
        raise RuntimeError("Flask-Security login endpoint was not registered")
    app.view_functions["security.login"] = login_rate_limited(login_view)

    # Each request can send an email, so nobody may use it to flood an inbox.
    forgot_view = app.view_functions.get("security.forgot_password")
    if forgot_view is not None:
        app.view_functions["security.forgot_password"] = _source_reset_limit(_account_reset_limit(forgot_view))
