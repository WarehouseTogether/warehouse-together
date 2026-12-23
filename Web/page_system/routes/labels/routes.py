"""Configurable label page routes."""

from __future__ import annotations

from datetime import datetime
import re
from urllib.parse import unquote

from flask import Blueprint, current_app, jsonify, render_template_string, request
from flask_security import current_user, login_required

from Web.page_system.access import check_page_access
from Web.admin.security import require_admin_json
from Web.page_system.rendering.helpers.page_runtime import (
    build_dataset_preview,
    extract_page_parameters,
    normalize_mapping_values,
    normalize_report_datasets,
    render_report_datasets,
)

labels_bp = Blueprint("labels", __name__)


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


def _is_label_page(cfg, page_obj) -> bool:
    page_type = cfg.get("type") or page_obj.type
    return str(page_type).strip().lower() == "label"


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


def _normalize_label_media(label_cfg):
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
    dpi = int(round(float(media["dpmm"]) * 25.4))
    media["dpi"] = dpi
    return media


def _load_label_config(page_name: str):
    access, error = check_page_access(page_name)
    if error:
        return None, error

    page_obj = access["page"]
    live_config = access["config"]
    if str(page_obj.type).strip().lower() != "label":
        return None, (jsonify({"error": f"Page '{page_name}' is not a label page"}), 400)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = {}
    config = payload.get("config") if isinstance(payload.get("config"), dict) else live_config

    if not _is_label_page(config, page_obj):
        return None, (jsonify({"error": f"Page '{page_name}' is not a label page"}), 400)

    return {
        "page": page_obj,
        "config": config,
        "payload": payload,
    }, None


@labels_bp.route("/gui/page/<page_name>/label/render")
@login_required
def gui_label_render(page_name):
    """Render a label page to ZPL using typed URL parameters."""
    try:
        page_name = unquote(page_name)
        access, error = check_page_access(page_name)
        if error:
            return error

        page_obj = access["page"]
        cfg = access["config"]

        if not _is_label_page(cfg, page_obj):
            return jsonify({"error": f"Page '{page_name}' is not a label page"}), 400

        parameters = extract_page_parameters(request.args, cfg, logger=current_app.logger)
        normalized_parameters = normalize_mapping_values(parameters)

        label_cfg = cfg.get("label") or {}
        datasets_cfg = label_cfg.get("datasets")
        datasets = render_report_datasets(datasets_cfg, parameters)
        dataset_aliases = _build_dataset_aliases(datasets)
        media = _normalize_label_media(label_cfg)
        title = (
            ((cfg.get("header") or {}).get("title"))
            or getattr(page_obj, "alias", None)
            or getattr(page_obj, "name", None)
            or page_name
        )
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

        return jsonify({
            "title": title,
            "parameters": normalized_parameters,
            "media": media,
            "zpl": rendered_zpl,
        })

    except Exception as e:
        try:
            from Web.database import db
            db.session.rollback()
        except Exception:
            pass
        current_app.logger.error(
            "Error rendering label page '%s': %s",
            page_name,
            e,
            exc_info=True,
        )
        return jsonify({"error": "Internal server error"}), 500


@labels_bp.route("/gui/page/<page_name>/label/preview-dataset", methods=["POST"])
@login_required
def gui_label_preview_dataset(page_name):
    """Preview a label dataset from the current unsaved config."""
    error = require_admin_json()
    if error:
        return error
    try:
        page_name = unquote(page_name)
        loaded, error = _load_label_config(page_name)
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

        label_cfg = cfg.get("label") or {}
        datasets = normalize_report_datasets(label_cfg.get("datasets"))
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
            "Error previewing label dataset for page '%s': %s",
            page_name,
            e,
            exc_info=True,
        )
        return jsonify({"error": "Internal server error"}), 500
