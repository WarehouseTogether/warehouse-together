"""Configurable report page routes."""

from __future__ import annotations

from datetime import datetime
import re
from urllib.parse import unquote

from flask import Blueprint, current_app, jsonify, render_template_string, request
from flask_security import current_user, login_required
from markupsafe import Markup
from reportlab.graphics import renderSVG
from reportlab.graphics.barcode import createBarcodeDrawing
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing

from Web.page_system.access import check_page_access
from Web.admin.security import require_admin_json
from Web.page_system.rendering.helpers.page_runtime import (
    build_dataset_preview,
    extract_page_parameters,
    normalize_mapping_values,
    normalize_report_datasets,
    render_report_datasets,
)

reports_bp = Blueprint("reports", __name__)


DEFAULT_REPORT_STYLES = """
@page {
    size: A4;
    margin: 0;
}

html, body {
    margin: 0;
    padding: 0;
    background: #ffffff;
    color: #111827;
    font-family: Arial, sans-serif;
    font-size: 12px;
    line-height: 1.4;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
}

body {
    padding: 0;
}

.report-page {
    box-sizing: border-box;
    width: 210mm;
    min-height: 297mm;
    margin: 0 auto;
    padding: 12mm;
    background: #ffffff;
}

@media print {
    html, body {
        width: 210mm;
        min-height: 297mm;
    }

    .report-page {
        margin: 0;
    }
}

table {
    width: 100%;
    border-collapse: collapse;
}

th, td {
    border: 1px solid #d1d5db;
    padding: 6px 8px;
    text-align: left;
    vertical-align: top;
}

th {
    background: #f8fafc;
}
"""


REPORT_DOCUMENT_TEMPLATE = """
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{{ title }}</title>
    <style>{{ styles_css }}</style>
  </head>
  <body>{{ body_html }}</body>
</html>
"""

RESERVED_TEMPLATE_NAMES = {
    "page",
    "parameters",
    "params",
    "data",
    "datasets",
    "generated_at",
    "current_user",
}


def _is_report_page(cfg, page_obj) -> bool:
    page_type = cfg.get("type") or page_obj.type
    return str(page_type).strip().lower() == "report"


def _render_report_document(title: str, body_html: str, styles_css: str) -> str:
    if "<html" in body_html.lower():
        return body_html
    return render_template_string(
        REPORT_DOCUMENT_TEMPLATE,
        title=title,
        styles_css=Markup(styles_css or DEFAULT_REPORT_STYLES),
        body_html=Markup(body_html),
    )


def _build_dataset_aliases(datasets):
    """Expose simple dataset names as top-level Jinja aliases for convenience."""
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


def _sanitize_svg(svg_markup: str) -> str:
    cleaned = re.sub(r"^\s*<\?xml[^>]*>\s*", "", svg_markup or "", flags=re.IGNORECASE)
    cleaned = re.sub(r"<!DOCTYPE[^>]*>\s*", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _apply_svg_dimensions(svg_markup: str, *, width=None, height=None) -> str:
    svg = svg_markup
    if width is not None:
        svg = re.sub(r'(<svg\b[^>]*\swidth=")[^"]*(")', rf"\g<1>{width}\2", svg, count=1)
    if height is not None:
        svg = re.sub(r'(<svg\b[^>]*\sheight=")[^"]*(")', rf"\g<1>{height}\2", svg, count=1)
    return svg


def barcode_svg(value, *, width=None, height=None, bar_width=0.54, bar_height=36, human_readable=True):
    text_value = str(value or "").strip()
    if not text_value:
        return ""
    drawing = createBarcodeDrawing(
        "Code128",
        value=text_value,
        barWidth=float(bar_width),
        barHeight=float(bar_height),
        humanReadable=bool(human_readable),
    )
    svg = _sanitize_svg(renderSVG.drawToString(drawing))
    svg = _apply_svg_dimensions(svg, width=width, height=height)
    return Markup(svg)


def qrcode_svg(value, *, size="24mm"):
    text_value = str(value or "").strip()
    if not text_value:
        return ""
    qr = QrCodeWidget(text_value)
    bounds = qr.getBounds()
    natural_size = max(bounds[2] - bounds[0], bounds[3] - bounds[1], 1)
    drawing = Drawing(natural_size, natural_size)
    drawing.add(qr.draw())
    svg = _sanitize_svg(renderSVG.drawToString(drawing))
    svg = _apply_svg_dimensions(svg, width=size, height=size)
    svg = re.sub(
        r'(<svg\b[^>]*\sviewBox=")[^"]*(")',
        rf"\g<1>0 0 {int(natural_size)} {int(natural_size)}\2",
        svg,
        count=1,
    )
    return Markup(svg)


def _load_report_config(page_name: str):
    access, error = check_page_access(page_name)
    if error:
        return None, error

    page_obj = access["page"]
    live_config = access["config"]
    if str(page_obj.type).strip().lower() != "report":
        return None, (jsonify({"error": f"Page '{page_name}' is not a report page"}), 400)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = {}
    config = payload.get("config") if isinstance(payload.get("config"), dict) else live_config

    if not _is_report_page(config, page_obj):
        return None, (jsonify({"error": f"Page '{page_name}' is not a report page"}), 400)

    return {
        "page": page_obj,
        "config": config,
        "payload": payload,
    }, None


@reports_bp.route("/gui/page/<page_name>/report/render")
@login_required
def gui_report_render(page_name):
    """Render a report page to HTML using typed URL parameters."""
    try:
        page_name = unquote(page_name)
        access, error = check_page_access(page_name)
        if error:
            return error

        page_obj = access["page"]
        cfg = access["config"]

        if not _is_report_page(cfg, page_obj):
            return jsonify({"error": f"Page '{page_name}' is not a report page"}), 400

        parameters = extract_page_parameters(request.args, cfg, logger=current_app.logger)
        normalized_parameters = normalize_mapping_values(parameters)

        report_cfg = cfg.get("report") or {}
        datasets_cfg = report_cfg.get("datasets")
        if not datasets_cfg and isinstance(report_cfg.get("sql"), str) and report_cfg.get("sql").strip():
            datasets_cfg = {"rows": {"sql": report_cfg["sql"], "mode": "many"}}

        datasets = render_report_datasets(datasets_cfg, parameters)
        dataset_aliases = _build_dataset_aliases(datasets)
        title = (
            ((cfg.get("header") or {}).get("title"))
            or getattr(page_obj, "alias", None)
            or getattr(page_obj, "name", None)
            or page_name
        )
        template_html = report_cfg.get("template_html") or ""
        styles_css = report_cfg.get("styles_css") or DEFAULT_REPORT_STYLES

        rendered_body = render_template_string(
            template_html,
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
            generated_at=datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC"),
            current_user=current_user,
            barcode_svg=barcode_svg,
            qrcode_svg=qrcode_svg,
            **dataset_aliases,
        )
        html = _render_report_document(title, rendered_body, styles_css)

        return jsonify({
            "title": title,
            "parameters": normalized_parameters,
            "html": html,
        })

    except Exception as e:
        try:
            from Web.database import db
            db.session.rollback()
        except Exception:
            pass
        current_app.logger.error(
            "Error rendering report page '%s': %s",
            page_name,
            e,
            exc_info=True,
        )
        return jsonify({"error": "Internal server error"}), 500


@reports_bp.route("/gui/page/<page_name>/report/preview-dataset", methods=["POST"])
@login_required
def gui_report_preview_dataset(page_name):
    """Preview a report dataset from the current unsaved config."""
    error = require_admin_json()
    if error:
        return error
    try:
        page_name = unquote(page_name)
        loaded, error = _load_report_config(page_name)
        if error:
            return error

        page_obj = loaded["page"]
        cfg = loaded["config"]
        payload = loaded["payload"]

        dataset_name = str(payload.get("dataset_name") or "").strip()
        if not dataset_name:
            return jsonify({"error": "Missing dataset_name"}), 400

        raw_params = payload.get("params")
        request_values = raw_params if isinstance(raw_params, dict) else request.args
        parameters = extract_page_parameters(request_values, cfg, logger=current_app.logger)
        normalized_parameters = normalize_mapping_values(parameters)

        report_cfg = cfg.get("report") or {}
        datasets = normalize_report_datasets(report_cfg.get("datasets"))
        dataset_spec = datasets.get(dataset_name)
        if not dataset_spec:
            return jsonify({"error": f"Dataset '{dataset_name}' not found"}), 404

        preview = build_dataset_preview(dataset_name, dataset_spec, parameters)
        preview["parameters"] = normalized_parameters
        preview["page"] = {
            "id": page_obj.id,
            "name": page_obj.name,
            "alias": page_obj.alias,
            "type": page_obj.type,
        }
        return jsonify(preview)

    except Exception as e:
        try:
            from Web.database import db
            db.session.rollback()
        except Exception:
            pass
        current_app.logger.error(
            "Error previewing dataset for report page '%s': %s",
            page_name,
            e,
            exc_info=True,
        )
        return jsonify({"error": "Internal server error"}), 500
