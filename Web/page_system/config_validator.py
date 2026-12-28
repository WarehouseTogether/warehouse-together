"""
Configuration Validator

Validates page configurations for correctness and safety.
"""

import json
from typing import Dict, Any, List, Tuple
import re
import math
from datetime import date

from Web.page_system.rendering.helpers.param_utils import DATE_WORDS


CODE_LANGUAGES = ("text", "sql", "json", "python")
# Placeholders allowed in on_success.message / on_success.copy, e.g. "{result.raw_key}".
MESSAGE_NAMESPACES = ("result", "form", "row", "params", "record")
# Binds set by the server for every page SQL statement; never page parameters.
RESERVED_BINDS = ("current_user_id", "current_user_email")
# Form elements that show something but are not submitted inputs.
DISPLAY_TYPES = ("header", "alert", "button", "image", "label_preview")


# Where a link's target page can come from, as for link parameters.
LINK_PAGE_SOURCES = ("table_column", "form_field", "url_param", "action_result")
APP_ROUTE = re.compile(r"^#/[A-Za-z0-9_\-./]*(\?[A-Za-z0-9_\-.~%=&+,:]*)?$")


def is_app_route(value) -> bool:
    """True for a hash route inside this app, such as "#/admin/pages?type=label"."""
    return isinstance(value, str) and bool(APP_ROUTE.match(value)) and "//" not in value and ".." not in value


def _is_date_default(value) -> bool:
    """True for no default, an ISO date (or date-time) or a word such as "today"."""
    if value in (None, "") or value in DATE_WORDS:
        return True
    try:
        date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return False
    return True


class ConfigValidator:
    """Validates page configurations"""

    @staticmethod
    def validate_config(config: Dict[str, Any], page_type: str = "") -> Tuple[bool, List[str]]:
        """
        Validate a page configuration

        Args:
            config: Page configuration dict

        Returns:
            Tuple of (is_valid, list_of_errors)
        """
        errors = []

        # Check basic structure
        if not isinstance(config, dict):
            errors.append("Config must be a dictionary")
            return False, errors

        if not config:
            return False, ["Page configuration cannot be empty"]
        kind = str(page_type or config.get("type") or "").lower()
        if kind in ("dashboard", "widget"):
            from Web.page_system.dashboards import validate
            try:
                validate(config, kind)
            except ValueError as exc:
                errors.append(str(exc))
        if kind == "timeline":
            from Web.page_system.timelines import validate as validate_timeline
            errors.extend(validate_timeline(config))
        if kind == "record":
            from Web.page_system.records import validate as validate_record
            errors.extend(validate_record(config))
        if kind == "agent":
            from Web.page_system.agents import validate as validate_agent
            errors.extend(validate_agent(config))
        if kind == "matrix":
            from Web.page_system.matrices import validate as validate_matrix
            errors.extend(validate_matrix(config))
        if kind == "builtin":
            from Web.page_system.operations import BUILTIN_SCREENS
            section = config.get("builtin")
            if not isinstance(section, dict) or section.get("screen") not in BUILTIN_SCREENS:
                errors.append("Built-in pages require builtin.screen, one of: " + ", ".join(BUILTIN_SCREENS))
        if kind in ("form", "newform", "classic") and "form_structure" not in config:
            errors.append("Form pages require form_structure")
        if kind == "table" and (not isinstance(config.get("elements"), dict) or "table" not in config["elements"]):
            errors.append("Table pages require elements.table")

        for key in ("action_sql", "action_rest", "on_success_forward", "on_success_modal_refresh", "actions"):
            if key in config:
                errors.append(f"{key} is obsolete; put actions on buttons using action and action.on_success")

        serializable, serialization_error = ConfigValidator.validate_json_serializable(config)
        if not serializable:
            return False, [f"Config must contain valid JSON values: {serialization_error}"]

        # Validate header
        if "header" in config:
            if not isinstance(config["header"], dict):
                errors.append("header must be a dictionary")
            elif "title" in config["header"] and not isinstance(config["header"]["title"], str):
                errors.append("header.title must be a string")

        # Validate parameters
        if "parameters" in config:
            if not isinstance(config["parameters"], dict):
                errors.append("parameters must be a dictionary")
            else:
                for param_name, param_config in config["parameters"].items():
                    # Validate parameter name
                    if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', param_name):
                        errors.append(f"Invalid parameter name '{param_name}' - must match [A-Za-z_][A-Za-z0-9_]*")
                    if param_name in RESERVED_BINDS:
                        errors.append(f"Parameter '{param_name}' is set by the server; remove it from parameters")

                    # Validate parameter config
                    if not isinstance(param_config, dict):
                        errors.append(f"Parameter '{param_name}' config must be a dictionary")
                    elif "type" not in param_config:
                        errors.append(f"Parameter '{param_name}' missing 'type'")
                    elif param_config["type"] not in [
                        "string",
                        "number",
                        "date",
                        "boolean",
                        "int",
                        "integer",
                        "float",
                        "decimal",
                        "bigint",
                    ]:
                        errors.append(f"Parameter '{param_name}' has invalid type '{param_config['type']}'")
                    if isinstance(param_config, dict):
                        default = param_config.get("default")
                        if param_config.get("type") == "date" and not _is_date_default(default):
                            errors.append(f"Parameter '{param_name}' default must be a date or one of {', '.join(DATE_WORDS)}")
                        # Optional filter controls shown above table, timeline, matrix and dashboard pages.
                        sort_order = param_config.get("sort_order")
                        if sort_order is not None and (isinstance(sort_order, bool) or not isinstance(sort_order, (int, float))):
                            errors.append(f"Parameter '{param_name}' sort_order must be a number")
                        if "label" in param_config and not isinstance(param_config["label"], str):
                            errors.append(f"Parameter '{param_name}' label must be text")
                        if "options" in param_config and "lookup_source" in param_config:
                            errors.append(f"Parameter '{param_name}' needs options or lookup_source, not both")
                        options = param_config.get("options")
                        if options is not None and (
                            not isinstance(options, list)
                            or not options
                            or any(not isinstance(o, dict) or "value" not in o or "label" not in o for o in options)
                        ):
                            errors.append(f"Parameter '{param_name}' options must be a list of {{value, label}}")
                        source = param_config.get("lookup_source")
                        if source is not None and (not isinstance(source, str) or not source.strip()):
                            errors.append(f"Parameter '{param_name}' lookup_source must be a lookup source code")
                        if ("options" in param_config or "lookup_source" in param_config) and not param_config.get("label"):
                            errors.append(f"Parameter '{param_name}' needs a label to show as a filter")

        # Validate form_structure
        if "form_structure" in config:
            if not isinstance(config["form_structure"], list):
                errors.append("form_structure must be a list")
            else:
                errors.extend(ConfigValidator._validate_form_structure(config["form_structure"]))
                errors.extend(ConfigValidator._validate_layout(config.get("form_layout"), config["form_structure"]))
                names = {
                    f.get("name")
                    for f in config["form_structure"]
                    if isinstance(f, dict) and isinstance(f.get("name"), str)
                }

                def check_references(value, path):
                    if isinstance(value, dict):
                        kind, source = value.get("type"), value.get("value")
                        if kind == "form_field" and isinstance(source, str) and source not in names:
                            errors.append(f"{path}: unknown form field '{source}'")
                        if (
                            kind == "url_param"
                            and isinstance(source, str)
                            and source not in (config.get("parameters") or {})
                        ):
                            errors.append(f"{path}: unknown URL parameter '{source}'")
                        for key, item in value.items():
                            check_references(item, f"{path}.{key}")
                    elif isinstance(value, list):
                        for index, item in enumerate(value):
                            check_references(item, f"{path}[{index}]")

                check_references(config["form_structure"], "form_structure")
                errors.extend(ConfigValidator._validate_password_use(config["form_structure"]))

        # Validate UI settings
        if "ui" in config:
            if not isinstance(config["ui"], dict):
                errors.append("ui must be a dictionary")
            elif "modal_min_width" in config["ui"]:
                if not isinstance(config["ui"]["modal_min_width"], int):
                    errors.append("ui.modal_min_width must be an integer")

        if "load_source" in config:
            source = config["load_source"]
            if (
                not isinstance(source, dict)
                or source.get("type") != "operation"
                or set(source) - {"type", "operation"}
                or not isinstance(source.get("operation"), str)
                or not source["operation"].strip()
            ):
                errors.append('load_source must be {"type": "operation", "operation": "<name>"}')
            if isinstance(config.get("load_sql"), str) and config["load_sql"].strip():
                errors.append("Set load_sql or load_source, not both")

        # Validate SQL
        if "load_sql" in config:
            if not isinstance(config["load_sql"], str):
                errors.append("load_sql must be a string")
        # SQL is previewed through the existing query tools. Regex/parenthesis
        # counting is not a SQL parser (comments and quoted strings break it).

        elements = config.get("elements", {})
        if not isinstance(elements, dict):
            errors.append("elements must be an object")
        elif "table" in elements:
            table = elements["table"]
            if not isinstance(table, dict):
                errors.append("elements.table must be an object")
            else:
                for key in ("columns", "buttons"):
                    if not isinstance(table.get(key, {}), dict):
                        errors.append(f"elements.table.{key} must be an object")
                if not isinstance(table.get("sql", ""), str):
                    errors.append("elements.table.sql must be a string")
                errors.extend(ConfigValidator._validate_table_source(table))
                for key in ("export", "select_all"):
                    if key in table and not isinstance(table[key], bool):
                        errors.append(f"elements.table.{key} must be true or false")
                if "search_columns" in table:
                    names = table["search_columns"]
                    columns = table.get("columns") if isinstance(table.get("columns"), dict) else {}
                    if not isinstance(names, list) or any(not isinstance(n, str) or n not in columns for n in names):
                        errors.append("elements.table.search_columns must be a list of the table's column names")
                refresh = table.get("refresh", 0)
                if type(refresh) is not int or not (refresh == 0 or 5 <= refresh <= 86400):
                    errors.append("elements.table.refresh must be 0 (off) or 5 to 86400 seconds")
                if isinstance(table.get("columns"), dict):
                    for name, column in table["columns"].items():
                        errors.extend(ConfigValidator._validate_column(column, f"Column '{name}'"))
                if isinstance(table.get("buttons"), dict):
                    for key, button in table["buttons"].items():
                        if not isinstance(button, dict):
                            errors.append(f"Table button '{key}' must be an object")
                        elif any(key in button for key in ("action_sql", "action_rest", "on_success_forward")):
                            errors.append(f"Table button '{key}': use nested action configuration")
                        else:
                            if button.get("action") is not None:
                                errors.extend(ConfigValidator._validate_action(button["action"], f"Table button '{key}'"))
                            if isinstance(button.get("link"), dict):
                                errors.extend(ConfigValidator._validate_link(button["link"], f"Table button '{key}'"))

        from Web.page_system.conditions import ANY_FIELD, validate_behavior
        parameters = config.get("parameters")
        params = set(parameters) if isinstance(parameters, dict) else set()
        structure = config.get("form_structure")
        if isinstance(structure, list):
            names = {f["name"] for f in structure if isinstance(f, dict) and isinstance(f.get("name"), str)}
            for index, field in enumerate(structure):
                if isinstance(field, dict):
                    errors.extend(validate_behavior(field, {"form": names, "params": params, "record": ANY_FIELD}, f"Field {index}"))
                    if field.get("type") in DISPLAY_TYPES and "required_when" in field:
                        errors.append(f"Field {index}: required_when only applies to input fields")
        elements = config.get("elements")
        table = elements.get("table") if isinstance(elements, dict) else None
        if isinstance(table, dict) and isinstance(table.get("buttons"), dict):
            columns = table.get("columns")
            sources = {"row": set(columns) if isinstance(columns, dict) else set(), "params": params, "selection": {"count"}, "record": ANY_FIELD}
            for key, button in table["buttons"].items():
                if isinstance(button, dict):
                    errors.extend(validate_behavior(button, sources, f"Button {key}"))
                    if "required_when" in button:
                        errors.append(f"Button {key}: required_when only applies to input fields")

        return len(errors) == 0, errors

    @staticmethod
    def _validate_form_structure(form_structure: List[Dict[str, Any]]) -> List[str]:
        """Validate form structure fields"""
        errors = []
        valid_types = [
            "text",
            "number",
            "date",
            "textarea",
            "select",
            "model_select",
            "radio",
            "checkbox",
            "autocomplete",
            "guid",
            "autogen_id",
            "button",
            "header",
            "alert",
            "datetime",
            "hidden",
            "code",
            "password",
            "image",
            "label_preview",
            "file",
        ]
        field_ids = set()
        field_names = set()

        for i, field in enumerate(form_structure):
            if not isinstance(field, dict):
                errors.append(f"Field at index {i} must be a dictionary")
                continue

            # Check required properties
            field_type = field.get("type")
            if "type" not in field:
                errors.append(f"Field at index {i} missing 'type'")
            elif field["type"] not in valid_types:
                errors.append(f"Field at index {i} has invalid type '{field['type']}'")

            # Check for duplicate names (except for non-input types)
            if field_type not in DISPLAY_TYPES and not isinstance(field.get("name"), str):
                errors.append(f"Field at index {i} requires a name")
            if "name" in field and field_type not in ["header", "alert"]:
                if not isinstance(field["name"], str) or not field["name"].strip():
                    errors.append(f"Field at index {i} requires a non-empty string name")
                    continue
                if field["name"] in field_names:
                    errors.append(f"Duplicate field name: {field['name']}")
                field_names.add(field["name"])

            for key in ("default", "properties"):
                if key in field:
                    errors.append(
                        f"Field '{field.get('name', i)}': use defaultValue and direct field properties, not {key}"
                    )

            # Type-specific validation
            errors.extend(ConfigValidator._validate_constraints(field, i))
            if field_type in ("date", "datetime") and not _is_date_default(field.get("defaultValue")):
                errors.append(
                    f"Field '{field.get('name', i)}': defaultValue must be a date or one of {', '.join(DATE_WORDS)}"
                )
            if field_type in ["select", "radio"] and "options" in field:
                if not isinstance(field["options"], list):
                    errors.append(f"Field '{field.get('name', i)}' options must be a list")
                else:
                    for opt in field["options"]:
                        if not isinstance(opt, dict) or "value" not in opt or "label" not in opt:
                            errors.append(f"Field '{field.get('name', i)}' has invalid option format")

            if "help" in field and (not isinstance(field["help"], str) or not field["help"].strip()):
                errors.append(f"Field '{field.get('name', i)}': help must be non-empty text")
            if field_type == "password":
                for key in ("autoPopulateColumn", "defaultValue"):
                    if key in field:
                        errors.append(f"Field '{field.get('name', i)}': password fields cannot use {key}")
            if field_type in ("image", "label_preview"):
                names = {f.get("name") for f in form_structure if isinstance(f, dict)}
                keys = ["source_field"]
                if field_type == "label_preview" and "media_field" in field:
                    keys.append("media_field")
                for key in keys:
                    if not isinstance(field.get(key), str) or field[key] not in names:
                        kind = "Image" if field_type == "image" else "Label preview"
                        errors.append(f"{kind} at index {i}: {key} must name a form field")
            elif "source_field" in field:
                errors.append(f"Field '{field.get('name', i)}': source_field applies to image and label_preview fields")

            if field_type == "code":
                if field.get("language", "text") not in CODE_LANGUAGES:
                    errors.append(
                        f"Field '{field.get('name', i)}': language must be one of {', '.join(CODE_LANGUAGES)}"
                    )
                if "rows" in field and (type(field["rows"]) is not int or not 2 <= field["rows"] <= 60):
                    errors.append(f"Field '{field.get('name', i)}': rows must be a whole number from 2 to 60")
            elif "language" in field or ("rows" in field and field_type != "textarea"):
                errors.append(f"Field '{field.get('name', i)}': language and rows apply to code fields")

            if "multiple" in field:
                if not isinstance(field["multiple"], bool):
                    errors.append(f"Field '{field.get('name', i)}'.multiple must be boolean")
                elif field["multiple"] and field_type not in ("select", "model_select"):
                    errors.append(f"Field '{field.get('name', i)}': multiple applies to select and model_select fields")

            if field_type in ["model_select", "autocomplete"]:
                if not field.get("lookup_source"):
                    errors.append(f"Field '{field.get('name', i)}' of type {field['type']} requires 'lookup_source'")

            if field_type == "button":
                button_id = field.get("id")
                if not isinstance(button_id, str) or not button_id.strip():
                    errors.append(f"Button at index {i} requires an id")
                elif button_id in field_ids:
                    errors.append(f"Duplicate button id: {button_id}")
                else:
                    field_ids.add(button_id)
                for key in (
                    "action_sql",
                    "action_rest",
                    "on_success_forward",
                    "on_success_modal_refresh",
                    "on_success",
                    "confirm",
                    "selection",
                ):
                    if key in field:
                        errors.append(f"Button '{field.get('name', i)}': {key} belongs inside action")
                errors.extend(ConfigValidator._validate_action(field.get("action"), f"Button '{field.get('name', i)}'"))

        return errors

    @staticmethod
    def _validate_column(column, path):
        """A table column, or a record page's field, which has the same settings."""
        if not isinstance(column, dict):
            return [f"{path} must be an object"]
        errors = []
        if isinstance(column.get("link"), dict):
            errors.extend(ConfigValidator._validate_link(column["link"], path))
        if column.get("display_type") == "status" or "status_values" in column:
            if column.get("display_type") != "status":
                errors.append(f"{path}: status_values requires display_type='status'")
            errors.extend(ConfigValidator._validate_status_values(column.get("status_values", {}), path))
        return errors

    @staticmethod
    def _validate_table_source(table, path="elements.table"):
        """A table gets its rows from elements.table.sql or elements.table.source; a record its row the same way."""
        errors = []
        has_sql = isinstance(table.get("sql"), str) and bool(table["sql"].strip())
        if "source" in table:
            source = table["source"]
            if (
                not isinstance(source, dict)
                or source.get("type") != "operation"
                or set(source) - {"type", "operation"}
            ):
                errors.append(path + '.source must be {"type": "operation", "operation": "<name>"}')
            elif not isinstance(source.get("operation"), str) or not source["operation"].strip():
                errors.append(f"{path}.source.operation must name a page operation")
            if has_sql:
                errors.append(f"{path} needs sql or source, not both")
        # A table with neither stays valid: new table pages start with empty
        # SQL and are saved while being built.
        return errors

    @staticmethod
    def _validate_link_page(value, path):
        """A link target: a page name, an app route ("#/admin/..."), or a value source."""
        if isinstance(value, dict):
            if value.get("type") not in LINK_PAGE_SOURCES or not isinstance(value.get("value"), str) or not value["value"].strip():
                return [f"{path} must be a page name or {{type, value}} with type " + ", ".join(LINK_PAGE_SOURCES)]
            return []
        if not isinstance(value, str) or not value.strip():
            return [f"{path} is required"]
        if value.startswith("#") and not is_app_route(value):
            return [f"{path}: app routes must start with #/ and stay inside the app"]
        return []

    @staticmethod
    def _validate_link(link, path):
        page = link.get("link_page")
        if page is None or (isinstance(page, str) and not page.strip()):
            return []  # an empty target means "no link", as the table renders it
        return ConfigValidator._validate_link_page(link["link_page"], f"{path}: link.link_page")

    @staticmethod
    def _validate_password_use(form_structure):
        """Password values must not reach a URL or a message."""
        secrets = {
            f.get("name") for f in form_structure
            if isinstance(f, dict) and f.get("type") == "password" and isinstance(f.get("name"), str)
        }
        if not secrets:
            return []
        errors = []
        for field in form_structure:
            action = field.get("action") if isinstance(field, dict) else None
            if not isinstance(action, dict):
                continue
            path = f"Button '{field.get('id') or field.get('name')}'"
            request = action.get("request") if isinstance(action.get("request"), dict) else {}
            success = action.get("on_success") if isinstance(action.get("on_success"), dict) else {}
            navigate = success.get("navigate") if isinstance(success.get("navigate"), dict) else {}
            for label, mapping in (
                ("request.query_mapping", request.get("query_mapping")),
                ("request.path_mapping", request.get("path_mapping")),
                ("on_success.navigate.params", navigate.get("params")),
            ):
                for spec in (mapping or {}).values() if isinstance(mapping, dict) else ():
                    if isinstance(spec, dict) and spec.get("type") == "form_field" and spec.get("value") in secrets:
                        errors.append(f"{path}: password field '{spec['value']}' cannot be sent in {label} (it would be in a URL)")
            confirm = action.get("confirm")
            texts = [success.get("message"), success.get("copy"), confirm.get("message") if isinstance(confirm, dict) else confirm]
            for text_value in texts:
                if isinstance(text_value, str):
                    for name in secrets:
                        if "{form." + name + "}" in text_value:
                            errors.append(f"{path}: password field '{name}' cannot be shown in a message")
        return errors

    @staticmethod
    def _validate_message_template(template, path):
        errors = []
        for match in re.finditer(r"\{([A-Za-z_][A-Za-z0-9_]*)\.[^{}]*\}", template):
            if match.group(1) not in MESSAGE_NAMESPACES:
                errors.append(
                    f"{path}: unknown placeholder '{match.group(0)}'; use "
                    + ", ".join("{" + name + ".<key>}" for name in MESSAGE_NAMESPACES)
                )
        return errors

    @staticmethod
    def _validate_status_values(values, path):
        """Check a status map: exact value -> {label, severity, optional icon_only}."""
        if not isinstance(values, dict):
            return [f"{path}: status_values must be an object"]
        errors = []
        for raw, entry in values.items():
            item = f"{path} status '{raw}'"
            if not isinstance(raw, str) or not raw.strip():
                errors.append(f"{item}: value must be non-empty")
            if not isinstance(entry, dict):
                errors.append(f"{item}: mapping must be an object")
                continue
            if not isinstance(entry.get("label"), str) or not entry["label"].strip():
                errors.append(f"{item}: label must be non-empty")
            if entry.get("severity") not in ("neutral", "info", "success", "warning", "danger"):
                errors.append(f"{item}: invalid severity")
            if "icon_only" in entry and not isinstance(entry["icon_only"], bool):
                errors.append(f"{item}: icon_only must be a boolean")
        return errors

    @staticmethod
    def _validate_action(action, path):
        if not isinstance(action, dict):
            return [f"{path}.action must be an object"]
        errors = []
        kind = action.get("type")
        if kind not in ("sql", "operation", "request", "navigate"):
            errors.append(f"{path}: unsupported action.type '{kind}'")
        elif kind in ("sql", "operation"):
            key = "sql" if kind == "sql" else "operation"
            if not isinstance(action.get(key), str) or not action[key].strip():
                errors.append(f"{path}: {kind} action requires non-empty {key}")
        if kind == "request" or "request" in action:
            request = action.get("request")
            if not isinstance(request, dict):
                errors.append(f"{path}: request must be an object")
            else:
                if not isinstance(request.get("url"), str) or not request["url"].strip():
                    errors.append(f"{path}: request.url is required")
                if request.get("method", "POST") not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                    errors.append(f"{path}: unsupported request.method")
                for key in ("json_mapping", "query_mapping", "path_mapping"):
                    if not isinstance(request.get(key, {}), dict):
                        errors.append(f"{path}: request.{key} must be an object")
        success = action.get("on_success", {})
        if kind == "navigate" and (not isinstance(success, dict) or not success.get("navigate")):
            errors.append(f"{path}: navigate action requires on_success.navigate")
        if not isinstance(success, dict):
            errors.append(f"{path}: on_success must be an object")
        else:
            if success.get("refresh", "none") not in ("none", "page", "table", "close_and_refresh"):
                errors.append(f"{path}: invalid on_success.refresh")
            for key in ("message", "copy"):
                if key not in success:
                    continue
                if not isinstance(success[key], str):
                    errors.append(f"{path}: on_success.{key} must be text")
                else:
                    errors.extend(ConfigValidator._validate_message_template(success[key], f"{path}: on_success.{key}"))
            if success.get("message_mode", "toast") not in ("toast", "dialog"):
                errors.append(f"{path}: on_success.message_mode must be toast or dialog")
            if "copy" in success and success.get("message_mode") != "dialog":
                errors.append(f"{path}: on_success.copy needs message_mode 'dialog'")
            if "acknowledge" in success:
                if not isinstance(success["acknowledge"], str) or not success["acknowledge"].strip():
                    errors.append(f"{path}: on_success.acknowledge must be text")
                if success.get("message_mode") != "dialog":
                    errors.append(f"{path}: on_success.acknowledge needs message_mode 'dialog'")
            if success.get("message_mode") == "dialog" and not success.get("message"):
                errors.append(f"{path}: on_success.message_mode 'dialog' needs a message")
            navigate = success.get("navigate")
            if navigate is not None:
                if not isinstance(navigate, dict):
                    errors.append(f"{path}: on_success.navigate.page is required")
                elif ConfigValidator._validate_link_page(navigate.get("page"), f"{path}: on_success.navigate.page"):
                    errors.extend(ConfigValidator._validate_link_page(navigate.get("page"), f"{path}: on_success.navigate.page"))
                elif not isinstance(navigate.get("params", {}), dict):
                    errors.append(f"{path}: on_success.navigate.params must be an object")
                elif navigate.get("open_mode", "direct") not in ("direct", "modal", "side"):
                    errors.append(f"{path}: invalid on_success.navigate.open_mode")
        confirm = action.get("confirm")
        confirm_text = confirm.get("message") if isinstance(confirm, dict) else confirm
        if isinstance(confirm_text, str):
            errors.extend(ConfigValidator._validate_message_template(confirm_text, f"{path}: confirm"))
        if action.get("selection", "none") not in ("none", "single", "multiple"):
            errors.append(f"{path}: invalid action.selection")
        if not isinstance(action.get("input", {}), dict):
            errors.append(f"{path}: action.input must be an object")
        return errors

    @staticmethod
    def _validate_constraints(field, index):
        errors = []
        path = f"Field '{field.get('name', index)}'"
        for key in ("required", "readOnly"):
            if key in field and not isinstance(field[key], bool):
                errors.append(f"{path}.{key} must be boolean")
        for key in ("minlength", "maxlength"):
            if key in field and (type(field[key]) is not int or field[key] < 0):
                errors.append(f"{path}.{key} must be a non-negative integer")
        if (
            all(type(field.get(k)) is int for k in ("minlength", "maxlength"))
            and field["minlength"] > field["maxlength"]
        ):
            errors.append(f"{path}: minlength exceeds maxlength")
        if "pattern" in field:
            try:
                if not isinstance(field["pattern"], str):
                    raise ValueError()
                re.compile(field["pattern"])
            except (re.error, ValueError):
                errors.append(f"{path}.pattern must be a valid regular expression")
        bounds = {}
        for key in ("min", "max"):
            if key not in field:
                continue
            value = field[key]
            try:
                if field.get("type") == "number":
                    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                        raise ValueError()
                    bounds[key] = float(value)
                    if not math.isfinite(bounds[key]):
                        raise ValueError()
                elif field.get("type") == "date":
                    if value == "today":
                        continue
                    bounds[key] = date.fromisoformat(value)
                else:
                    continue
            except (ValueError, TypeError, OverflowError):
                errors.append(f"{path}.{key} is not a valid {field.get('type')} boundary")
        if len(bounds) == 2 and bounds["min"] > bounds["max"]:
            errors.append(f"{path}: min exceeds max")
        return errors

    @staticmethod
    def _validate_layout(layout, fields):
        if not isinstance(layout, dict) or layout.get("mode") != "grid":
            return ["form_layout.mode must be 'grid'"]
        errors = []
        columns = layout.get("columns", {})
        if not isinstance(columns, dict):
            return ["form_layout.columns must be an object"]
        for breakpoint in ("md", "xl"):
            count = columns.get(breakpoint, columns.get("md", 2))
            if type(count) is not int or not 1 <= count <= 6:
                errors.append(f"form_layout.columns.{breakpoint} must be an integer from 1 to 6")
                continue
            for index, field in enumerate(fields):
                if not isinstance(field, dict) or "layout" not in field:
                    continue
                placement = field["layout"]
                if not isinstance(placement, dict) or not isinstance(placement.get(breakpoint, {}), dict):
                    errors.append(f"form_structure[{index}].layout.{breakpoint} must be an object")
                    continue
                placement = placement.get(breakpoint, {})
                span, start = placement.get("span", 1), placement.get("start", "auto")
                if span != "full" and (type(span) is not int or not 1 <= span <= count):
                    errors.append(f"form_structure[{index}].layout.{breakpoint}.span exceeds grid columns")
                if start != "auto" and (type(start) is not int or not 1 <= start <= count):
                    errors.append(f"form_structure[{index}].layout.{breakpoint}.start exceeds grid columns")
                elif type(start) is int and type(span) is int and start + span - 1 > count:
                    errors.append(f"form_structure[{index}].layout.{breakpoint} overflows the grid")
        if layout.get("gap", "normal") not in ("compact", "normal", "spacious"):
            errors.append("form_layout.gap must be compact, normal or spacious")
        if layout.get("label_position", "top") not in ("top", "side"):
            errors.append("form_layout.label_position must be top or side")
        return errors

    @staticmethod
    def validate_json_serializable(config: Dict[str, Any]) -> Tuple[bool, str]:
        """
        Check if config is JSON serializable

        Args:
            config: Configuration to check

        Returns:
            Tuple of (is_serializable, error_message)
        """
        try:
            json.dumps(config, allow_nan=False)
            return True, ""
        except (TypeError, ValueError) as e:
            return False, str(e)

    @staticmethod
    def get_validation_summary(config: Dict[str, Any]) -> Dict[str, Any]:
        """
        Get a validation summary of the configuration

        Args:
            config: Page configuration

        Returns:
            Validation summary dict
        """
        is_valid, errors = ConfigValidator.validate_config(config)
        is_serializable, serialization_error = ConfigValidator.validate_json_serializable(config)

        return {
            "is_valid": is_valid and is_serializable,
            "validation_errors": errors,
            "is_json_serializable": is_serializable,
            "serialization_error": serialization_error if not is_serializable else None,
            "warnings": ConfigValidator._get_warnings(config) if is_valid else [],
        }

    @staticmethod
    def _get_warnings(config: Dict[str, Any]) -> List[str]:
        """Get non-critical warnings about the config"""
        warnings = []

        # Check if there's a load_sql but no parameters
        if config.get("load_sql") and not config.get("parameters"):
            # Check if SQL has parameter placeholders
            if re.search(r':\w+', config["load_sql"]):
                warnings.append("load_sql contains parameters but no parameters are defined")

        # Check for buttons without actions
        for i, field in enumerate(config.get("form_structure", [])):
            if field.get("type") == "button":
                has_nested_action = isinstance(field.get("action"), dict)
                if not has_nested_action:
                    warnings.append(f"Button '{field.get('label', i)}' has no action defined")

        # Check for fields with autoPopulateColumn but no load_sql
        if not config.get("load_sql") and not config.get("load_source"):
            for field in config.get("form_structure", []):
                if field.get("autoPopulateColumn"):
                    warnings.append(f"Field '{field.get('name')}' has autoPopulateColumn but no load_sql is defined")

        return warnings
