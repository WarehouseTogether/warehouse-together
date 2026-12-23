"""Page operations for the admin API key pages.

Keys are created by ``Web.integrations.api_keys.create_api_key``, the same
function behind ``POST /api-keys/create``, so validation, key generation and
hashing stay in one place. Enabling, disabling and deleting call the existing
``/api-keys/<id>/toggle`` and ``/api-keys/<id>/delete`` endpoints directly from
the page (``request`` actions) and need no operation.

The raw key is returned once, in the operation result, for the page's
``on_success`` dialog. It is never logged or stored.

Errors are raised as ``ValueError`` so the page shows their message.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Mapping, Optional

ADMIN_REQUIRED_MESSAGE = "Only administrators can manage API keys."


def _require_admin() -> None:
    """Match the ``roles_required("admin")`` guard on the API key endpoints."""
    from flask_security import current_user

    try:
        allowed = bool(getattr(current_user, "is_authenticated", False)) and current_user.has_role("admin")
    except Exception:
        allowed = False
    if not allowed:
        raise ValueError(ADMIN_REQUIRED_MESSAGE)


def _text(params: Mapping[str, Any], name: str) -> Optional[str]:
    value = params.get(name)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _scopes(value: Any) -> Optional[list]:
    """No capabilities ticked means full access (NULL), as a blank field did before."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",")]
    if not isinstance(value, (list, tuple)):
        raise ValueError("Capabilities must be a list.")
    scopes = [str(item).strip() for item in value if str(item).strip()]
    return scopes or None


def _browser_timezone():
    """The submitting browser's IANA timezone (sent with every page action)."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from flask import has_request_context, request

    name = request.args.get("timezone") if has_request_context() else None
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _expiry(value: Any) -> Optional[str]:
    """A datetime field sends local time without a zone; attach the browser's zone."""
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Expiry must be a date and time.") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_browser_timezone())
    return parsed.isoformat()


def create_key(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    _require_admin()
    from Web.integrations.api_keys import APIKeyCreateError, create_api_key

    payload = {
        "name": _text(params, "name") or "",
        "description": _text(params, "description"),
        "scopes": _scopes(params.get("scopes")),
        "client_ids": _text(params, "client_ids"),
        "owner_ids": _text(params, "owner_ids"),
        "expires_at": _expiry(params.get("expires_at")),
    }
    try:
        key, raw_key = create_api_key(payload)
    except APIKeyCreateError as exc:
        # "Invalid payload" is a summary; the field message says what to fix.
        message = exc.message
        if message == "Invalid payload":
            message = next(iter((exc.errors or {}).values()), message)
        raise ValueError(message) from None
    return {"id": key.id, "name": key.name, "raw_key": raw_key}


OPERATIONS = {
    "api_keys.create": create_key,
}
