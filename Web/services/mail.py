"""Outgoing email, using the mail server an administrator enters on Admin → Global Settings → Email.

The settings are one JSON row in ``engine.global_settings``. The mail password
is encrypted with a key made from ``SECRET_KEY``, so a copy of the database
alone does not reveal it. After ``SECRET_KEY`` changes it must be typed again.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import smtplib
import socket
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app
from flask_security import MailUtil

from Web.database import db
from Web.models import GlobalSettings, utc_now

SETTINGS_KEY = "email_settings"
PROBLEM_KEY = "email_last_problem"
SECURITY_CHOICES = ("STARTTLS", "SSL", "NONE")
TIMEOUT_SECONDS = 15

logger = logging.getLogger(__name__)


class MailError(ValueError):
    """A problem an administrator can act on; the message is shown to them."""


def _cipher() -> Fernet:
    digest = hashlib.sha256(b"warehouse-together-email:" + str(current_app.config["SECRET_KEY"]).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _row(key: str) -> GlobalSettings | None:
    return db.session.query(GlobalSettings).filter_by(key=key).first()


def _store(key: str, value: str | None, description: str) -> None:
    row = _row(key)
    if value is None:
        if row:
            db.session.delete(row)
    elif row:
        row.value = value
    else:
        db.session.add(GlobalSettings(key=key, value=value, description=description))


def load_settings() -> dict[str, Any] | None:
    """The saved settings, with the password still encrypted. None when email is off."""
    row = _row(SETTINGS_KEY)
    return json.loads(row.value) if row and row.value else None


def is_ready() -> bool:
    return load_settings() is not None


def with_password(settings: dict[str, Any], password: str | None) -> dict[str, Any]:
    """Add the encrypted password. A blank one keeps the saved password for the same server and user name."""
    saved = load_settings() or {}
    settings = dict(settings)
    if not settings.get("username"):
        settings["password"] = None
    elif password:
        settings["password"] = _cipher().encrypt(password.encode()).decode()
    elif saved.get("password") and all(saved.get(k) == settings.get(k) for k in ("host", "username")):
        settings["password"] = saved["password"]
    else:
        # Never send a saved password to a server it was not entered for.
        raise MailError("Enter the password for this mail server and user name.")
    return settings


def save_settings(settings: dict[str, Any]) -> None:
    _store(SETTINGS_KEY, json.dumps(settings), "Mail server. Change it on the Email page.")
    _store(PROBLEM_KEY, None, "")
    db.session.commit()


def turn_off() -> None:
    _store(SETTINGS_KEY, None, "")
    _store(PROBLEM_KEY, None, "")
    db.session.commit()


def _password(settings: dict[str, Any]) -> str | None:
    if not settings.get("password"):
        return None
    try:
        return _cipher().decrypt(settings["password"].encode()).decode()
    except InvalidToken:
        raise MailError("The saved mail password can no longer be read. Enter it again on the Email page.") from None


def build_message(settings: dict[str, Any], to: str, subject: str, body: str, html: str | None = None) -> EmailMessage:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = formataddr((settings.get("from_name") or "", settings["from_address"]))
    message["To"] = to
    message["Message-ID"] = make_msgid(domain=settings["from_address"].rpartition("@")[2])
    message.set_content(body)
    if html:
        message.add_alternative(html, subtype="html")
    return message


def deliver(settings: dict[str, Any], message: EmailMessage) -> None:
    """Send one message now. Raises MailError with a plain explanation."""
    host, port, security = settings["host"], int(settings["port"]), settings["security"]
    password = _password(settings)
    try:
        if security == "SSL":
            server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS)
        with server:
            if security == "STARTTLS":
                server.starttls(context=ssl.create_default_context())
            if password:
                server.login(settings["username"], password)
            server.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise MailError(
            "The mail server refused the user name or password. Some services need an app password "
            "or need this kind of sign-in turned on first."
        ) from None
    except UnicodeError:
        raise MailError(
            "The mail server name, user name and password can only use plain letters, numbers and symbols."
        ) from None
    except smtplib.SMTPSenderRefused:
        raise MailError(f"The mail server does not allow sending from {settings['from_address']}.") from None
    except smtplib.SMTPRecipientsRefused:
        raise MailError(f"The mail server would not accept the address {message['To']}.") from None
    except ssl.SSLCertVerificationError:
        raise MailError(f"The security certificate of {host} could not be checked, so nothing was sent.") from None
    except (ssl.SSLError, smtplib.SMTPNotSupportedError, smtplib.SMTPServerDisconnected):
        raise MailError(
            "The mail server did not accept this kind of connection. Check the connection and port."
        ) from None
    except socket.gaierror:
        raise MailError(f"The mail server {host} could not be found. Check its name.") from None
    except OSError as error:
        if isinstance(error, smtplib.SMTPException):
            logger.warning("Mail server error: %s", error)
            raise MailError("The mail server refused the message. The web log has its reply.") from None
        raise MailError(f"Could not connect to {host} on port {port}. Check the port and any firewall.") from None


def record_result(problem: str | None) -> None:
    value = f"{utc_now():%Y-%m-%d %H:%M} UTC: {problem}" if problem else None
    _store(PROBLEM_KEY, value, "The last email that could not be sent. Cleared by the next one that is.")
    db.session.commit()


def _deliver_in_background(app, settings: dict[str, Any], message: EmailMessage) -> None:
    with app.app_context():
        try:
            problem = None
            try:
                deliver(settings, message)
            except MailError as error:
                problem = str(error)
                logger.error("Email not sent: %s", problem)
            if problem or _row(PROBLEM_KEY):
                record_result(problem)
        except Exception:
            db.session.rollback()
            logger.exception("Email not sent")
        finally:
            db.session.remove()


class WarehouseMailUtil(MailUtil):
    """Sends Flask-Security's emails, such as password reset links.

    Sending happens after the page answers. Waiting for the mail server would
    show which addresses have an account, and would hold up the page.
    """

    def send_mail(self, template, subject, recipient, sender, body, html, **kwargs):
        settings = load_settings()
        if settings is None:
            logger.warning("Email '%s' not sent: no mail server is set up", template)
            return
        message = build_message(settings, recipient, str(subject), body, html)
        app = current_app._get_current_object()
        threading.Thread(target=_deliver_in_background, args=(app, settings, message), daemon=True).start()
