"""Record pages: one thing (a wave, an order, a shipment) with its facts, progress, actions and lists.

The ``record`` block:

- ``sql`` or ``source`` loads one row, as a table's do. A source operation returns the row, or None.
- ``title`` is the heading, such as ``"Order {record.id}"``; ``not_found`` is shown when there is no row.
- ``refresh`` reloads the page every so many seconds, while ``refresh_when`` (a condition) is true if it is given.
- ``fields`` are the facts shown, set up like table columns.
- ``steps`` is ``{field, items: [{title, values}]}``. A value in no step highlights nothing.
- ``buttons`` are table buttons without row selection.
- ``sections`` is a list of ``{title, page, parameters}``: Table or Form pages shown as tabs.

The row may hold more than ``fields`` shows. All of it can be used by the page's conditions (source ``record``),
values (``{"type": "record_field", "value": "status"}``) and text (``{record.status}``), and by the pages in its
sections. A button that uses the record is hidden when its page is opened on its own.

A button in a section names the record page and its parameters. The server checks both and loads the row itself;
it never uses record values sent by the browser.
"""

from sqlalchemy import text

from Web.api.sql_rule_common import normalize_rule_sql
from Web.database import db
from Web.page_system.rendering.helpers.form_action_executor import _json_safe_value
from Web.page_system.rendering.helpers.page_runtime import extract_page_parameters

KEYS = {"sql", "source", "title", "not_found", "refresh", "refresh_when", "fields", "steps", "buttons", "sections"}
SECTION_KEYS = {"title", "page", "parameters"}
SECTION_SOURCES = ("url_param", "literal", "record_field")
SECTION_PAGE_TYPES = ("table", "form", "newform")
NOT_FOUND = "This record was not found."


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _validate_steps(steps):
    if not isinstance(steps, dict) or not _text(steps.get("field")) or not isinstance(steps.get("items"), list) or not steps["items"]:
        return ['record.steps must be {"field": "<name>", "items": [{"title", "values"}]}']
    errors, seen = [], {}
    for index, item in enumerate(steps["items"]):
        path = f"record.steps.items[{index}]"
        if not isinstance(item, dict) or not _text(item.get("title")):
            errors.append(f"{path}.title is required")
            continue
        values = item.get("values")
        if not isinstance(values, list) or not values or any(not isinstance(v, (str, int, float)) for v in values):
            errors.append(f"{path}.values must be a list of field values")
            continue
        for value in values:
            if str(value) in seen:
                errors.append(f"{path}: '{value}' is already in {seen[str(value)]}")
            seen[str(value)] = item["title"]
    return errors


def _validate_sections(sections, parameters):
    if not isinstance(sections, list):
        return ["record.sections must be a list"]
    errors, pages = [], set()
    for index, section in enumerate(sections):
        path = f"record.sections[{index}]"
        if not isinstance(section, dict):
            errors.append(f"{path} must be an object")
            continue
        errors.extend(f"{path}.{key} is not a section setting" for key in sorted(set(section) - SECTION_KEYS))
        for key in ("title", "page"):
            if not _text(section.get(key)):
                errors.append(f"{path}.{key} is required")
        if section.get("page") in pages:
            errors.append(f"{path}: page '{section['page']}' is already in a section")
        pages.add(section.get("page"))
        mappings = section.get("parameters", {})
        if not isinstance(mappings, dict):
            errors.append(f"{path}.parameters must be an object")
            continue
        for name, mapping in mappings.items():
            kind = mapping.get("type") if isinstance(mapping, dict) else None
            if kind not in SECTION_SOURCES or "value" not in mapping:
                errors.append(f"{path}.parameters.{name} must be {{type, value}} with type " + ", ".join(SECTION_SOURCES))
            elif kind == "url_param" and mapping["value"] not in parameters:
                errors.append(f"{path}.parameters.{name}: unknown URL parameter '{mapping['value']}'")
    return errors


def validate(config):
    """Return publish errors for a record page; an empty list means valid."""
    from Web.page_system.conditions import ANY_FIELD, validate_behavior
    from Web.page_system.config_validator import ConfigValidator

    section = config.get("record")
    if not isinstance(section, dict):
        return ["Record pages require a record object"]
    parameters = config.get("parameters") if isinstance(config.get("parameters"), dict) else {}
    errors = [f"record.{key} is not a record setting" for key in sorted(set(section) - KEYS)]

    errors.extend(ConfigValidator._validate_table_source(section, "record"))
    if "source" not in section:
        if not _text(section.get("sql")):
            errors.append("record needs sql or source")
        else:
            try:
                normalize_rule_sql(section["sql"])
            except ValueError as exc:
                errors.append(f"record.sql: {exc}")
    for key in ("title", "not_found"):
        if key in section:
            if not _text(section[key]):
                errors.append(f"record.{key} must be text")
            else:
                errors.extend(ConfigValidator._validate_message_template(section[key], f"record.{key}"))

    refresh = section.get("refresh", 0)
    if type(refresh) is not int or not (refresh == 0 or 5 <= refresh <= 86400):
        errors.append("record.refresh must be 0 (off) or 5 to 86400 seconds")
    sources = {"record": ANY_FIELD, "params": set(parameters)}
    if "refresh_when" in section:
        if not refresh:
            errors.append("record.refresh_when needs record.refresh")
        errors.extend(validate_behavior({"visible_when": section["refresh_when"]}, sources, "record.refresh_when"))

    fields = section.get("fields", {})
    if not isinstance(fields, dict):
        errors.append("record.fields must be an object")
    else:
        for name, field in fields.items():
            errors.extend(ConfigValidator._validate_column(field, f"Record field '{name}'"))
    if "steps" in section:
        errors.extend(_validate_steps(section["steps"]))

    buttons = section.get("buttons", {})
    if not isinstance(buttons, dict):
        errors.append("record.buttons must be an object")
    else:
        for key, button in buttons.items():
            path = f"Record button '{key}'"
            if not isinstance(button, dict):
                errors.append(f"{path} must be an object")
                continue
            if not _text(button.get("title")):
                errors.append(f"{path}: title is required")
            action, link = button.get("action"), button.get("link")
            if action is not None:
                errors.extend(ConfigValidator._validate_action(action, path))
                if isinstance(action, dict) and action.get("selection", "none") != "none":
                    errors.append(f"{path}: a record page has no rows to select; use selection 'none'")
            if link is not None:
                errors.extend(ConfigValidator._validate_link(link, path) if isinstance(link, dict) else [f"{path}: link must be an object"])
            if action is None and not (isinstance(link, dict) and link.get("link_page")):
                errors.append(f"{path}: needs a link or an action")
            errors.extend(validate_behavior(button, sources, path))
    errors.extend(_validate_sections(section.get("sections", []), parameters))
    return errors


def load(config, args, page_name):
    """The page's row as JSON-safe values, or None when there is no such record."""
    section = config["record"]
    params = extract_page_parameters(args, config)
    source = section.get("source")
    if isinstance(source, dict):
        from Web.page_system.rendering.helpers.page_operations import execute_page_operation

        row = execute_page_operation(source.get("operation"), params, page_name=page_name, button_id="source")
        if row is not None and not isinstance(row, dict):
            raise ValueError("The record's source operation must return an object")
        return None if row is None else _json_safe_value(row)

    from Web.page_system.rendering.helpers.param_utils import current_user_binds

    statement = text(f"SELECT * FROM (\n{normalize_rule_sql(section['sql'])}\n) AS record_data LIMIT 2")
    with db.engine.connect() as connection, connection.begin():
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '5000ms'")
        rows = [dict(row) for row in connection.execute(statement, {**params, **current_user_binds()}).mappings()]
    if len(rows) > 1:
        raise ValueError("The record's query returned more than one row")
    return _json_safe_value(rows[0]) if rows else None


def section_parameters(section, params, record):
    """The URL parameters a section's page is opened with. Mirrored by gui/src/modules/RecordPage.tsx."""
    from Web.page_system.conditions import _scalar

    values = {}
    for name, mapping in (section.get("parameters") or {}).items():
        kind, value = mapping.get("type"), mapping.get("value")
        if kind == "url_param":
            value = params.get(value)
        elif kind == "record_field":
            value = (record or {}).get(value)
        text_value = _scalar(value)
        if text_value:
            values[name] = text_value
    return values


def for_section(page_name, reference, args):
    """The record a section's action belongs to, as ``(row, None)`` or ``(None, error response)``.

    ``reference`` is ``{"page", "params"}`` from the browser. The user must be able to open that record page, the
    page must be one of its sections, and the section must have been opened for that same record.
    """
    from flask import jsonify

    from Web.page_system.access import check_page_access

    refused = jsonify(error="This action does not belong to that record."), 400
    params = reference.get("params") if isinstance(reference, dict) else None
    if not isinstance(params, dict) or not _text(reference.get("page")):
        return None, refused
    access, error = check_page_access(reference["page"])
    if error:
        return None, error
    if str(access["page"].type or "").lower() != "record":
        return None, refused
    config = access["config"]
    section = next((s for s in config["record"].get("sections") or [] if s.get("page") == page_name), None)
    if section is None:
        return None, refused
    row = load(config, params, reference["page"])
    if row is None:
        return None, (jsonify(error=config["record"].get("not_found") or NOT_FOUND), 404)
    expected = section_parameters(section, params, row)
    if any(args.get(name, "") != expected.get(name, "") for name in section.get("parameters") or {}):
        return None, refused
    return row, None


def public_config(config):
    """The config without its read SQL, for users who cannot edit pages."""
    return {**config, "record": {key: value for key, value in (config.get("record") or {}).items() if key != "sql"}}
