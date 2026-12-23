from __future__ import annotations

"""Utility functions for extracting and type-casting request parameters.

Used by both FormRenderer and TableRenderer to ensure consistent handling of
URL parameters based on their declared types in the form/page schema.
"""

import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Assume request_args is werkzeug.datastructures.ImmutableMultiDict or similar
from werkzeug.datastructures import ImmutableMultiDict


# Words a date parameter's default (or its URL value) and a date field's
# defaultValue may use. Mirrored by gui/src/lib/dateWords.ts.
DATE_WORDS = ("today", "tomorrow", "monday", "next_monday")


def resolve_date_word(value: Any, today: Optional[datetime.date] = None) -> Any:
    """The date a word such as ``monday`` (this week's) stands for; other values unchanged."""
    if value not in DATE_WORDS:
        return value
    today = today or datetime.date.today()
    monday = today - datetime.timedelta(days=today.weekday())
    return {
        "today": today,
        "tomorrow": today + datetime.timedelta(days=1),
        "monday": monday,
        "next_monday": monday + datetime.timedelta(days=7),
    }[value]


def _today(request_args) -> Optional[datetime.date]:
    """Today in the browser's timezone when the request names one."""
    try:
        return datetime.datetime.now(ZoneInfo(request_args.get("timezone"))).date()
    except (TypeError, ValueError, OSError, ZoneInfoNotFoundError):
        return None


def extract_and_cast(
    request_args: ImmutableMultiDict,
    schema: Dict[str, Dict[str, Any]],
    logger: Optional[Any] = None, # Optional logger for warnings
    *, # force extra to be keyword-only
    extra: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Build a dict of parameters using the schema, cast values.

    Parameters
    ----------
    request_args : ImmutableMultiDict
        Typically `request.args` from Flask.
    schema : dict
        Mapping of `param_name` -> `{'type': 'number'|'boolean'|..., 'default': ...}`.
    logger : logging.Logger, optional
        Logger instance for warnings about casting failures or missing schemas.
    extra : dict, optional
        Mapping of `param_name` -> `raw_value` to pass through untouched.
        Used by TableRenderer for the 'filters' parameter.

    Returns
    -------
    dict
        Parameter dictionary with values cast to appropriate Python types.
    """
    params: Dict[str, Any] = {}
    for name, spec in schema.items():
        # Get value from request or use default from schema
        raw_value = request_args.get(name, spec.get("default"))
        if str(spec.get("type")).lower() == "date" and raw_value in DATE_WORDS:
            raw_value = resolve_date_word(raw_value, _today(request_args))
        # Cast based on schema type
        params[name] = _cast(name, raw_value, spec.get("type", "string"), logger)

    # Copy through any extras untouched (e.g., 'filters' for tables)
    if extra:
        params.update(extra)
    return params


def _cast(param_name: str, value: Any, typ: str, logger: Optional[Any]) -> Any:
    """Internal helper to cast a single value based on type string."""
    if value is None:
        return None  # Keep None as None

    typ = (typ or "string").lower()
    original_value_str = str(value)

    # Handle empty strings for numeric types
    if original_value_str == "" and typ in ("number", "integer", "bigint", "float", "decimal", "date"):
        return None  # An empty numeric or date parameter is not set

    try:
        if typ == "number":
            return Decimal(original_value_str)
        elif typ == "boolean":
            lower_val = original_value_str.lower()
            if lower_val in ("true", "1", "yes", "on"):
                return True
            elif lower_val in ("false", "0", "no", "off"):
                return False
            else:
                if logger:
                    logger.warning(
                        "Unrecognized boolean string '%s' for parameter '%s', treating as False.",
                        original_value_str, param_name
                    )
                return False # Default for unrecognized boolean strings
        elif typ == "date":
            return datetime.date.fromisoformat(original_value_str)
        # Add other types like datetime if needed
        # elif typ == "datetime":
        #     return datetime.datetime.fromisoformat(original_value_str)
        else:  # Default case is string
            return original_value_str
    except (ValueError, InvalidOperation, TypeError) as cast_err:
        if logger:
            logger.warning(
                "Failed to cast parameter '%s' (value: '%s') to type '%s': %s. Using original string value.",
                param_name, original_value_str, typ, cast_err
            )
        return original_value_str # Fallback to original string on casting error


CURRENT_USER_BINDS = ("current_user_id", "current_user_email")


def current_user_binds() -> Dict[str, Any]:
    """Binds for the signed-in user, set by the server for page SQL.

    ``:current_user_id`` and ``:current_user_email`` are available to table SQL,
    form ``load_sql`` and action SQL. Callers merge them last, so a URL
    parameter, form field or row value of the same name can never replace
    them. Outside a request (or when signed out) both are ``None``.
    """
    user = None
    try:
        from flask_login import current_user

        if getattr(current_user, "is_authenticated", False):
            user = current_user
    except Exception:  # no request or app context
        user = None
    return {
        "current_user_id": getattr(user, "id", None),
        "current_user_email": getattr(user, "email", None),
    }
