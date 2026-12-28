from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional

from Web.page_system.rendering.helpers.page_runtime import normalize_mapping_values

VALID_ACTION_TYPES = {"sql", "request", "operation", "navigate"}
VALID_SELECTION_MODES = {"none", "single", "multiple"}
VALID_REFRESH_MODES = {"none", "page", "table", "close_and_refresh"}
VALID_OPEN_MODES = {"direct", "modal", "side"}
_SKIP_VALUE = object()
# Value sources read from the selected rows, or from the record a page belongs to.
ROW_SOURCES = {"selected_row", "table_column", "column", "selected_rows", "record_field"}


@dataclass
class ResolvedButtonAction:
    button_id: str
    button: Optional[Dict[str, Any]]
    action: Dict[str, Any]
    page_kind: str
    form_structure: List[Dict[str, Any]]


def is_form_page_type(page_type: Any) -> bool:
    return str(page_type or "").strip().lower() in {"form", "newform"}


def is_table_page_type(page_type: Any) -> bool:
    return str(page_type or "").strip().lower() == "table"


def is_timeline_page_type(page_type: Any) -> bool:
    return str(page_type or "").strip().lower() == "timeline"


def is_record_page_type(page_type: Any) -> bool:
    return str(page_type or "").strip().lower() == "record"


def get_form_button_id(button_cfg: Dict[str, Any], index: Optional[int] = None) -> Optional[str]:
    value = button_cfg.get("id")
    return value if isinstance(value, str) and value.strip() else None


def resolve_button_action(
    config: Dict[str, Any],
    page_type: Any,
    button_id: str,
) -> Optional[ResolvedButtonAction]:
    if is_form_page_type(page_type):
        form_structure = list(config.get("form_structure") or [])
        for index, item in enumerate(form_structure):
            if not isinstance(item, dict) or item.get("type") != "button":
                continue
            current_button_id = get_form_button_id(item, index)
            if current_button_id != button_id:
                continue
            action = normalize_button_action(item)
            if action:
                return ResolvedButtonAction(
                    button_id=button_id,
                    button=item,
                    action=action,
                    page_kind="form",
                    form_structure=form_structure,
                )
            break

        return None

    if is_table_page_type(page_type):
        buttons = ((config.get("elements") or {}).get("table") or {}).get("buttons") or {}
        if not isinstance(buttons, dict):
            return None
        button = buttons.get(button_id)
        if not isinstance(button, dict):
            return None
        action = normalize_button_action(button, default_selection="single")
        if not action:
            return None
        return ResolvedButtonAction(
            button_id=button_id,
            button=button,
            action=action,
            page_kind="table",
            form_structure=[],
        )

    if is_record_page_type(page_type):
        buttons = (config.get("record") or {}).get("buttons") or {}
        button = buttons.get(button_id) if isinstance(buttons, dict) else None
        action = normalize_button_action(button, default_selection="none")
        if not action:
            return None
        return ResolvedButtonAction(
            button_id=button_id, button=button, action=action, page_kind="record", form_structure=[]
        )

    if is_timeline_page_type(page_type):
        # A timeline item or empty slot is the selected row, so its actions
        # bind parameters exactly as a table row selection does.
        from Web.page_system.timelines import MOVE_ACTION_ID

        section = config.get("timeline") or {}
        if not isinstance(section, dict):
            return None
        if button_id == MOVE_ACTION_ID:
            button = None
            action = normalize_button_action({"action": section.get("move_action")}, default_selection="single")
        else:
            buttons = section.get("buttons") or {}
            button = buttons.get(button_id) if isinstance(buttons, dict) else None
            if not isinstance(button, dict):
                return None
            action = normalize_button_action(button, default_selection="single")
        if not action:
            return None
        return ResolvedButtonAction(
            button_id=button_id,
            button=button,
            action=action,
            page_kind="table",
            form_structure=[],
        )

    return None


def normalize_button_action(
    source_cfg: Optional[Dict[str, Any]],
    *,
    default_selection: str = "none",
) -> Optional[Dict[str, Any]]:
    if not isinstance(source_cfg, dict):
        return None

    nested_action = source_cfg.get("action")
    if isinstance(nested_action, dict):
        return _normalize_nested_action(nested_action, default_selection=default_selection)

    return None


def normalize_selection_mode(value: Any, default: str = "none") -> str:
    candidate = str(value or default).strip().lower()
    if candidate in VALID_SELECTION_MODES:
        return candidate
    return default


def normalize_confirm(value: Any) -> Optional[Any]:
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, dict):
        message = value.get("message")
        if isinstance(message, str) and message.strip():
            return {"message": message}
    return None


def normalize_success_config(on_success: Any) -> Dict[str, Any]:
    normalized: Dict[str, Any] = {"refresh": "none"}

    if isinstance(on_success, dict):
        message = on_success.get("message")
        if isinstance(message, str) and message.strip():
            normalized["message"] = message
            if on_success.get("message_mode") == "dialog":
                normalized["message_mode"] = "dialog"
                copy = on_success.get("copy")
                if isinstance(copy, str) and copy.strip():
                    normalized["copy"] = copy
                acknowledge = on_success.get("acknowledge")
                if isinstance(acknowledge, str) and acknowledge.strip():
                    normalized["acknowledge"] = acknowledge

        refresh = str(on_success.get("refresh") or "").strip().lower()
        if refresh in VALID_REFRESH_MODES:
            normalized["refresh"] = refresh

        navigate = normalize_navigate_config(on_success.get("navigate"))
        if navigate:
            normalized["navigate"] = navigate

    return normalized


def normalize_navigate_config(navigate: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(navigate, dict):
        return None

    page = navigate.get("page")
    # A page name, an app route ("#/admin/pages"), or a value source such as
    # {"type": "action_result", "value": "page_name"} resolved after the action.
    if isinstance(page, dict):
        if not isinstance(page.get("type"), str) or not isinstance(page.get("value"), str):
            return None
        page = {"type": page["type"], "value": page["value"]}
    elif not isinstance(page, str) or not page.strip():
        return None

    params = navigate.get("params")
    if not isinstance(params, dict):
        params = {}

    open_mode = str(navigate.get("open_mode") or "direct").strip().lower()
    if open_mode not in VALID_OPEN_MODES:
        open_mode = "direct"

    return {
        "page": page,
        "params": dict(params),
        "open_mode": open_mode,
    }


def build_action_executor_config(
    resolved: ResolvedButtonAction,
    *,
    selected_row: Optional[Mapping[str, Any]] = None,
    selected_rows: Optional[List[Mapping[str, Any]]] = None,
    record: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    action = resolved.action
    cfg: Dict[str, Any] = {"id": resolved.button_id}
    if action.get("type") == "sql":
        cfg["action_sql"] = action.get("sql")
    if action.get("request"):
        cfg["action_rest"] = _request_with_row_values(
            action["request"], selected_row or {}, selected_rows or [], record or {}
        )
    return cfg


def _request_with_row_values(
    request_cfg: Mapping[str, Any],
    selected_row: Mapping[str, Any],
    selected_rows: List[Mapping[str, Any]],
    record: Mapping[str, Any],
) -> Dict[str, Any]:
    """Fill a request's row and record mappings here, as the request step only knows form, URL and SQL values."""
    filled = dict(request_cfg)
    for name in ("json_mapping", "query_mapping", "path_mapping"):
        mapping = request_cfg.get(name)
        if not isinstance(mapping, dict):
            continue
        filled[name] = {
            key: {
                "type": "literal",
                "value": resolve_mapping_value(
                    spec, url_params={}, form_data={}, selected_row=selected_row or (selected_rows or [{}])[0],
                    selected_rows=selected_rows, action_result=None, record=record,
                ),
            }
            if isinstance(spec, dict) and str(spec.get("type") or "").strip().lower() in ROW_SOURCES
            else spec
            for key, spec in mapping.items()
        }
    return filled


def build_action_parameters(
    resolved: ResolvedButtonAction,
    url_params: Dict[str, Any],
    form_data: Optional[Dict[str, Any]],
    selected_row: Optional[Dict[str, Any]],
    selected_rows: Optional[List[Dict[str, Any]]],
    *,
    record: Optional[Mapping[str, Any]] = None,
    logger: Optional[Any] = None,
) -> Dict[str, Any]:
    from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor

    action_cfg = build_action_executor_config(resolved)
    executor = ActionExecutor(action_cfg, resolved.form_structure, logger=logger)

    if resolved.page_kind == "form":
        params = executor.build_sql_params(url_params, form_data or {})
    else:
        params = dict(url_params or {})
        selected_row = selected_row or {}
        if not selected_row and selected_rows:
            selected_row = selected_rows[0] or {}
        if isinstance(selected_row, dict):
            for key, value in selected_row.items():
                if isinstance(key, str):
                    params[key] = value

    mapped_values = resolve_input_mapping_values(
        resolved.action.get("input") or {},
        url_params=url_params,
        form_data=form_data or {},
        selected_row=selected_row or {},
        selected_rows=selected_rows or [],
        action_result=None,
        record=record,
    )
    params.update(mapped_values)
    return params


SELECT_ALL_LIMIT = 5000


def load_all_matching_rows(page: Any, version: Any, config: Dict[str, Any], args: Any, choice: Any) -> List[Dict[str, Any]]:
    """Every row matching the search and filters on screen, found again on the server.

    ``choice`` is ``{"search", "filters", "count"}`` from the browser. ``count``
    is the number of rows the user was told about.
    """
    from types import SimpleNamespace

    from werkzeug.datastructures import MultiDict

    from Web.page_system.routes.tables.renderer import TableRenderer

    if not isinstance(choice, dict) or ((config.get("elements") or {}).get("table") or {}).get("select_all") is not True:
        raise ValueError("All rows cannot be selected on this page")
    request_args = MultiDict(args)
    request_args.setlist("start", ["0"])
    request_args.setlist("length", [str(SELECT_ALL_LIMIT)])
    for key in ("search", "filters"):
        request_args.setlist(key, [str(choice.get(key) or "")])
    answer = TableRenderer(config, page, version).handle_json(SimpleNamespace(args=request_args))
    total = answer.get("recordsTotal") or 0
    if total > SELECT_ALL_LIMIT:
        raise ValueError(f"{total:,} rows match. Filter the list to {SELECT_ALL_LIMIT:,} or fewer")
    if total != choice.get("count"):
        raise ValueError(f"The list has changed and now has {total:,} rows. Check it and select all again")
    return answer.get("data") or []


def validate_selection_requirement(
    selection: str,
    selected_row: Optional[Dict[str, Any]],
    selected_rows: Optional[List[Dict[str, Any]]],
) -> Optional[str]:
    normalized_selection = normalize_selection_mode(selection, "none")
    row_list = list(selected_rows or [])
    if not row_list and selected_row:
        row_list = [selected_row]
    row_count = len(row_list)

    if normalized_selection == "single" and row_count != 1:
        return "This action requires exactly one selected row."
    if normalized_selection == "multiple" and row_count < 1:
        return "This action requires one or more selected rows."
    return None


def resolve_input_mapping_values(
    mapping: Mapping[str, Any],
    *,
    url_params: Mapping[str, Any],
    form_data: Mapping[str, Any],
    selected_row: Mapping[str, Any],
    selected_rows: List[Mapping[str, Any]],
    action_result: Optional[Mapping[str, Any]],
    record: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    resolved: Dict[str, Any] = {}
    for target_key, spec in dict(mapping or {}).items():
        value = resolve_mapping_value(
            spec,
            url_params=url_params,
            form_data=form_data,
            selected_row=selected_row,
            selected_rows=selected_rows,
            action_result=action_result,
            record=record,
        )
        if value is _SKIP_VALUE:
            continue
        resolved[target_key] = value
    return resolved


def resolve_mapping_value(
    spec: Any,
    *,
    url_params: Mapping[str, Any],
    form_data: Mapping[str, Any],
    selected_row: Mapping[str, Any],
    selected_rows: List[Mapping[str, Any]],
    action_result: Optional[Mapping[str, Any]],
    record: Optional[Mapping[str, Any]] = None,
) -> Any:
    if not isinstance(spec, dict):
        return spec

    source_type = str(spec.get("type") or spec.get("mapping-type") or "").strip().lower()
    source_value = spec.get("value")
    if source_value is None and "column" in spec:
        source_value = spec.get("column")

    if source_type in {"", "string"}:
        return source_value
    if source_type in {"literal"}:
        return source_value
    if source_type in {"default"}:
        return _SKIP_VALUE
    if source_type == "form_field":
        return form_data.get(str(source_value or ""))
    if source_type == "url_param":
        return url_params.get(str(source_value or ""))
    if source_type in {"selected_row", "table_column", "column"}:
        if not source_value:
            return dict(selected_row or {})
        return get_nested_value(selected_row, str(source_value))
    if source_type == "selected_rows":
        if not source_value:
            return [dict(row or {}) for row in selected_rows]
        return [get_nested_value(row, str(source_value)) for row in selected_rows]
    if source_type == "record_field":
        return get_nested_value(record or {}, str(source_value or ""))
    if source_type in {"action_result", "action_sql"}:
        if not isinstance(action_result, Mapping):
            return None
        return get_nested_value(action_result, str(source_value or ""))
    return source_value


def build_action_response(
    resolved: ResolvedButtonAction,
    *,
    action_result: Optional[Dict[str, Any]],
    url_params: Mapping[str, Any],
    form_data: Mapping[str, Any],
    selected_row: Mapping[str, Any],
    selected_rows: List[Mapping[str, Any]],
    db_session,
    pages_model,
    record: Optional[Mapping[str, Any]] = None,
    logger: Optional[Any] = None,
) -> Dict[str, Any]:
    normalized_result = normalize_mapping_values(action_result or {}) if isinstance(action_result, dict) else action_result
    on_success = resolved.action.get("on_success") or {}

    response: Dict[str, Any] = {
        "status": "ok",
        "refresh": on_success.get("refresh") or "none",
        "result": normalized_result,
    }

    message = on_success.get("message")
    if isinstance(message, str) and message.strip():
        # Placeholders such as {result.raw_key} are filled here, on the server,
        # so values (which may be secrets shown once) travel only in this
        # response body: never in a URL, the page config or a log line.
        template_values = {
            "result": normalized_result,
            "form": form_data,
            "row": selected_row or (selected_rows[0] if selected_rows else {}),
            "params": url_params,
            "record": record or {},
        }
        response["message"] = render_message_template(message, template_values)
        if on_success.get("message_mode") == "dialog":
            response["message_mode"] = "dialog"
            copy = on_success.get("copy")
            if isinstance(copy, str) and copy.strip():
                response["copy_text"] = render_message_template(copy, template_values)
            if on_success.get("acknowledge"):
                response["acknowledge"] = on_success["acknowledge"]

    navigate = on_success.get("navigate")
    if isinstance(navigate, dict):
        try:
            response["navigate"] = resolve_navigation_config(
                navigate,
                url_params=url_params,
                form_data=form_data,
                selected_row=selected_row,
                selected_rows=selected_rows,
                action_result=normalized_result if isinstance(normalized_result, dict) else {},
                db_session=db_session,
                pages_model=pages_model,
                record=record,
            )
        except Exception as exc:
            if logger:
                logger.error(
                    "Navigation resolution failed for button '%s': %s",
                    resolved.button_id,
                    exc,
                    exc_info=True,
                )

    return response


MESSAGE_PLACEHOLDER = re.compile(r"\{(result|form|row|params|record)\.([^{}]+)\}")


def _message_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)) and all(not isinstance(item, (dict, list, tuple)) for item in value):
        return ", ".join(_message_text(item) for item in value)
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, default=str)
    return str(value)


def render_message_template(template: str, values: Mapping[str, Any]) -> str:
    """Fill ``{result.key}``, ``{form.field}``, ``{row.column}``, ``{params.name}`` and ``{record.field}``.

    Dotted paths reach into nested objects (``{result.key.id}``). A missing
    value renders as empty text. Other braces are left as written.
    """
    def replace(match: "re.Match[str]") -> str:
        return _message_text(get_nested_value(values.get(match.group(1)), match.group(2).strip()))

    return MESSAGE_PLACEHOLDER.sub(replace, str(template))


def resolve_navigation_config(
    navigate: Mapping[str, Any],
    *,
    url_params: Mapping[str, Any],
    form_data: Mapping[str, Any],
    selected_row: Mapping[str, Any],
    selected_rows: List[Mapping[str, Any]],
    action_result: Mapping[str, Any],
    db_session,
    pages_model,
    record: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    normalized = normalize_navigate_config(navigate)
    if not normalized:
        raise ValueError("Missing target page name in navigation config")

    target_page_name = normalized["page"]
    if isinstance(target_page_name, dict):
        target_page_name = resolve_mapping_value(
            target_page_name,
            url_params=url_params,
            form_data=form_data,
            selected_row=selected_row,
            selected_rows=selected_rows,
            action_result=action_result,
            record=record,
        )
        target_page_name = "" if target_page_name is None else str(target_page_name).strip()
    from Web.page_system.config_validator import is_app_route

    if target_page_name.startswith("#"):
        # App routes stay inside the app's own hash routes.
        if not is_app_route(target_page_name):
            raise ValueError("Navigation target must be a page name or an app route starting with #/")
        resolved_page_name = target_page_name
    else:
        target_page = db_session.query(pages_model).filter_by(name=target_page_name).first()
        if not target_page:
            raise ValueError(f"Target page '{target_page_name}' not found")
        resolved_page_name = target_page.name

    params = resolve_input_mapping_values(
        normalized.get("params") or {},
        url_params=url_params,
        form_data=form_data,
        selected_row=selected_row,
        selected_rows=selected_rows,
        action_result=action_result,
        record=record,
    )
    sanitized_params: Dict[str, Any] = {}
    for key, value in params.items():
        if value is _SKIP_VALUE:
            continue
        if value is None:
            sanitized_params[key] = ""
        else:
            sanitized_params[key] = value

    return {
        "page": resolved_page_name,
        "params": sanitized_params,
        "open_mode": normalized.get("open_mode") or "direct",
    }


def get_nested_value(source: Any, path: str) -> Any:
    if not path:
        return source
    current = source
    for part in str(path).split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current


def _normalize_nested_action(
    nested_action: Dict[str, Any],
    *,
    default_selection: str,
) -> Dict[str, Any]:
    action_type = str(nested_action.get("type") or ("sql" if nested_action.get("sql") else "")).strip().lower()
    normalized: Dict[str, Any] = {
        "type": action_type,
        "selection": normalize_selection_mode(nested_action.get("selection"), default_selection),
        "input": dict(nested_action.get("input") or {}) if isinstance(nested_action.get("input"), dict) else {},
        "confirm": normalize_confirm(nested_action.get("confirm")),
        "on_success": normalize_success_config(nested_action.get("on_success")),
    }

    if action_type == "sql":
        normalized["sql"] = str(nested_action.get("sql") or "")
    elif action_type == "operation":
        normalized["operation"] = str(nested_action.get("operation") or "").strip()
    if isinstance(nested_action.get("request"), dict):
        normalized["request"] = dict(nested_action["request"])
    return normalized
