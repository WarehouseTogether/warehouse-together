"""Matrix pages: one SQL row per cell, edits saved together through save_action.

matrix.sql returns row_key, row_title, col_key, col_title, value and optional
parent_key and editable. Rows and columns appear in the order they first
occur. A row named as other rows' parent_key is a total row: the page shows
the sum of its children and spreads a typed total across them, so only child
cells are ever saved. editable = false makes a read-only reference row.

save_action runs once per changed cell (sql) or once with all cells
(operation), in one transaction: any error rolls back the whole save.
"""

from sqlalchemy import text

from Web.api.sql_rule_common import normalize_rule_sql
from Web.database import db
from Web.page_system.rendering.helpers.form_action_executor import _json_safe_value
from Web.page_system.rendering.helpers.page_runtime import extract_page_parameters
from Web.page_system.timelines import _sql

KEYS = {"sql", "row_heading", "cell", "show_totals", "save_action", "buttons"}
COLUMNS = ("row_key", "row_title", "col_key", "col_title", "value")
CELL_LIMIT = 20000
SAVE_LIMIT = 5000
CELL_TYPES = ("number", "select")


def _validate_cell(cell):
    if not isinstance(cell, dict):
        return ["matrix.cell is required"]
    kind = cell.get("type")
    if kind not in CELL_TYPES:
        return ["matrix.cell.type must be number or select"]
    allowed = {"type", "min", "max", "step"} if kind == "number" else {"type", "options", "lookup_source"}
    errors = [f"matrix.cell.{key} is not a {kind} cell setting" for key in sorted(set(cell) - allowed)]
    if kind == "number":
        for key in ("min", "max", "step"):
            if key in cell and (isinstance(cell[key], bool) or not isinstance(cell[key], (int, float))):
                errors.append(f"matrix.cell.{key} must be a number")
        if isinstance(cell.get("min"), (int, float)) and isinstance(cell.get("max"), (int, float)) and cell["min"] > cell["max"]:
            errors.append("matrix.cell.min must not be above matrix.cell.max")
        if isinstance(cell.get("step"), (int, float)) and not isinstance(cell["step"], bool) and cell["step"] <= 0:
            errors.append("matrix.cell.step must be positive")
    else:
        if "lookup_source" in cell and not str(cell.get("lookup_source") or "").strip():
            errors.append("matrix.cell.lookup_source must name a lookup")
        options = cell.get("options")
        if not isinstance(options, list) or not options:
            errors.append("matrix.cell.options must be a non-empty list")
        else:
            for index, option in enumerate(options):
                if not isinstance(option, dict) or "value" not in option or not str(option.get("label") or "").strip():
                    errors.append(f"matrix.cell.options[{index}] needs a value and a label")
    return errors


def validate(config):
    """Return publish errors for a matrix page; an empty list means valid."""
    from Web.page_system.config_validator import ConfigValidator

    section = config.get("matrix")
    if not isinstance(section, dict):
        return ["Matrix pages require a matrix object"]
    errors = [f"matrix.{key} is not a matrix setting" for key in sorted(set(section) - KEYS)]
    errors.extend(_sql(section.get("sql"), "matrix.sql"))
    errors.extend(_validate_cell(section.get("cell")))
    if not isinstance(section.get("row_heading", ""), str):
        errors.append("matrix.row_heading must be text")
    if not isinstance(section.get("show_totals", False), bool):
        errors.append("matrix.show_totals must be true or false")
    elif section.get("show_totals") and isinstance(section.get("cell"), dict) and section["cell"].get("type") != "number":
        errors.append("matrix.show_totals needs number cells")
    buttons = section.get("buttons", {})
    if not isinstance(buttons, dict):
        errors.append("matrix.buttons must be an object")
    else:
        for key, button in buttons.items():
            path = f"matrix.buttons.{key}"
            if not isinstance(button, dict) or not isinstance(button.get("title"), str) or not button["title"].strip():
                errors.append(f"{path} needs a title")
                continue
            link = button.get("link")
            if not isinstance(link, dict) or not link.get("link_page"):
                errors.append(f"{path} needs a page link")
                continue
            errors.extend(ConfigValidator._validate_link(link, path))
    action = section.get("save_action")
    if action is None:
        errors.append("matrix.save_action is required")
    else:
        errors.extend(ConfigValidator._validate_action(action, "matrix.save_action"))
        if isinstance(action, dict) and action.get("type") not in ("sql", "operation"):
            errors.append("matrix.save_action must be an sql or operation action")
    return errors


def load(config, args):
    """Run matrix.sql read-only and return its cells."""
    params = extract_page_parameters(args, config)
    statement = text(f"SELECT * FROM (\n{normalize_rule_sql(config['matrix']['sql'])}\n) AS matrix_data LIMIT {CELL_LIMIT + 1}")
    with db.engine.connect() as connection, connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '5000ms'")
        result = connection.execute(statement, params)
        keys = list(result.keys())
        missing = [column for column in COLUMNS if column not in keys]
        if missing:
            raise ValueError(f"matrix.sql must return column {', '.join(missing)}")
        rows = [{key: _json_safe_value(value) for key, value in row.items()} for row in result.mappings()]
    return {"cells": rows[:CELL_LIMIT], "truncated": len(rows) > CELL_LIMIT}


def changed_cells(payload):
    """Validate the posted cells: a list of {row_key, col_key, value}."""
    cells = payload.get("cells") if isinstance(payload, dict) else None
    if not isinstance(cells, list) or not cells:
        raise ValueError("There are no changes to save")
    if len(cells) > SAVE_LIMIT:
        raise ValueError(f"Save at most {SAVE_LIMIT} cells at a time")
    clean = []
    for cell in cells:
        if not isinstance(cell, dict) or cell.get("row_key") in (None, "") or cell.get("col_key") in (None, ""):
            raise ValueError("Each change needs a row_key and a col_key")
        value = cell.get("value")
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float, str))):
            raise ValueError("Cell values must be numbers or text")
        clean.append({"row_key": cell["row_key"], "col_key": cell["col_key"], "value": value})
    return clean


def save(config, args, cells, page_name):
    """Apply every changed cell in one transaction; returns the number saved."""
    action = config["matrix"]["save_action"]
    params = extract_page_parameters(args, config)
    try:
        if action.get("type") == "operation":
            from Web.page_system.rendering.helpers.page_operations import execute_page_operation

            # One call with every cell, so the operation controls its own transaction.
            execute_page_operation(action.get("operation"), {**params, "cells": cells}, page_name=page_name, button_id="save_action")
        else:
            statement = text(action["sql"])
            for cell in cells:
                db.session.execute(statement, {**params, **cell})
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return len(cells)


def public_config(config):
    """The config without matrix.sql, for users who cannot edit pages."""
    section = {key: value for key, value in (config.get("matrix") or {}).items() if key != "sql"}
    return {**config, "matrix": section}
