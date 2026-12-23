"""Timeline pages: lanes and items read with page SQL, writes through page actions.

The SQL returns agreed column names, so the page needs no field mapping:
lanes_sql returns id, title and optional group_title; items_sql returns id,
lane_id, start_at, end_at, title and optional subtitle, status, locked and
link_page. A null lane_id puts an item in the Unassigned row. A true locked
stops the item being dragged or resized. link_page is the page to open for that
item in place of item_link.link_page, with item_link's parameters (item_link
may then leave out link_page). The page binds :range_start and :range_end for
the visible day or week, plus the page parameters.

Links, buttons and move_action read the row: an item's own columns, or an empty
slot's lane_id, start_at and end_at. Both also have start_local and end_local
(for datetime fields), date and week_start (the Monday of the week shown). With
nothing selected the row has date and week_start.

The URL holds the date (?date=YYYY-MM-DD, or ?day= as dashboards pass it) and
the view (?view=day or week).
"""

import re
from datetime import datetime, timedelta

from sqlalchemy import text

from Web.api.sql_rule_common import normalize_rule_sql
from Web.database import db
from Web.page_system.rendering.helpers.form_action_executor import _json_safe_value
from Web.page_system.rendering.helpers.page_runtime import extract_page_parameters

KEYS = {
    "lanes_sql",
    "items_sql",
    "lane_heading",
    "day_start",
    "day_end",
    "default_view",
    "status_values",
    "summary",
    "item_link",
    "create_link",
    "move_action",
    "buttons",
}
MOVE_ACTION_ID = "move_action"
OPEN_MODES = ("direct", "modal", "side")
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$|^24:00$")
LANE_LIMIT = 500
ITEM_LIMIT = 2000
SUMMARY_LIMIT = 500
MAX_RANGE = timedelta(days=8)
COLUMNS = {
    "lanes_sql": ("id", "title"),
    "items_sql": ("id", "lane_id", "start_at", "end_at", "title"),
    "summary": ("start_at", "value"),
}


def _minutes(value):
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _sql(value, path):
    if not isinstance(value, str) or not value.strip():
        return [f"{path} is required"]
    try:
        normalize_rule_sql(value)
    except ValueError as exc:
        return [f"{path}: {exc}"]
    return []


def _link(value, path, page_required=True):
    if not isinstance(value, dict):
        return [f"{path} must be an object"]
    errors = []
    page = value.get("link_page")
    if (page_required or page is not None) and (not isinstance(page, str) or not page.strip()):
        errors.append(f"{path}.link_page is required")
    if value.get("open_mode", "direct") not in OPEN_MODES:
        errors.append(f"{path}.open_mode must be direct, modal or side")
    if not isinstance(value.get("parameters", {}), dict):
        errors.append(f"{path}.parameters must be an object")
    return errors


def validate(config):
    """Return publish errors for a timeline page; an empty list means valid."""
    from Web.page_system.config_validator import ConfigValidator

    section = config.get("timeline")
    if not isinstance(section, dict):
        return ["Timeline pages require a timeline object"]
    errors = [f"timeline.{key} is not a timeline setting" for key in sorted(set(section) - KEYS)]
    for key in ("lanes_sql", "items_sql"):
        errors.extend(_sql(section.get(key), f"timeline.{key}"))
    if not isinstance(section.get("lane_heading", ""), str):
        errors.append("timeline.lane_heading must be text")
    times = {}
    for key, default in (("day_start", "06:00"), ("day_end", "18:00")):
        value = section.get(key, default)
        if not isinstance(value, str) or not TIME_PATTERN.match(value):
            errors.append(f"timeline.{key} must be HH:MM")
        else:
            times[key] = _minutes(value)
    if len(times) == 2 and times["day_start"] >= times["day_end"]:
        errors.append("timeline.day_start must be before timeline.day_end")
    if section.get("default_view", "day") not in ("day", "week"):
        errors.append("timeline.default_view must be day or week")
    if "status_values" in section:
        errors.extend(ConfigValidator._validate_status_values(section["status_values"], "timeline.status_values"))
    if "summary" in section:
        summary = section["summary"]
        if not isinstance(summary, dict):
            errors.append("timeline.summary must be an object")
        else:
            if not isinstance(summary.get("title"), str) or not summary["title"].strip():
                errors.append("timeline.summary.title is required")
            errors.extend(_sql(summary.get("sql"), "timeline.summary.sql"))
            errors.extend(f"timeline.summary.{key} is not a summary setting" for key in sorted(set(summary) - {"title", "sql"}))
    for key in ("item_link", "create_link"):
        if key in section:
            # An item can name its own page in a link_page column.
            errors.extend(_link(section[key], f"timeline.{key}", page_required=key != "item_link"))
    if "move_action" in section:
        action = section["move_action"]
        errors.extend(ConfigValidator._validate_action(action, "timeline.move_action"))
        if isinstance(action, dict) and action.get("type") not in ("sql", "operation"):
            errors.append("timeline.move_action must be an sql or operation action")
    buttons = section.get("buttons", {})
    if not isinstance(buttons, dict):
        errors.append("timeline.buttons must be an object")
    else:
        for key, button in buttons.items():
            path = f"Timeline button '{key}'"
            if key == MOVE_ACTION_ID:
                errors.append(f"{path}: this name is reserved for move_action")
            elif not isinstance(button, dict):
                errors.append(f"{path} must be an object")
            else:
                if not isinstance(button.get("title"), str) or not button["title"].strip():
                    errors.append(f"{path}: title is required")
                if button.get("action") is not None:
                    errors.extend(ConfigValidator._validate_action(button["action"], path))
                if button.get("link") is not None:
                    errors.extend(_link(button["link"], f"{path}.link"))
                if button.get("action") is None and button.get("link") is None:
                    errors.append(f"{path}: needs a link or an action")
    return errors


def _parse_time(value, name):
    try:
        raw = str(value or "").strip()
        parsed = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError:
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        raise ValueError(f"{name} must be an ISO-8601 date-time with a time zone")
    return parsed


def requested_range(args):
    """The visible range the browser asked for, as aware datetimes."""
    start = _parse_time(args.get("range_start"), "range_start")
    end = _parse_time(args.get("range_end"), "range_end")
    if end <= start or end - start > MAX_RANGE:
        raise ValueError("The range must be positive and at most 8 days")
    return start, end


def _query(connection, sql, params, limit, columns, name):
    statement = text(f"SELECT * FROM (\n{normalize_rule_sql(sql)}\n) AS timeline_data LIMIT {limit + 1}")
    result = connection.execute(statement, params)
    keys = list(result.keys())
    missing = [column for column in columns if column not in keys]
    if missing:
        raise ValueError(f"{name} must return column {', '.join(missing)}")
    rows = [{key: _json_safe_value(value) for key, value in row.items()} for row in result.mappings()]
    return rows[:limit], len(rows) > limit


def load(config, args):
    """Run the timeline's read SQL in one read-only transaction."""
    section = config["timeline"]
    params = extract_page_parameters(args, config)
    params["range_start"], params["range_end"] = requested_range(args)
    with db.engine.connect() as connection, connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '5000ms'")
        lanes, lanes_cut = _query(connection, section["lanes_sql"], params, LANE_LIMIT, COLUMNS["lanes_sql"], "lanes_sql")
        items, items_cut = _query(connection, section["items_sql"], params, ITEM_LIMIT, COLUMNS["items_sql"], "items_sql")
        summary = None
        if section.get("summary"):
            summary, _ = _query(
                connection, section["summary"]["sql"], params, SUMMARY_LIMIT, COLUMNS["summary"], "summary.sql"
            )
    return {"lanes": lanes, "items": items, "summary": summary, "truncated": lanes_cut or items_cut}


def public_config(config):
    """The config without read SQL, for users who cannot edit pages."""
    section = dict(config.get("timeline") or {})
    section.pop("lanes_sql", None)
    section.pop("items_sql", None)
    if isinstance(section.get("summary"), dict):
        section["summary"] = {key: value for key, value in section["summary"].items() if key != "sql"}
    return {**config, "timeline": section}
