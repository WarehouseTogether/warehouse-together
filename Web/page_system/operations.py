from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError


class PageOpsError(ValueError):
    """Domain error for the internal page-ops tooling."""


# Screens written in code that a "builtin" page can show. Drawn by gui/src/modules/BuiltInScreen.tsx.
BUILTIN_SCREENS = (
    "operations",
    "scheduler",
    "logs",
    "handset_sessions",
    "handset_apps",
    "page_manager",
    "api_schema",
    "api_schema_engine",
)


SUPPORTED_PAGE_TYPES = {
    "agent": "agent",
    "ai agent": "agent",
    "builtin": "builtin",
    "built-in screen": "builtin",
    "inspection": "inspection",
    "table": "Table",
    "form": "Form",
    "newform": "Form",
    "wave screen": "wave_order_selection",
    "wavescreen": "wave_order_selection",
    "wave_order_selection": "wave_order_selection",
    "process flow diagram": "process_flow",
    "process flow": "process_flow",
    "process_flow": "process_flow",
    "pack bench": "packing_bench",
    "pack_bench": "packing_bench",
    "packing_bench": "packing_bench",
    "inbound schedule": "inbound_schedule",
    "inbound_schedule": "inbound_schedule",
    "timeline": "timeline",
    "matrix": "matrix",
    "record": "record",
    "workbench": "workbench",
    "work bench": "workbench",
    "warehouse 3d": "warehouse_3d",
    "warehouse_3d": "warehouse_3d",
    "widget": "widget",
    "dashboard": "dashboard",
    "report": "report",
    "label": "label",
    "inspection": "inspection",
}


def canonicalize_page_type(page_type: str) -> str:
    type_key = str(page_type or "Table").strip()
    if not type_key:
        return "Table"

    lowered = type_key.lower()
    if lowered == "table":
        return "Table"

    return SUPPORTED_PAGE_TYPES.get(lowered, type_key)


def build_initial_page_config(page_type: str, alias: str) -> Dict[str, Any]:
    canonical_type = canonicalize_page_type(page_type)

    if canonical_type == "inspection":
        return {"type": "inspection", "header": {"title": alias}, "parameters": {"inspection_id": {"type": "integer"}, "inventory_id": {"type": "integer"}}, "inspection": {"return_page": "qc_queue", "default_type": "QC", "show_completed_steps": True}}

    if canonical_type == "Form":
        return {
            "type": "Form",
            "header": {"title": alias},
            "parameters": {},
            "load_sql": "",
            "form_structure": [],
            "form_layout": {"mode": "grid", "columns": {"md": 2, "xl": 2}, "gap": "normal", "label_position": "top"},
        }

    if canonical_type == "Table":
        return {
            "type": "Table",
            "header": {"title": alias},
            "parameters": {},
            "elements": {"table": {"sql": "", "columns": {}, "buttons": {}}},
        }

    if canonical_type == "wave_order_selection":
        return {
            "type": "wave_order_selection",
            "header": {"title": alias},
            "parameters": {},
            "wave_order_selection": {"default_wave_id": None},
        }

    if canonical_type == "process_flow":
        return {
            "type": "process_flow",
            "header": {"title": alias},
            "parameters": {},
            "nodes": [],
            "edges": [],
        }

    if canonical_type == "packing_bench":
        return {
            "type": "packing_bench",
            "header": {"title": alias},
            "parameters": {},
        }

    if canonical_type == "inbound_schedule":
        return {
            "type": "inbound_schedule",
            "header": {"title": alias},
            "parameters": {},
            "default_view": "horizontal",
            "day_start": "06:00",
            "day_end": "18:00",
            "quantity_unit_label": "plt",
            "shipment_link": None,
            "default_status": "OPEN",
            "statuses": [
                {"value": "OPEN", "label": "Open", "color": "slate"},
                {"value": "DUE", "label": "Due", "color": "amber"},
                {"value": "ARRIVED", "label": "Arrived", "color": "sky"},
                {"value": "RECEIVING", "label": "Receiving", "color": "indigo"},
                {"value": "ON_HOLD", "label": "On hold", "color": "red"},
                {"value": "CLOSED", "label": "Closed", "color": "green"},
                {"value": "CANCELLED", "label": "Cancelled", "color": "slate"},
            ],
        }

    if canonical_type == "agent":
        return {
            "type": "agent",
            "header": {"title": alias},
            "parameters": {},
            "agent": {"instructions": "", "examples": [], "can_change": False, "can_open_handsets": False},
        }

    if canonical_type == "matrix":
        return {
            "type": "matrix",
            "header": {"title": alias},
            "parameters": {},
            "matrix": {
                "sql": (
                    "SELECT r AS row_key, 'Row ' || r AS row_title, c AS col_key, 'Column ' || c AS col_title, 0 AS value "
                    "FROM generate_series(1, 3) AS r CROSS JOIN generate_series(1, 4) AS c ORDER BY r, c"
                ),
                "row_heading": "Row",
                "cell": {"type": "number", "min": 0},
                "show_totals": True,
                "save_action": {"type": "sql", "sql": "SELECT 1 WHERE CAST(:value AS numeric) >= 0"},
            },
        }

    if canonical_type == "record":
        return {
            "type": "record",
            "header": {"title": alias},
            "parameters": {},
            "record": {
                "sql": "SELECT 'Example' AS name, 'NEW' AS status",
                "title": "{record.name}",
                "fields": {"status": {"title": "Status", "sort_order": 1}},
                "buttons": {},
                "sections": [],
            },
        }

    if canonical_type == "timeline":
        return {
            "type": "timeline",
            "header": {"title": alias},
            "parameters": {},
            "timeline": {
                "lanes_sql": "SELECT 'lane-1' AS id, 'Lane 1' AS title",
                "items_sql": (
                    "SELECT 'item-1' AS id, 'lane-1' AS lane_id, CAST(:range_start AS timestamptz) + interval '9 hours' AS start_at, "
                    "CAST(:range_start AS timestamptz) + interval '10 hours' AS end_at, 'Example' AS title"
                ),
                "lane_heading": "Lane",
                "day_start": "06:00",
                "day_end": "18:00",
            },
        }

    if canonical_type == "builtin":
        return {
            "type": "builtin",
            "header": {"title": alias},
            "parameters": {},
            "builtin": {"screen": "operations"},
        }

    if canonical_type == "warehouse_3d":
        return {
            "type": "warehouse_3d",
            "header": {"title": alias},
            "parameters": {"location_id": {"type": "string", "default": None}},
            "warehouse_3d": {
                "source_page": "warehouse_3d_locations",
                "edit_page": "edit_location_geometry",
                "units": "m",
            },
        }

    if canonical_type == "workbench":
        return {
            "type": "workbench",
            "header": {"title": alias},
            "parameters": {},
            "workbench": {
                "layout": {"desktop": "split", "form_width": "medium"},
                "form": {"page": "", "title": "Add", "parameters": {}},
                "table": {"page": "", "title": "Items", "parameters": {}, "show_actions": False},
                "validation": {
                    "source": "form_load",
                    "child": "form",
                    "field": "",
                    "matches_parent_parameter": "",
                    "message": "The parent record is unavailable.",
                },
            },
        }

    if canonical_type in ("dashboard", "widget"):
        section = {"widgets": [], "refresh": 60} if canonical_type == "dashboard" else {
            "kind": "kpi", "sql": "SELECT 0 AS value", "value": "value", "label": "label", "refresh": 0,
        }
        return {"type": canonical_type, "header": {"title": alias}, "parameters": {}, canonical_type: section}

    if canonical_type == "report":
        return {
            "type": "report",
            "header": {"title": alias},
            "parameters": {},
            "report": {
                "datasets": {},
                "styles_css": "",
                "template_html": (
                    '<div class="report-page">\n'
                    "  <h1>{{ page.alias or page.name }}</h1>\n"
                    "  <p>Generated {{ generated_at }}</p>\n"
                    "  {% if data.rows %}\n"
                    "    <table>\n"
                    "      <thead>\n"
                    "        <tr>\n"
                    "          {% for key in data.rows[0].keys() %}\n"
                    "            <th>{{ key }}</th>\n"
                    "          {% endfor %}\n"
                    "        </tr>\n"
                    "      </thead>\n"
                    "      <tbody>\n"
                    "        {% for row in data.rows %}\n"
                    "          <tr>\n"
                    "            {% for value in row.values() %}\n"
                    "              <td>{{ value }}</td>\n"
                    "            {% endfor %}\n"
                    "          </tr>\n"
                    "        {% endfor %}\n"
                    "      </tbody>\n"
                    "    </table>\n"
                    "  {% else %}\n"
                    "    <p>No data configured yet.</p>\n"
                    "  {% endif %}\n"
                    "</div>"
                ),
            },
        }

    if canonical_type == "label":
        return {
            "type": "label",
            "header": {"title": alias},
            "parameters": {},
            "label": {
                "datasets": {},
                "media": {
                    "width_mm": 100,
                    "height_mm": 150,
                    "dpmm": 8,
                    "orientation": "portrait",
                },
                "layout": {
                    "version": 1,
                    "units": "mm",
                    "elements": [
                        {
                            "id": "title",
                            "kind": "text",
                            "label": "Title",
                            "x_mm": 4,
                            "y_mm": 4,
                            "width_mm": 66,
                            "height_mm": 8,
                            "source": "literal",
                            "value": alias,
                            "font_size_mm": 7,
                        },
                        {
                            "id": "qr_code",
                            "kind": "qrcode",
                            "label": "QR",
                            "x_mm": 74,
                            "y_mm": 4,
                            "width_mm": 22,
                            "height_mm": 22,
                            "source": "expr",
                            "value": "params.code",
                            "magnification": 5,
                        },
                        {
                            "id": "barcode",
                            "kind": "barcode",
                            "label": "Barcode",
                            "x_mm": 4,
                            "y_mm": 18,
                            "width_mm": 92,
                            "height_mm": 18,
                            "source": "expr",
                            "value": "params.code",
                            "human_readable": True,
                            "module_width": 2,
                        },
                    ],
                },
                "printing": {
                    "printer_code": "",
                    "copies": 1,
                },
                "template_zpl": (
                    "^XA\n"
                    "^PW{{ (media.width_mm * media.dpmm)|round|int }}\n"
                    "^LL{{ (media.height_mm * media.dpmm)|round|int }}\n"
                    "^CF0,40\n"
                    "^FO40,40^FD{{ page.alias or page.name }}^FS\n"
                    "^CF0,28\n"
                    "^FO40,90^FDGenerated {{ generated_at }}^FS\n"
                    "{% if params %}\n"
                    "^FO40,130^FD{{ params | tojson }}^FS\n"
                    "{% endif %}\n"
                    "^XZ"
                ),
            },
        }

    return {"type": canonical_type, "header": {"title": alias}, "parameters": {}}


def preview_table_data(config: Dict[str, Any], limit: int = 5) -> Tuple[List[str], List[List[Any]], List[str], Optional[str]]:
    from Web.page_system.rendering.helpers.gui_sql_preview import (
        fetch_table_sql_preview,
    )

    headers, rows, types = fetch_table_sql_preview(config, limit=limit)
    sql_query = (((config or {}).get("elements") or {}).get("table") or {}).get("sql")

    if sql_query and headers and not rows and not types:
        return [], [], [], str(headers[0])

    return list(headers or []), list(rows or []), list(types or []), None


def build_reconciled_columns(config: Dict[str, Any], limit: int = 5) -> Dict[str, Dict[str, Any]]:
    headers, _rows, column_types, error = preview_table_data(config, limit=limit)
    if error:
        raise PageOpsError(error)

    if headers and len(column_types) != len(headers):
        column_types = ["unknown"] * len(headers)

    proposed: Dict[str, Dict[str, Any]] = {}
    for header, column_type in zip(headers, column_types):
        proposed[header] = {
            "title": header,
            "link": "",
            "visible": True,
            "type": column_type,
        }
    return proposed


def merge_reconciled_columns(
    existing_columns: Dict[str, Dict[str, Any]],
    proposed_columns: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    existing_columns = existing_columns or {}
    proposed_columns = proposed_columns or {}

    existing_keys = list(existing_columns.keys())

    def _sort_key(key: str) -> int:
        try:
            return int((existing_columns.get(key) or {}).get("sort_order", 999999))
        except Exception:
            return 999999

    existing_order = sorted(existing_keys, key=_sort_key)
    ordered_existing = [key for key in existing_order if key in proposed_columns]
    new_only = [key for key in proposed_columns.keys() if key not in existing_columns]
    final_order = ordered_existing + new_only

    merged: Dict[str, Dict[str, Any]] = {}
    for index, key in enumerate(final_order):
        proposed = proposed_columns.get(key) or {}
        previous = existing_columns.get(key) or {}
        combined = {**proposed, **previous}
        if "type" in proposed:
            combined["type"] = proposed["type"]
        combined["sort_order"] = index + 1
        merged[key] = combined
    return merged


def regenerate_table_columns(config: Dict[str, Any], limit: int = 5) -> Dict[str, Dict[str, Any]]:
    table_cfg = (((config or {}).get("elements") or {}).get("table") or {})
    existing = table_cfg.get("columns") or {}
    proposed = build_reconciled_columns(config, limit=limit)
    return merge_reconciled_columns(existing, proposed)


def parse_parameter_spec(spec: str) -> Tuple[str, Dict[str, Any]]:
    raw = str(spec or "").strip()
    if not raw:
        raise PageOpsError("Parameter spec cannot be empty")

    name_part, has_default, default_part = raw.partition("=")
    typed_name, has_type, type_part = name_part.partition(":")
    name = typed_name.strip()
    param_type = (type_part.strip() if has_type else "string") or "string"
    if not name:
        raise PageOpsError(f"Invalid parameter spec '{spec}'")

    result: Dict[str, Any] = {"type": param_type}
    if has_default:
        result["default"] = _coerce_parameter_default(param_type, default_part)
    return name, result


def _coerce_parameter_default(param_type: str, value: str) -> Any:
    normalized_type = str(param_type or "string").strip().lower()
    if normalized_type in {"int", "integer"}:
        return int(value)
    if normalized_type in {"float", "number", "numeric", "decimal"}:
        return float(value)
    if normalized_type in {"bool", "boolean"}:
        lowered = str(value).strip().lower()
        if lowered in {"1", "true", "yes", "y", "on"}:
            return True
        if lowered in {"0", "false", "no", "n", "off"}:
            return False
        raise PageOpsError(f"Invalid boolean default '{value}'")
    return value


def apply_table_sql_config(
    config: Dict[str, Any],
    sql: str,
    parameters: Optional[Iterable[str]] = None,
    regenerate_columns_flag: bool = True,
    preview_limit: int = 5,
) -> Dict[str, Any]:
    next_config = deepcopy(config or {})
    next_config.setdefault("type", "Table")
    next_config.setdefault("header", {})
    next_config.setdefault("parameters", {})
    next_config.setdefault("elements", {})
    next_config["elements"].setdefault("table", {"columns": {}, "buttons": {}})
    table_cfg = next_config["elements"]["table"]
    table_cfg.setdefault("columns", {})
    table_cfg.setdefault("buttons", {})
    table_cfg["sql"] = sql.strip()

    for spec in parameters or []:
        name, param_def = parse_parameter_spec(spec)
        next_config["parameters"][name] = param_def

    if regenerate_columns_flag:
        table_cfg["columns"] = regenerate_table_columns(next_config, limit=preview_limit)

    return next_config


def summarize_page_config(config: Dict[str, Any]) -> Dict[str, Any]:
    config = config or {}
    page_type = config.get("type")
    parameters = config.get("parameters") or {}
    table_cfg = ((config.get("elements") or {}).get("table") or {})
    report_cfg = config.get("report") or {}
    label_cfg = config.get("label") or {}

    return {
        "type": page_type,
        "title": ((config.get("header") or {}).get("title")),
        "parameter_names": sorted(parameters.keys()),
        "table": {
            "has_sql": bool(table_cfg.get("sql")),
            "column_count": len(table_cfg.get("columns") or {}),
            "button_count": len(table_cfg.get("buttons") or {}),
        },
        "report": {
            "dataset_count": len((report_cfg.get("datasets") or {})),
        },
        "label": {
            "dataset_count": len((label_cfg.get("datasets") or {})),
        },
    }


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): json_safe(val) for key, val in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [json_safe(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    return value


def _load_runtime():
    import io
    from contextlib import redirect_stderr, redirect_stdout

    silence = io.StringIO()
    with redirect_stdout(silence), redirect_stderr(silence):
        from Web.app import app
        from Web.database import db
        from Web.page_system.access import get_live_page_config
        from Web.models import PageFolders, Pages, PageVersions
        from Web.page_system.rendering.helpers.form_config_normalizer import (
            normalize_page_config_for_storage,
        )

    return {
        "app": app,
        "db": db,
        "PageFolders": PageFolders,
        "Pages": Pages,
        "PageVersions": PageVersions,
        "get_live_page_config": get_live_page_config,
        "normalize_page_config_for_storage": normalize_page_config_for_storage,
    }


def _resolve_folder(session, PageFolders, selector: Any):
    if isinstance(selector, int) or (isinstance(selector, str) and selector.isdigit()):
        folder = session.query(PageFolders).get(int(selector))
        if folder:
            return folder

    selector_text = str(selector or "").strip()
    if not selector_text:
        raise PageOpsError("Folder selector is required")

    exact = session.query(PageFolders).filter(PageFolders.name.ilike(selector_text)).first()
    if exact:
        return exact
    raise PageOpsError(f"Folder '{selector}' was not found")


def _resolve_page(session, Pages, selector: Any):
    if isinstance(selector, int) or (isinstance(selector, str) and selector.isdigit()):
        page = session.query(Pages).get(int(selector))
        if page:
            return page

    selector_text = str(selector or "").strip()
    if not selector_text:
        raise PageOpsError("Page selector is required")

    by_name = session.query(Pages).filter(Pages.name.ilike(selector_text)).first()
    if by_name:
        return by_name

    by_alias = session.query(Pages).filter(Pages.alias.ilike(selector_text)).all()
    if len(by_alias) == 1:
        return by_alias[0]
    if len(by_alias) > 1:
        raise PageOpsError(f"Alias '{selector}' matched multiple pages; use the page name or id")
    raise PageOpsError(f"Page '{selector}' was not found")


def list_folders_with_pages(query: Optional[str] = None) -> List[Dict[str, Any]]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    PageFolders = runtime["PageFolders"]
    Pages = runtime["Pages"]
    PageVersions = runtime["PageVersions"]

    needle = (query or "").strip().lower()
    with app.app_context():
        folders = db.session.query(PageFolders).order_by(PageFolders.weight, PageFolders.name).all()
        results: List[Dict[str, Any]] = []
        for folder in folders:
            pages = db.session.query(Pages).filter_by(folder_id=folder.id).order_by(Pages.weight, Pages.name).all()
            serialized_pages: List[Dict[str, Any]] = []
            for page in pages:
                live = (
                    db.session.query(PageVersions)
                    .filter_by(page_id=page.id, live_version=True)
                    .order_by(PageVersions.id.desc())
                    .first()
                )
                payload = {
                    "id": int(page.id),
                    "name": page.name,
                    "alias": page.alias,
                    "type": page.type,
                    "weight": int(page.weight or 0),
                    "active": bool(page.active),
                    "visible_on_menu": bool(page.visible_on_menu),
                    "live_version": live.version if live else None,
                }
                haystack = " ".join([folder.name or "", page.name or "", page.alias or "", page.type or ""]).lower()
                if needle and needle not in haystack:
                    continue
                serialized_pages.append(payload)

            if needle and needle not in (folder.name or "").lower() and not serialized_pages:
                continue

            results.append(
                {
                    "id": int(folder.id),
                    "name": folder.name,
                    "icon": folder.icon,
                    "weight": int(folder.weight or 0),
                    "parent_id": int(folder.parent_id) if folder.parent_id is not None else None,
                    "pages": serialized_pages,
                }
            )
        return results


def inspect_page(selector: Any) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    Pages = runtime["Pages"]
    PageFolders = runtime["PageFolders"]
    get_live_page_config = runtime["get_live_page_config"]

    with app.app_context():
        page = _resolve_page(db.session, Pages, selector)
        folder = db.session.query(PageFolders).get(page.folder_id)
        _page, version, config = get_live_page_config(page.name)
        return {
            "page": {
                "id": int(page.id),
                "name": page.name,
                "alias": page.alias,
                "type": page.type,
                "folder_id": int(page.folder_id) if page.folder_id is not None else None,
                "folder_name": folder.name if folder else None,
                "active": bool(page.active),
                "visible_on_menu": bool(page.visible_on_menu),
                "weight": int(page.weight or 0),
            },
            "live_version": {
                "id": int(version.id) if version else None,
                "version": version.version if version else None,
            },
            "summary": summarize_page_config(config or {}),
            "config": json_safe(config or {}),
        }


def export_page_config(selector: Any) -> Dict[str, Any]:
    return inspect_page(selector)["config"]


def list_page_versions(selector: Any) -> List[Dict[str, Any]]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    Pages = runtime["Pages"]
    PageVersions = runtime["PageVersions"]

    with app.app_context():
        page = _resolve_page(db.session, Pages, selector)
        versions = (
            db.session.query(PageVersions)
            .filter_by(page_id=page.id)
            .order_by(PageVersions.id.desc())
            .all()
        )
        return [
            {
                "id": int(version.id),
                "version": version.version,
                "live": bool(version.live_version),
            }
            for version in versions
        ]


def create_folder(name: str, icon: str = "package", weight: Optional[int] = None, if_missing: bool = False) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    PageFolders = runtime["PageFolders"]

    folder_name = str(name or "").strip()
    if not folder_name:
        raise PageOpsError("Folder name is required")

    with app.app_context():
        existing = db.session.query(PageFolders).filter(PageFolders.name.ilike(folder_name)).first()
        if existing:
            if if_missing:
                return {
                    "id": int(existing.id),
                    "name": existing.name,
                    "icon": existing.icon,
                    "weight": int(existing.weight or 0),
                    "parent_id": int(existing.parent_id) if existing.parent_id is not None else None,
                    "created": False,
                }
            raise PageOpsError(f"Folder '{folder_name}' already exists")

        folder = PageFolders(name=folder_name, icon=(icon or "package").strip() or "package")
        if isinstance(weight, int):
            folder.weight = weight
        db.session.add(folder)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            existing = db.session.query(PageFolders).filter(PageFolders.name.ilike(folder_name)).first()
            if if_missing and existing:
                return {
                    "id": int(existing.id),
                    "name": existing.name,
                    "icon": existing.icon,
                    "weight": int(existing.weight or 0),
                    "parent_id": int(existing.parent_id) if existing.parent_id is not None else None,
                    "created": False,
                }
            raise
        return {
            "id": int(folder.id),
            "name": folder.name,
            "icon": folder.icon,
            "weight": int(folder.weight or 0),
            "parent_id": int(folder.parent_id) if folder.parent_id is not None else None,
            "created": True,
        }


def create_page(
    folder_selector: Any,
    name: str,
    alias: str,
    page_type: str = "Table",
    if_missing: bool = False,
) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    Pages = runtime["Pages"]
    PageFolders = runtime["PageFolders"]
    PageVersions = runtime["PageVersions"]

    page_name = str(name or "").strip()
    page_alias = str(alias or "").strip()
    if not page_name or not page_alias:
        raise PageOpsError("Page name and alias are required")

    canonical_type = canonicalize_page_type(page_type)

    with app.app_context():
        existing = db.session.query(Pages).filter(Pages.name.ilike(page_name)).first()
        if existing:
            if if_missing:
                return {
                    "id": int(existing.id),
                    "name": existing.name,
                    "alias": existing.alias,
                    "type": existing.type,
                    "folder_id": int(existing.folder_id),
                    "created": False,
                }
            raise PageOpsError(f"Page '{page_name}' already exists")

        folder = _resolve_folder(db.session, PageFolders, folder_selector)
        page = Pages(
            name=page_name,
            alias=page_alias,
            type=canonical_type,
            folder_id=folder.id,
            weight=99,
            active=True,
            visible_on_menu=canonical_type != "widget",
        )
        db.session.add(page)
        db.session.flush()

        version = PageVersions(
            page_id=page.id,
            version="default",
            data=build_initial_page_config(canonical_type, page_alias),
            live_version=True,
        )
        db.session.add(version)
        db.session.commit()
        return {
            "id": int(page.id),
            "name": page.name,
            "alias": page.alias,
            "type": page.type,
            "folder_id": int(page.folder_id),
            "version_id": int(version.id),
            "created": True,
        }


def duplicate_page(
    source_selector: Any,
    name: str,
    alias: Optional[str] = None,
    folder_selector: Optional[Any] = None,
) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    Pages = runtime["Pages"]
    PageFolders = runtime["PageFolders"]
    PageVersions = runtime["PageVersions"]

    new_name = str(name or "").strip()
    if not new_name:
        raise PageOpsError("New page name is required")

    with app.app_context():
        source_page = _resolve_page(db.session, Pages, source_selector)
        existing = db.session.query(Pages).filter(Pages.name.ilike(new_name)).first()
        if existing:
            raise PageOpsError(f"Page '{new_name}' already exists")

        folder_id = source_page.folder_id
        if folder_selector is not None:
            folder_id = _resolve_folder(db.session, PageFolders, folder_selector).id

        new_page = Pages(
            name=new_name,
            alias=(str(alias).strip() if alias is not None else f"{source_page.alias} (Copy)"),
            type=source_page.type,
            folder_id=folder_id,
            weight=99,
            active=source_page.active,
            visible_on_menu=source_page.visible_on_menu,
        )
        db.session.add(new_page)
        db.session.flush()

        source_versions = (
            db.session.query(PageVersions)
            .filter_by(page_id=source_page.id)
            .order_by(PageVersions.id.asc())
            .all()
        )
        for source_version in source_versions:
            db.session.add(
                PageVersions(
                    page_id=new_page.id,
                    version=source_version.version,
                    data=source_version.data,
                    live_version=source_version.live_version,
                )
            )

        db.session.commit()
        return {
            "id": int(new_page.id),
            "name": new_page.name,
            "alias": new_page.alias,
            "type": new_page.type,
            "folder_id": int(new_page.folder_id),
        }


def save_page_config(selector: Any, config: Dict[str, Any], version_name: Optional[str] = None) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    Pages = runtime["Pages"]
    PageVersions = runtime["PageVersions"]
    normalize_page_config_for_storage = runtime["normalize_page_config_for_storage"]

    with app.app_context():
        page = _resolve_page(db.session, Pages, selector)
        normalized = normalize_page_config_for_storage(config)
        from Web.page_system.config_validator import ConfigValidator
        valid, errors = ConfigValidator.validate_config(normalized, page_type=page.type)
        if not valid:
            raise PageOpsError("Configuration is invalid: " + "; ".join(errors))
        PageVersions.query.filter_by(page_id=page.id).update({PageVersions.live_version: False})
        version = PageVersions(
            page_id=page.id,
            version=(version_name or datetime.utcnow().strftime("auto %Y-%m-%d %H:%M")).strip(),
            data=normalized,
            live_version=True,
        )
        db.session.add(version)
        db.session.commit()
        return {
            "page_id": int(page.id),
            "page_name": page.name,
            "version_id": int(version.id),
            "version": version.version,
        }


def preview_table_for_page(
    selector: Any,
    config_override: Optional[Dict[str, Any]] = None,
    limit: int = 5,
) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    Pages = runtime["Pages"]
    get_live_page_config = runtime["get_live_page_config"]

    with app.app_context():
        page = _resolve_page(db.session, Pages, selector)
        _page, _version, live_config = get_live_page_config(page.name)
        config = config_override if isinstance(config_override, dict) else live_config or {}
        headers, rows, types, error = preview_table_data(config, limit=limit)
        return {
            "page_name": page.name,
            "headers": headers,
            "rows": json_safe(rows),
            "types": types,
            "error": error,
        }


def regenerate_columns_for_page(
    selector: Any,
    config_override: Optional[Dict[str, Any]] = None,
    limit: int = 5,
    apply_live: bool = False,
    version_name: Optional[str] = None,
) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    Pages = runtime["Pages"]
    get_live_page_config = runtime["get_live_page_config"]

    with app.app_context():
        page = _resolve_page(db.session, Pages, selector)
        _page, _version, live_config = get_live_page_config(page.name)
        config = deepcopy(config_override if isinstance(config_override, dict) else live_config or {})
        config.setdefault("elements", {})
        config["elements"].setdefault("table", {"columns": {}, "buttons": {}})
        columns = regenerate_table_columns(config, limit=limit)
        config["elements"]["table"]["columns"] = columns

    result = {
        "page_name": page.name,
        "column_count": len(columns),
        "columns": json_safe(columns),
        "config": json_safe(config),
    }
    if apply_live:
        saved = save_page_config(page.name, config, version_name=version_name)
        result["saved_version"] = saved
    return result


def create_table_page(
    folder_name: str,
    page_name: str,
    alias: str,
    sql: str,
    parameter_specs: Optional[Iterable[str]] = None,
    create_folder_if_missing: bool = False,
    page_if_missing: bool = False,
    version_name: Optional[str] = None,
    preview_limit: int = 5,
) -> Dict[str, Any]:
    runtime = _load_runtime()
    app = runtime["app"]
    folder = create_folder(folder_name, if_missing=create_folder_if_missing) if create_folder_if_missing else None
    folder_selector = folder["id"] if folder else folder_name
    page = create_page(folder_selector, page_name, alias, page_type="Table", if_missing=page_if_missing)
    live_config = export_page_config(page["name"])
    with app.app_context():
        config = apply_table_sql_config(
            live_config,
            sql=sql,
            parameters=parameter_specs or [],
            regenerate_columns_flag=True,
            preview_limit=preview_limit,
        )
    preview = preview_table_for_page(page["name"], config_override=config, limit=preview_limit)
    saved = save_page_config(page["name"], config, version_name=version_name)
    return {
        "folder": folder,
        "page": page,
        "preview": preview,
        "saved_version": saved,
        "summary": summarize_page_config(config),
    }
