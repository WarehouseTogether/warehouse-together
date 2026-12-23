from __future__ import annotations

from datetime import datetime
import base64
import re
from typing import Any, Dict, Optional

from flask import current_app, g, render_template_string
from flask_security import current_user
from sqlalchemy import func, or_

from Web.database import db
from Web.models import User
from Web.page_system.access import get_live_page_config, user_has_access_to_page
from Web.page_system.rendering.helpers.page_runtime import (
    extract_page_parameters,
    normalize_mapping_values,
    render_report_datasets,
)
from Web.printing.models import PrintJob, Printer
from Web.printing.notifications import notify_print_job_waiters


DEFAULT_LABEL_MEDIA = {
    "width_mm": 100.0,
    "height_mm": 150.0,
    "dpmm": 8,
    "orientation": "portrait",
}

RESERVED_TEMPLATE_NAMES = {
    "page",
    "parameters",
    "params",
    "data",
    "datasets",
    "generated_at",
    "current_user",
    "media",
}


class PrintingServiceError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def can_access_printable_page(page) -> bool:
    """Apply the same page policy to browser and authenticated handset users."""
    user_id = (getattr(g, "audit_actor", {}) or {}).get("user_id")
    if user_id is not None:
        user = db.session.get(User, user_id)
        return bool(user and user_has_access_to_page(page, user=user))
    if getattr(current_user, "is_authenticated", False):
        return user_has_access_to_page(page)
    # Only an authenticated global integration key retains application-wide
    # printing access; presenting a key alongside a user never overrides them.
    return bool(getattr(g, "api_key_name", None))


def get_live_printable_page(page_name: str):
    page, version, config = get_live_page_config(page_name)

    if not page:
        raise PrintingServiceError(404, "Page not found")
    if not version:
        raise PrintingServiceError(404, "No live version found")

    if not can_access_printable_page(page):
        raise PrintingServiceError(403, "Permission denied")

    return page, version, config


def resolve_printer(
    *,
    printer_id: Optional[int] = None,
    printer_code: Optional[str] = None,
    required_kind: str = "label",
) -> Printer:
    if (printer_id is None) == (not (printer_code or "").strip()):
        raise PrintingServiceError(422, "Exactly one of printer_id or printer_code is required")

    printer: Optional[Printer]
    if printer_id is not None:
        printer = db.session.get(Printer, printer_id)
        if not printer:
            raise PrintingServiceError(404, f"Printer with id '{printer_id}' not found")
    else:
        code = (printer_code or "").strip()
        printer = Printer.query.filter_by(code=code).first()
        if not printer:
            raise PrintingServiceError(404, f"Printer '{code}' not found")

    if not printer.is_active:
        raise PrintingServiceError(422, f"Printer '{printer.code}' is inactive")

    if required_kind and (printer.kind or "").strip().lower() != required_kind.strip().lower():
        raise PrintingServiceError(422, f"Printer '{printer.code}' is not a {required_kind} printer")

    return printer


def printer_query(*, active=None, kind=None, q=None, sort="name"):
    """The shared operational and compatibility printer collection."""
    query = Printer.query
    if active is not None:
        query = query.filter(Printer.is_active == active)
    if kind:
        query = query.filter(func.lower(Printer.kind) == kind.lower())
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        query = query.filter(or_(Printer.code.ilike(pattern), Printer.name.ilike(pattern), Printer.description.ilike(pattern)))
    name = (sort or "name").lstrip("-")
    column = {"name": Printer.name, "code": Printer.code, "kind": Printer.kind}.get(name, Printer.name)
    return query.order_by(column.desc() if (sort or "").startswith("-") else column.asc(), Printer.id.asc())


def create_print_job(payload):
    """Queue one raw or rendered template job through the same validation path.

    Template jobs are rendered before enqueueing, so workers only ever handle
    immutable bytes and do not need access to page definitions or SQL.
    """
    page_name = (payload.get("page_name") or "").strip()
    raw = payload.get("raw_content")
    encoded = payload.get("raw_content_base64")
    sources = sum((bool(page_name), raw not in (None, ""), encoded not in (None, "")))
    if sources != 1:
        raise PrintingServiceError(422, "Provide exactly one of page_name, raw_content or raw_content_base64")
    job_type = payload.get("job_type")
    if job_type not in (None, "raw", "template"):
        raise PrintingServiceError(422, "job_type must be raw or template")
    if job_type == "template" and not page_name or job_type == "raw" and page_name:
        raise PrintingServiceError(422, "job_type does not match the print content")
    metadata = dict(payload.get("metadata") or {})
    content_type = payload.get("content_type") or "application/zpl"
    if page_name:
        page, _version, config = get_live_printable_page(page_name)
        rendered = render_label_page_to_zpl(page, config, payload.get("params") or {})
        content = rendered["zpl"]
        content_type = "application/zpl"
        metadata.update(page_name=page.name, parameters=rendered.get("parameters") or {}, media=rendered.get("media") or {})
    elif encoded not in (None, ""):
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError):
            raise PrintingServiceError(422, "Invalid base64 print content") from None
    else:
        content = raw
    printer = resolve_printer(printer_id=payload.get("printer_id"), printer_code=payload.get("printer_code"),
                              required_kind="label" if page_name else None)
    return queue_raw_print_job(printer, content, content_type=content_type,
                               copies=payload.get("copies", 1), priority=payload.get("priority", 0),
                               requested_by=resolve_request_identity(), metadata=metadata)


def render_label_page_to_zpl(page_obj, config: Dict[str, Any], raw_params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    page_type = _page_type(page_obj, config)
    if page_type != "label":
        raise PrintingServiceError(422, f"Page '{page_obj.name}' is not a label page")

    parameters = extract_page_parameters(raw_params or {}, config, logger=current_app.logger)
    normalized_parameters = normalize_mapping_values(parameters)

    label_cfg = config.get("label") or {}
    datasets = render_report_datasets(label_cfg.get("datasets"), parameters)
    dataset_aliases = _build_dataset_aliases(datasets)
    media = _normalize_label_media(label_cfg)
    title = _page_title(page_obj, config)
    template_zpl = label_cfg.get("template_zpl") or "^XA^XZ"

    rendered_zpl = render_template_string(
        template_zpl,
        page={
            "id": page_obj.id,
            "name": page_obj.name,
            "alias": page_obj.alias,
            "type": page_obj.type,
        },
        parameters=parameters,
        params=parameters,
        data=datasets,
        datasets=datasets,
        media=media,
        generated_at=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
        current_user=current_user,
        **dataset_aliases,
    )

    return {
        "title": title,
        "parameters": normalized_parameters,
        "media": media,
        "zpl": rendered_zpl,
    }


def queue_raw_print_job(
    printer: Printer,
    zpl: str | bytes,
    *,
    copies: int = 1,
    priority: int = 0,
    requested_by: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    content_type: str = "application/zpl",
) -> PrintJob:
    if not isinstance(zpl, (str, bytes)) or not zpl:
        raise PrintingServiceError(422, "Print content must be nonempty text or bytes")
    if isinstance(copies, bool) or not isinstance(copies, int) or copies < 1:
        raise PrintingServiceError(422, "copies must be a positive integer")
    if isinstance(priority, bool) or not isinstance(priority, int):
        raise PrintingServiceError(422, "priority must be an integer")
    content = zpl.encode("utf-8") if isinstance(zpl, str) else zpl

    job = PrintJob(
        job_type="raw",
        content_type=content_type,
        printer_id=printer.id,
        raw_content=content,
        raw_content_size=len(content),
        copies=copies,
        priority=priority,
        requested_by=requested_by,
        job_metadata=metadata or None,
        status="queued",
    )
    db.session.add(job)
    db.session.commit()
    notify_print_job_waiters()
    return job


def build_printable_page_payload(page_obj, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    printable_type = _page_type(page_obj, config)
    if printable_type not in {"label", "report"}:
        return None

    payload = {
        "page_name": page_obj.name,
        "page_alias": page_obj.alias,
        "type": printable_type,
        "title": _page_title(page_obj, config),
        "parameters": _normalize_parameter_definitions(config.get("parameters")),
        "label": None,
        "report": None,
    }

    if printable_type == "label":
        label_cfg = config.get("label") or {}
        media = _normalize_label_media(label_cfg)
        payload["label"] = {
            "media": {
                "width_mm": media.get("width_mm"),
                "height_mm": media.get("height_mm"),
                "dpmm": media.get("dpmm"),
                "orientation": media.get("orientation"),
            },
            "printing": {
                "printer_code": ((label_cfg.get("printing") or {}).get("printer_code")),
                "copies": ((label_cfg.get("printing") or {}).get("copies")),
            },
        }
    elif printable_type == "report":
        report_cfg = config.get("report") or {}
        payload["report"] = {
            "has_template_html": bool(str(report_cfg.get("template_html") or "").strip()),
        }

    return payload


def resolve_request_identity() -> Optional[str]:
    if getattr(current_user, "is_authenticated", False):
        return (
            getattr(current_user, "username", None)
            or getattr(current_user, "email", None)
            or None
        )

    handset_user = getattr(g, "handset_user", None)
    if handset_user is not None:
        return (
            getattr(handset_user, "username", None)
            or getattr(handset_user, "email", None)
            or None
        )

    api_key_name = getattr(g, "api_key_name", None)
    if api_key_name:
        return f"api_key:{api_key_name}"

    return None


def _page_type(page_obj, config: Dict[str, Any]) -> str:
    return str((config.get("type") or getattr(page_obj, "type", "") or "")).strip().lower()


def _page_title(page_obj, config: Dict[str, Any]) -> str:
    return (
        ((config.get("header") or {}).get("title"))
        or getattr(page_obj, "alias", None)
        or getattr(page_obj, "name", None)
        or ""
    )


def _build_dataset_aliases(datasets):
    aliases = {}
    for name, value in (datasets or {}).items():
        if not isinstance(name, str):
            continue
        if name in RESERVED_TEMPLATE_NAMES:
            continue
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
            continue
        aliases[name] = value
    return aliases


def _normalize_label_media(label_cfg: Dict[str, Any]) -> Dict[str, Any]:
    media = dict(DEFAULT_LABEL_MEDIA)
    incoming = label_cfg.get("media") if isinstance(label_cfg, dict) else {}
    if isinstance(incoming, dict):
        for key in ("width_mm", "height_mm", "dpmm", "orientation"):
            value = incoming.get(key)
            if value in (None, ""):
                continue
            try:
                if key == "orientation":
                    media[key] = "landscape" if str(value).strip().lower() == "landscape" else "portrait"
                else:
                    media[key] = float(value) if key != "dpmm" else int(value)
            except Exception:
                continue
    media["dpi"] = int(round(float(media["dpmm"]) * 25.4))
    return media


def _normalize_parameter_definitions(parameters: Any) -> Dict[str, Dict[str, Any]]:
    normalized: Dict[str, Dict[str, Any]] = {}
    if not isinstance(parameters, dict):
        return normalized

    for name, spec in parameters.items():
        if not isinstance(name, str):
            continue
        spec = spec if isinstance(spec, dict) else {}
        normalized[name] = {
            "type": spec.get("type"),
            "description": spec.get("description"),
            "default": spec.get("default"),
        }
    return normalized
