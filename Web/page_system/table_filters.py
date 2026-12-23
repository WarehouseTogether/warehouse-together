"""Shared validation for flat groups of conditions on one table column."""

MAX_COLUMN_CONDITIONS = 20


def column_filter_conditions(raw):
    """Return a conjunction and conditions, accepting legacy single conditions."""
    if not isinstance(raw, dict):
        raise ValueError("A column filter must be an object")
    if "conditions" not in raw and "operator" not in raw:
        return "and", [raw]

    operator = raw.get("operator")
    if operator not in ("and", "or"):
        raise ValueError("Column filters must use 'and' or 'or'")
    conditions = raw.get("conditions")
    if not isinstance(conditions, list) or not 1 <= len(conditions) <= MAX_COLUMN_CONDITIONS:
        raise ValueError(f"Column filters require between 1 and {MAX_COLUMN_CONDITIONS} conditions")
    for condition in conditions:
        if (not isinstance(condition, dict)
                or "conditions" in condition or "operator" in condition
                or not isinstance(condition.get("type"), str) or not condition["type"].strip()):
            raise ValueError("Each column filter condition must have an operator and cannot contain a group")
    return operator, conditions


# Date helpers shared by the SQL filters (TableRenderer.apply_filters) and the
# in-memory filters for rows from a page operation (table_rows.py), so both
# resolve "last 7 days" and friends to the same ranges.

def local_naive_now(timezone="UTC", now=None):
    """The current time in ``timezone`` as a naive datetime (``now`` for tests)."""
    from datetime import datetime
    try:
        from zoneinfo import ZoneInfo
        tzinfo = ZoneInfo(timezone) if isinstance(timezone, str) and timezone.strip() else None
    except Exception:
        tzinfo = None
    if now is None:
        current = datetime.now(tzinfo) if tzinfo else datetime.utcnow()
    else:
        current = now
        if tzinfo:
            current = current.replace(tzinfo=tzinfo) if current.tzinfo is None else current.astimezone(tzinfo)
    if current.tzinfo is not None:
        current = (current.astimezone(tzinfo) if tzinfo else current).replace(tzinfo=None)
    return current


def _shift_months(date_value, months):
    from datetime import timedelta
    total_months = (date_value.year * 12 + (date_value.month - 1)) + months
    year, month = total_months // 12, (total_months % 12) + 1
    next_month = date_value.replace(year=year + 1, month=1, day=1) if month == 12 else date_value.replace(year=year, month=month + 1, day=1)
    last_day = (next_month - timedelta(days=1)).day
    return date_value.replace(year=year, month=month, day=min(date_value.day, last_day))


def _shift_years(date_value, years):
    try:
        return date_value.replace(year=date_value.year + years)
    except ValueError:
        # Handle leap-day rollover to February 28.
        return date_value.replace(year=date_value.year + years, month=2, day=28)


def relative_date_range(spec, today):
    """Return [start, end) datetimes for a relative-date filter value."""
    from datetime import datetime, time, timedelta
    if not isinstance(spec, dict):
        raise ValueError("Relative date filter requires a value object.")
    mode = str(spec.get("mode") or "last").lower()
    unit = str(spec.get("unit") or "days").lower()
    include_today = bool(spec.get("include_today"))
    try:
        amount = max(int(spec.get("amount", 1)), 1)
    except Exception:
        amount = 1
    if mode not in {"last", "next", "this"}:
        raise ValueError(f"Unsupported relative date mode: {mode}")
    if unit not in {"days", "weeks", "months", "years"}:
        raise ValueError(f"Unsupported relative date unit: {unit}")

    def shift(value, count):
        if unit == "days":
            return value + timedelta(days=count)
        if unit == "weeks":
            return value + timedelta(days=count * 7)
        if unit == "months":
            return _shift_months(value, count)
        return _shift_years(value, count)

    tomorrow = today + timedelta(days=1)
    if mode == "this":
        if unit == "days":
            start = today
        elif unit == "weeks":
            start = today - timedelta(days=today.weekday())
        elif unit == "months":
            start = today.replace(day=1)
        else:
            start = today.replace(month=1, day=1)
        end = shift(start, 1)
    elif mode == "last":
        end = tomorrow if include_today else today
        start = shift(end, -amount)
    else:
        start = today if include_today else tomorrow
        end = shift(start, amount)
    return datetime.combine(start, time.min), datetime.combine(end, time.min)


def relative_time_range(spec, local_now):
    """Return [start, end) datetimes for a relative-time filter value."""
    from datetime import timedelta
    if not isinstance(spec, dict):
        raise ValueError("Relative time filter requires a value object.")
    mode = str(spec.get("mode") or "next").lower()
    unit = str(spec.get("unit") or "minutes").lower()
    try:
        amount = max(int(spec.get("amount", 60)), 1)
    except Exception:
        amount = 60
    if mode not in {"last", "next"}:
        raise ValueError(f"Unsupported relative time mode: {mode}")
    if unit not in {"minutes", "hours"}:
        raise ValueError(f"Unsupported relative time unit: {unit}")
    delta = timedelta(minutes=amount) if unit == "minutes" else timedelta(hours=amount)
    return (local_now - delta, local_now) if mode == "last" else (local_now, local_now + delta)


def parse_iso_datetime(value):
    """Parse an ISO date or date-time filter value into a datetime."""
    from datetime import datetime
    text = str(value)
    try:
        return datetime.fromisoformat(text if "T" in text else text + "T00:00:00")
    except Exception:
        try:
            return datetime.fromisoformat(text[:10] + "T00:00:00")
        except Exception:
            raise ValueError(f"Invalid ISO date/datetime value: {value}")
