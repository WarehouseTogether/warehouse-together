"""AI provider keys in ``engine.global_settings``, encrypted at rest.

Keys are encrypted with a key made from ``SECRET_KEY``, so a copy of the
database alone does not reveal them. After ``SECRET_KEY`` changes they must be
entered again. The settings pages only ever receive the encrypted text.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app

from Web.database import db
from Web.models import GlobalSettings

PROVIDER_KEYS = frozenset({"google_api_key", "openai_api_key"})
PREFIX = "encrypted:v1:"


class SecretSettingError(ValueError):
    """A problem an administrator can fix by entering the key again."""


def _cipher() -> Fernet:
    digest = hashlib.sha256(b"warehouse-together-ai-keys:" + str(current_app.config["SECRET_KEY"]).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def is_encrypted(value: str | None) -> bool:
    return str(value or "").startswith(PREFIX)


def reveal(key: str, value: str | None) -> str:
    """The usable key. Accepts a plain value that has not been encrypted yet."""
    if not is_encrypted(value):
        return str(value or "").strip()
    try:
        return _cipher().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken:
        raise SecretSettingError(f"The saved {key} can no longer be read. Enter it again on the Parameters page.") from None


def protect(key: str, value: str | None) -> str | None:
    """The value to store. Saving the edit screen unchanged sends back the encrypted text, which is kept."""
    if key not in PROVIDER_KEYS or not str(value or "").strip():
        return value
    if is_encrypted(value):
        reveal(key, value)
        return value
    return PREFIX + _cipher().encrypt(str(value).strip().encode()).decode()


def encrypt_saved() -> int:
    """Encrypt provider keys saved by an earlier release or put back by a restore. Safe to repeat."""
    rows = (
        db.session.query(GlobalSettings)
        .filter(GlobalSettings.key.in_(PROVIDER_KEYS), ~GlobalSettings.value.startswith(PREFIX, autoescape=True))
        .with_for_update()
        .all()
    )
    changed = 0
    for row in rows:
        if str(row.value or "").strip():
            row.value = protect(row.key, row.value)
            changed += 1
    db.session.commit()
    return changed
