"""Dashboard layouts reference live widget pages. SQL is owned by the widget."""

from time import monotonic

from flask import current_app
from sqlalchemy import text

from Web.api.sql_rule_common import normalize_rule_sql
from Web.database import db
from Web.page_system.access import check_page_access
from Web.page_system.rendering.helpers.page_runtime import extract_page_parameters, normalize_mapping_values

KINDS = ("kpi", "progress", "bar", "line", "donut", "table")
ROW_LIMIT = 100


def validate(config, kind):
    if config.get("type") != kind:
        raise ValueError(f"Expected page type {kind}")
    section = config.get(kind)
    if not isinstance(section, dict):
        raise ValueError(f"Missing {kind} configuration")
    refresh = section.get("refresh", 0)
    if type(refresh) is not int or not (refresh == 0 or 15 <= refresh <= 86400):
        raise ValueError("Refresh must be zero or between 15 and 86400 seconds")
    if kind == "dashboard":
        tiles = section.get("widgets")
        if not isinstance(tiles, list) or len(tiles) > 24:
            raise ValueError("A dashboard can contain up to 24 widgets")
        for tile in tiles:
            if not isinstance(tile, dict) or not isinstance(tile.get("page"), str) or not tile["page"].strip():
                raise ValueError("Each widget needs a page name")
            if tile.get("width", 6) not in (3, 4, 6, 8, 9, 12) or tile.get("height", 1) not in (1, 2, 3):
                raise ValueError("Invalid widget width or height")
        return
    if section.get("kind") not in KINDS:
        raise ValueError("Unknown widget type")
    for key in ("value", "label", "target", "prefix", "suffix", "color", "link", "linkField", "linkParam"):
        if key in section and not isinstance(section[key], str):
            raise ValueError(f"{key} must be text")
    for key in ("warning", "critical"):
        if section.get(key) is not None and type(section[key]) not in (int, float):
            raise ValueError(f"{key} must be a number")
    if section.get("link") and bool(section.get("linkParam")) != bool(section.get("linkField")):
        raise ValueError("Set both the row column and destination parameter, or leave both empty")
    normalize_rule_sql(section.get("sql"))


def query_rows(sql, parameters):
    statement = text(f"SELECT * FROM (\n{normalize_rule_sql(sql)}\n) AS widget_data LIMIT {ROW_LIMIT + 1}")
    # A separate transaction avoids changing the request's ORM session or sharing a failed transaction.
    with db.engine.connect() as connection, connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '2500ms'")
        result = connection.execute(statement, parameters)
        columns = list(result.keys())
        if len(set(columns)) != len(columns):
            raise ValueError("Each column needs a unique alias")
        rows = [normalize_mapping_values(row) for row in result.mappings()]
    return dict(columns=columns, rows=rows[:ROW_LIMIT], truncated=len(rows) > ROW_LIMIT)


def _parameters(args, config):
    values = extract_page_parameters(args, config)
    for key, value in values.items():
        kind = config["parameters"][key].get("type")
        if value is not None and kind in ("integer", "int", "bigint"):
            values[key] = int(value) if value != "" else None
        elif value == "" and kind == "date":
            values[key] = None
    return values


def render(access, config, args, preview=False):
    page = access["page"]
    kind = page.type.lower()
    validate(config, kind)
    params = _parameters(args, config)
    tiles = config["dashboard"]["widgets"] if kind == "dashboard" else [{"page": page.name}]
    results = {}
    deadline = monotonic() + 10
    for tile in tiles:
        name = tile["page"]
        if name in results:
            continue
        try:
            if kind == "dashboard":
                child, error = check_page_access(name)
                if error or child["page"].type.lower() != "widget":
                    results[name] = {"error": "Widget unavailable or access denied."}
                    continue
                definition = child["config"]
                validate(definition, "widget")
                title = child["page"].alias
                values = _parameters(params, definition)
            else:
                definition, title, values = config, page.alias, params
            if monotonic() >= deadline:
                results[name] = {"error": "Dashboard time limit reached."}
                continue
            widget = definition["widget"]
            data = query_rows(widget["sql"], values)
            current_app.json.dumps(data)  # Isolate unsupported result types to this card.
            results[name] = dict(
                title=definition.get("header", {}).get("title") or title,
                widget={key: value for key, value in widget.items() if key != "sql"},
                **data,
            )
        except Exception as exc:
            current_app.logger.warning("Widget %s failed (%s)", name, type(exc).__name__)
            results[name] = {"error": str(exc).split("\n")[0][:240] if preview else "Unable to load this widget."}
    return results
