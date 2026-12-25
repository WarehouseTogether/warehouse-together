"""Error text that is safe to send to the person who made a request.

A database error's own text holds the SQL and its values, so only
administrators, who can already read and run that SQL, are shown it.
"""

import logging

from flask_security import current_user
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

logger = logging.getLogger(__name__)

DATABASE_ERROR = "The database could not complete this request. Try again, or ask an administrator to check the server log."
CONFLICT = "This conflicts with an existing or related record."
RAISED_BY_RULE = "P0001"  # RAISE EXCEPTION in a warehouse rule: written to be read.


def viewer_is_admin() -> bool:
    try:
        return bool(current_user.is_authenticated and current_user.has_role("admin"))
    except Exception:
        return False


def admin_error_text(error: Exception, fallback: str) -> str:
    """The full error for an administrator, otherwise ``fallback``."""
    return str(error) if viewer_is_admin() else fallback


def public_error_text(error: Exception) -> str:
    """The error's message, without SQL when it came from the database."""
    if not isinstance(error, SQLAlchemyError):
        return str(error)
    logger.error("Database error in a request", exc_info=error)
    original = getattr(error, "orig", None)
    if getattr(original, "pgcode", None) == RAISED_BY_RULE:
        raised = getattr(getattr(original, "diag", None), "message_primary", None)
        if raised:
            return raised
    return admin_error_text(error, CONFLICT if isinstance(error, IntegrityError) else DATABASE_ERROR)
