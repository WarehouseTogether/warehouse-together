"""Filter, sort and page table rows that come from a page operation.

A table page with ``elements.table.source = {"type": "operation", ...}`` gets
its rows from Python instead of SQL. The rows are filtered, sorted and paged
here with the same meaning as the SQL path in ``TableRenderer.apply_filters``
(blank checks, text "like", numeric and date comparisons, relative dates, NULL
never matching a comparison, NULLs last when ascending), so the table front end
sees no difference between the two.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from Web.page_system.table_filters import (
    column_filter_conditions,
    local_naive_now,
    parse_iso_datetime,
    relative_date_range,
    relative_time_range,
)

DATE_TYPES = ("date", "time", "timestamp")
NUMERIC_TYPES = ("int", "numeric", "decimal", "float", "double", "real", "bigint", "smallint", "money")
_DATE_ALIASES = {
    "is-exactly": "on-date",
    "on": "on-date",
    "not-equal-to": "not-on-date",
    "not-on": "not-on-date",
    "on-or-after": "on-or-after-date",
    "on-or-before": "on-or-before-date",
    "between": "between-dates",
}
_DATE_FILTERS = {
    "on-date", "not-on-date", "on-datetime", "not-on-datetime", "on-or-after-date", "on-or-after-time",
    "on-or-before-date", "on-or-before-time", "between-dates", "between-times",
}
_COMPARE = {
    "more-than": lambda a, b: a > b,
    "less-than": lambda a, b: a < b,
    "equal-to": lambda a, b: a == b,
    "not-equal-to": lambda a, b: a != b,
}

Predicate = Callable[[Any], bool]


def operation_rows(result: Any) -> List[Dict[str, Any]]:
    """Accept a list of row dicts or ``{"rows": [...]}`` from an operation."""
    rows = result.get("rows") if isinstance(result, Mapping) else result
    if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
        raise ValueError("The table's source operation must return a list of rows or {\"rows\": [...]}")
    return [dict(row) for row in rows]


def as_text(value: Any) -> Optional[str]:
    """Text as Postgres would cast it (``CAST(x AS TEXT)``); None stays None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)
    return str(value)


def _as_number(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _as_datetime(value: Any, tzinfo: Any) -> Optional[datetime]:
    if isinstance(value, str):
        if not value.strip():
            return None
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            try:
                value = parse_iso_datetime(value.strip())
            except ValueError:
                return None
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = (value.astimezone(tzinfo) if tzinfo else value).replace(tzinfo=None)
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    return None


def _like(pattern: str) -> "re.Pattern[str]":
    """Compile a SQL ILIKE pattern (``%``, ``_``, backslash escape)."""
    parts, escaped = [], False
    for char in pattern:
        if escaped:
            parts.append(re.escape(char))
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "%":
            parts.append(".*")
        elif char == "_":
            parts.append(".")
        else:
            parts.append(re.escape(char))
    return re.compile("".join(parts), re.DOTALL | re.IGNORECASE)


def _condition(column_type: str, condition: Mapping[str, Any], local_now: datetime, tzinfo: Any) -> Optional[Predicate]:
    """A row-value predicate for one condition, or None when it has no value."""
    kind = condition.get("type")
    value = condition.get("value")
    is_date = any(t in column_type for t in DATE_TYPES)
    is_numeric = any(t in column_type for t in NUMERIC_TYPES)

    if kind in ("is-blank", "is-not-blank"):
        def blank(v: Any) -> bool:
            text = as_text(v)
            return text is None or not text.strip()
        return blank if kind == "is-blank" else (lambda v: not blank(v))

    if is_date:
        kind = _DATE_ALIASES.get(kind, kind)

    def in_range(start: datetime, end: datetime) -> Predicate:
        def check(v: Any) -> bool:
            moment = _as_datetime(v, tzinfo)
            return moment is not None and start <= moment < end
        return check

    def compare_date(test: Callable[[datetime], bool]) -> Predicate:
        def check(v: Any) -> bool:
            moment = _as_datetime(v, tzinfo)
            return moment is not None and test(moment)
        return check

    if is_date and kind in ("relative-date", "relative-time"):
        if kind == "relative-time":
            return in_range(*relative_time_range(value, local_now))
        return in_range(*relative_date_range(value, local_now.date()))

    if is_date and kind in _DATE_FILTERS:
        if kind in ("between-dates", "between-times"):
            if not isinstance(value, dict):
                raise ValueError("'between' requires value object {from, to}")
            if not value.get("from") or not value.get("to"):
                raise ValueError("'between' requires both 'from' and 'to'")
            start, end = parse_iso_datetime(value["from"]), parse_iso_datetime(value["to"])
            if kind == "between-dates":
                start = datetime.combine(start.date(), datetime.min.time())
                end = datetime.combine(end.date(), datetime.min.time()) + timedelta(days=1)
            return in_range(start, end)
        if not isinstance(value, str) or not value.strip():
            return None
        moment = parse_iso_datetime(value.strip())
        day = datetime.combine(moment.date(), datetime.min.time())
        next_day = day + timedelta(days=1)
        return {
            "on-date": in_range(day, next_day),
            "not-on-date": compare_date(lambda m: m < day or m >= next_day),
            "on-datetime": compare_date(lambda m: m == moment),
            "not-on-datetime": compare_date(lambda m: m != moment),
            "on-or-after-date": compare_date(lambda m: m >= day),
            "on-or-after-time": compare_date(lambda m: m >= moment),
            "on-or-before-date": compare_date(lambda m: m < next_day),
            "on-or-before-time": compare_date(lambda m: m <= moment),
        }[kind]

    if value is None or (isinstance(value, str) and not value.strip()):
        return None

    if is_numeric and kind in _COMPARE:
        test, target = _COMPARE[kind], _as_number(value)
        if target is None:
            raise ValueError(f"'{value}' is not a number")
        return lambda v: _as_number(v) is not None and test(_as_number(v), target)

    if kind in ("is-like", "is-not-like"):
        pattern = _like(f"%{value}%")
        if kind == "is-like":
            return lambda v: as_text(v) is not None and bool(pattern.fullmatch(as_text(v)))
        return lambda v: as_text(v) is not None and not pattern.fullmatch(as_text(v))
    if kind == "is-exactly":
        return lambda v: as_text(v) == str(value)
    if kind == "not-equal-to":
        return lambda v: as_text(v) is not None and as_text(v) != str(value)
    if kind in _COMPARE:
        # The SQL path compares the column with the value as given: dates as
        # dates, numbers as numbers, anything else as text.
        test = _COMPARE[kind]

        def compare(v: Any) -> bool:
            if v is None:
                return False
            if is_date:
                left, right = _as_datetime(v, tzinfo), _as_datetime(value, None)
            else:
                left, right = _as_number(v), _as_number(value)
                if left is None or right is None:
                    left, right = as_text(v), str(value)
            return left is not None and right is not None and test(left, right)
        return compare

    raise ValueError(f"Unsupported filter type: {kind}")


def filter_rows(
    rows: List[Dict[str, Any]],
    columns: Mapping[str, Any],
    filters: Any,
    *,
    timezone: str = "UTC",
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Keep the rows matching the table's column filters (same JSON as the SQL path)."""
    if isinstance(filters, str):
        if not filters.strip():
            return rows
        try:
            filters = json.loads(filters)
        except json.JSONDecodeError:
            raise ValueError("Filters must be a valid JSON string or a dictionary.")
    if not isinstance(filters, dict):
        raise ValueError("Filters must be a dictionary after parsing JSON.")

    try:
        from zoneinfo import ZoneInfo
        tzinfo = ZoneInfo(timezone) if isinstance(timezone, str) and timezone.strip() else None
    except Exception:
        tzinfo = None
    local_now = local_naive_now(timezone, now)

    checks: List[Tuple[str, str, List[Predicate]]] = []
    for raw_column, raw_filter in filters.items():
        column = str(raw_column)
        if column not in columns or not isinstance(raw_filter, dict):
            continue
        column_cfg = columns.get(column) or {}
        column_type = str(column_cfg.get("type", "") if isinstance(column_cfg, Mapping) else "").lower()
        operator, conditions = column_filter_conditions(raw_filter)
        is_group = "conditions" in raw_filter
        predicates = []
        for condition in conditions:
            predicate = _condition(column_type, condition, local_now, tzinfo)
            if predicate is None:
                if is_group:
                    raise ValueError("Every condition in a column filter must have a value")
                continue
            predicates.append(predicate)
        if predicates:
            # A legacy single condition and an "and" group both need every predicate.
            checks.append((column, operator if is_group else "and", predicates))

    def keep(row: Mapping[str, Any]) -> bool:
        for column, operator, predicates in checks:
            value = row.get(column)
            results = (predicate(value) for predicate in predicates)
            if not (any(results) if operator == "or" else all(results)):
                return False
        return True

    return [row for row in rows if keep(row)]


def _sort_key(value: Any) -> Tuple[int, Any]:
    if isinstance(value, bool):
        return (3, int(value))
    if isinstance(value, (int, float, Decimal)):
        return (0, Decimal(str(value)))
    if isinstance(value, datetime):
        return (1, value if value.tzinfo is None else value.astimezone(dt_timezone.utc).replace(tzinfo=None))
    if isinstance(value, date):
        return (1, datetime.combine(value, datetime.min.time()))
    return (2, as_text(value) or "")


def sort_rows(rows: List[Dict[str, Any]], column: str, direction: str = "asc") -> List[Dict[str, Any]]:
    """Order like Postgres: NULLs last when ascending, first when descending."""
    present = [row for row in rows if row.get(column) is not None]
    missing = [row for row in rows if row.get(column) is None]
    descending = direction == "desc"
    present.sort(key=lambda row: _sort_key(row.get(column)), reverse=descending)
    return missing + present if descending else present + missing


def page_rows(
    rows: List[Dict[str, Any]],
    columns: Mapping[str, Any],
    *,
    filters: Any = None,
    order_column_index: Optional[int] = None,
    order_direction: str = "asc",
    start: int = 0,
    length: int = 10,
    timezone: str = "UTC",
    now: Optional[datetime] = None,
) -> Tuple[int, List[Dict[str, Any]]]:
    """Return (total after filtering, the requested page of rows)."""
    if filters:
        rows = filter_rows(rows, columns, filters, timezone=timezone, now=now)
    names = list(columns.keys())
    if order_column_index is not None and 0 <= order_column_index < len(names):
        rows = sort_rows(rows, names[order_column_index], order_direction)
    start = max(int(start or 0), 0)
    page = rows[start:] if length is None or length < 0 else rows[start:start + length]
    return len(rows), page


def search_columns(table: Mapping[str, Any]) -> List[str]:
    """The configured ``search_columns`` that name real columns."""
    names = table.get("search_columns")
    columns = table.get("columns") or {}
    if not isinstance(names, list):
        return []
    return [name for name in names if isinstance(name, str) and name in columns]


def search_rows(rows: List[Dict[str, Any]], names: List[str], term: str) -> List[Dict[str, Any]]:
    """Rows where any named column contains ``term`` (case-insensitive), as the SQL ILIKE path."""
    needle = (term or "").strip().lower()
    if not needle or not names:
        return rows
    return [row for row in rows if any(needle in (as_text(row.get(name)) or "").lower() for name in names)]
