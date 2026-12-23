"""Page operations for the Email settings page.

``Web.services.mail`` stores the settings and sends. Errors are raised as
``ValueError`` so the page shows their message.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

from email_validator import EmailNotValidError, validate_email

ADMIN_REQUIRED_MESSAGE = "Only administrators can manage email settings."


def _require_admin() -> None:
    from flask_security import current_user

    try:
        allowed = bool(getattr(current_user, "is_authenticated", False)) and current_user.has_role("admin")
    except Exception:
        allowed = False
    if not allowed:
        raise ValueError(ADMIN_REQUIRED_MESSAGE)


def _text(params: Mapping[str, Any], name: str) -> str:
    return str(params.get(name) or "").strip()


def _address(value: str, label: str) -> str:
    try:
        return validate_email(value, check_deliverability=False).normalized
    except EmailNotValidError:
        raise ValueError(f"{label} must be an email address.") from None


def _settings(params: Mapping[str, Any]) -> Dict[str, Any]:
    from Web.services.mail import SECURITY_CHOICES

    host = _text(params, "host")
    if not host or any(c.isspace() or c in "/@:" for c in host):
        raise ValueError("Mail server must be a name such as smtp.example.com.")
    try:
        port = int(_text(params, "port"))
    except ValueError:
        port = 0
    if not 1 <= port <= 65535:
        raise ValueError("Port must be a number from 1 to 65535.")
    security = _text(params, "security")
    if security not in SECURITY_CHOICES:
        raise ValueError("Choose the connection type.")
    # A user name and password are never sent over an unencrypted connection; the page hides both.
    username = "" if security == "NONE" else _text(params, "username")
    from_name = _text(params, "from_name")
    if any(ord(c) < 32 for c in from_name):
        raise ValueError("Sender name must be one line.")
    return {
        "host": host,
        "port": port,
        "security": security,
        "username": username or None,
        "from_name": from_name,
        "from_address": _address(_text(params, "from_address"), "Sender address"),
    }


def _complete_settings(params: Mapping[str, Any]) -> Dict[str, Any]:
    from Web.services import mail

    # The password is used exactly as typed.
    return mail.with_password(_settings(params), str(params.get("password") or "") or None)


def save(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    _require_admin()
    from Web.services import mail

    settings = _complete_settings(params)
    mail.save_settings(settings)
    return {"host": settings["host"]}


def test_and_save(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Send a test with what is on the page, and keep it only if the mail server accepts it."""
    _require_admin()
    from Web.services import mail

    to = _address(_text(params, "test_to"), "Send the test to")
    settings = _complete_settings(params)
    message = mail.build_message(
        settings, to, "Test email from Warehouse Together", "Email is working. Password reset links can now be sent.\n"
    )
    try:
        mail.deliver(settings, message)
    except mail.MailError as error:
        raise ValueError(f"{error} Nothing was saved.") from None
    mail.save_settings(settings)
    return {"to": to}


def turn_off(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    _require_admin()
    from Web.services import mail

    mail.turn_off()
    return {"status": "off"}


OPERATIONS = {
    "email.save": save,
    "email.test_and_save": test_and_save,
    "email.turn_off": turn_off,
}
