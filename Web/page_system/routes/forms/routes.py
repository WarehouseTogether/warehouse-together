"""
Configurable form page routes.

Handles form loading and submission for the React frontend:
- /gui/page/<name>/form/load - Load form data
- /gui/page/<name>/form/preview-load - Preview form load SQL
- /gui/page/<name>/form/submit - Submit form action
"""

import re
import uuid

from flask import Blueprint, current_app, jsonify, request, url_for
from flask_security import current_user, login_required
from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError, OperationalError, ProgrammingError

from Web.database import db
from Web.error_text import admin_error_text
from Web.page_system.access import (
    get_live_version,
    get_page_by_name,
    parse_page_config,
    user_has_access_to_page,
)
from Web.models import Pages, PageVersions
from Web.page_system.rendering.helpers.button_actions import (
    build_action_executor_config,
    build_action_parameters,
    build_action_response,
    is_form_page_type,
    is_record_page_type,
    is_table_page_type,
    is_timeline_page_type,
    load_all_matching_rows,
    normalize_navigate_config,
    render_message_template,
    resolve_button_action,
    validate_selection_requirement,
)
from urllib.parse import unquote

forms_bp = Blueprint('forms', __name__)


def _is_form_page(cfg, page_obj):
    """Check if the page type is a form."""
    page_type = cfg.get('type') or page_obj.type
    return is_form_page_type(page_type)


def _error_details_enabled() -> bool:
    return bool(current_app.debug or current_app.config.get("EXPOSE_ERROR_DETAILS", False))


def _stringify_exception(exc: Exception) -> str:
    """Prefer DB-driver/native error text when available."""
    orig = getattr(exc, "orig", None)
    return str(orig) if orig is not None else str(exc)


def _field_label_map(form_structure):
    labels = {}
    for field in form_structure or []:
        if not isinstance(field, dict):
            continue
        field_name = field.get("name")
        if field_name:
            labels[field_name] = field.get("label") or field_name
    return labels


def _parse_unique_violation_fields(detail: str):
    """Extract duplicate key fields from common Postgres/SQLite error formats."""
    fields = []
    values = {}

    # PostgreSQL: Key (code)=(A01) already exists.
    pg_match = re.search(
        r"Key \((?P<columns>[^)]+)\)=\((?P<values>[^)]*)\) already exists",
        detail,
        flags=re.IGNORECASE,
    )
    if pg_match:
        columns = [col.strip() for col in pg_match.group("columns").split(",")]
        raw_values = [val.strip() for val in pg_match.group("values").split(",")]
        fields.extend(columns)
        for idx, col in enumerate(columns):
            values[col] = raw_values[idx] if idx < len(raw_values) else None
        return fields, values

    # SQLite: UNIQUE constraint failed: locations.code, locations.warehouse_id
    sqlite_match = re.search(
        r"UNIQUE constraint failed:\s*(?P<targets>.+)",
        detail,
        flags=re.IGNORECASE,
    )
    if sqlite_match:
        for raw_target in sqlite_match.group("targets").split(","):
            col = raw_target.strip().split(".")[-1]
            if col:
                fields.append(col)

    return fields, values


def _constraint_message(exc: Exception):
    """The COMMENT ON CONSTRAINT text of a violated check or exclusion constraint, if any."""
    orig = getattr(exc, "orig", None)
    if getattr(orig, "pgcode", None) not in ("23514", "23P01"):
        return None
    diag = getattr(orig, "diag", None)
    names = {
        "schema": getattr(diag, "schema_name", None),
        "table": getattr(diag, "table_name", None),
        "constraint": getattr(diag, "constraint_name", None),
    }
    if not all(names.values()):
        return None
    try:
        # Its own connection: the failed transaction cannot run another query.
        with db.engine.connect() as connection:
            return connection.execute(
                text(
                    "SELECT obj_description(c.oid, 'pg_constraint') FROM pg_constraint c "
                    "JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace "
                    "WHERE n.nspname = :schema AND t.relname = :table AND c.conname = :constraint"
                ),
                names,
            ).scalar()
    except Exception:
        current_app.logger.warning("Constraint comment lookup failed", exc_info=True)
        return None


def _classify_submit_error(exc: Exception, form_structure):
    detail = _stringify_exception(exc)
    detail_lower = detail.lower()

    if isinstance(exc, IntegrityError):
        payload = {
            "error": "Unable to save because this action violates a database constraint.",
            "code": "constraint_violation",
        }
        comment = _constraint_message(exc)
        if comment:
            payload["error"] = comment
        elif any(token in detail_lower for token in ("duplicate key", "unique constraint", "already exists")):
            payload["error"] = "A record with the same value already exists."
            payload["code"] = "duplicate_record"
            label_map = _field_label_map(form_structure)
            dup_fields, dup_values = _parse_unique_violation_fields(detail)
            if dup_fields:
                errors = {}
                for field_name in dup_fields:
                    label = label_map.get(field_name, field_name)
                    duplicate_value = dup_values.get(field_name)
                    if duplicate_value:
                        errors[field_name] = f"{label} '{duplicate_value}' already exists."
                    else:
                        errors[field_name] = f"{label} already exists."
                if errors:
                    payload["errors"] = errors
        elif "foreign key" in detail_lower:
            payload["error"] = "One of the related values does not exist."
            payload["code"] = "foreign_key_violation"
        elif "not null" in detail_lower:
            payload["error"] = "A required value is missing."
            payload["code"] = "required_value_missing"

        return 400, payload, "warning", detail

    if isinstance(exc, DataError):
        payload = {
            "error": "One or more values have an invalid format.",
            "code": "invalid_data",
        }
        return 400, payload, "warning", detail

    orig = getattr(exc, "orig", None)
    if getattr(orig, "pgcode", None) == "P0001":
        message = (detail.splitlines() or ["Action validation failed."])[0].strip()
        payload = {
            "error": message or "Action validation failed.",
            "code": "action_validation_failed",
        }
        return 400, payload, "warning", detail

    if isinstance(exc, RuntimeError) and "REST call failed" in str(exc):
        status_code = 502
        rest_status_match = re.search(r"REST call failed \((?P<status>\d{3})\)", str(exc))
        if rest_status_match:
            rest_status = int(rest_status_match.group("status"))
            if 400 <= rest_status < 500:
                status_code = 400
        rest_payload = exc.args[1] if len(exc.args) > 1 and isinstance(exc.args[1], dict) else {}
        rest_message = (
            rest_payload.get("message")
            or rest_payload.get("error")
            or rest_payload.get("detail")
        )
        payload = {
            "error": rest_message or "Action failed while calling a downstream service.",
            "code": "downstream_action_failed",
        }
        return status_code, payload, "error", str(exc)

    if isinstance(exc, ValueError):
        message = (detail.splitlines() or ["Action validation failed."])[0].strip()
        payload = {
            "error": message or "Action validation failed.",
            "code": "action_validation_failed",
        }
        return 400, payload, "warning", detail

    if isinstance(exc, (ProgrammingError, OperationalError)):
        payload = {
            "error": "Database error while submitting this form.",
            "code": "database_error",
        }
        return 500, payload, "error", detail

    payload = {
        "error": "Unexpected error while submitting this form.",
        "code": "unexpected_error",
    }
    return 500, payload, "error", detail


def _build_submit_error_response(exc: Exception, page_name: str, action_id, form_structure):
    status_code, payload, log_level, internal_detail = _classify_submit_error(exc, form_structure)
    error_id = uuid.uuid4().hex[:12]

    log_message = (
        "Form submit failed [error_id=%s page=%s action_id=%s user_id=%s code=%s]: %s"
    )
    log_args = (
        error_id,
        page_name,
        action_id,
        getattr(current_user, "id", None),
        payload.get("code"),
        internal_detail,
    )

    if log_level == "warning":
        current_app.logger.warning(log_message, *log_args, exc_info=True)
    else:
        current_app.logger.error(log_message, *log_args, exc_info=True)

    payload["error_id"] = error_id
    if _error_details_enabled():
        payload["details"] = internal_detail
    return jsonify(payload), status_code


def _load_page_action_context(page_name: str):
    page_name = unquote(page_name)

    page_obj = get_page_by_name(page_name)
    if not page_obj:
        return None, jsonify({"error": "Page not found"}), 404
    if not bool(page_obj.active):
        return None, jsonify({"error": "Page not found"}), 404

    try:
        if not user_has_access_to_page(page_obj):
            return None, jsonify({"error": "Permission denied"}), 403
    except Exception:
        current_app.logger.exception("Error during page permission check (page action)")
        return None, jsonify({"error": "Internal server error"}), 500

    page_version = get_live_version(page_obj)
    if not page_version:
        return None, jsonify({"error": "No live version found"}), 404

    cfg = parse_page_config(page_version)
    page_type = cfg.get("type") or page_obj.type
    if not any(check(page_type) for check in (is_form_page_type, is_table_page_type, is_timeline_page_type, is_record_page_type)):
        return None, jsonify({"error": f"Page '{page_name}' does not support button actions"}), 400

    return {
        "page_name": page_name,
        "page_obj": page_obj,
        "page_version": page_version,
        "cfg": cfg,
        "page_type": page_type,
        "form_structure": cfg.get("form_structure", []),
    }, None, None


def _action_record(context, payload):
    """The record this action belongs to, as (row, error response). Both are None for a page without one."""
    from Web.page_system import records

    if is_record_page_type(context["page_type"]):
        row = records.load(context["cfg"], request.args, context["page_name"])
        if row is None:
            return None, (jsonify({"error": context["cfg"]["record"].get("not_found") or records.NOT_FOUND}), 404)
        return row, None
    if payload.get("record") is None:
        return None, None
    return records.for_section(context["page_name"], payload["record"], request.args)


def _execute_page_button_action(page_name: str, button_id: str, *, legacy_response: bool = False):
    form_structure = []
    try:
        context, error_response, status_code = _load_page_action_context(page_name)
        if error_response is not None:
            return error_response, status_code

        assert context is not None
        page_name = context["page_name"]
        cfg = context["cfg"]
        page_type = context["page_type"]
        form_structure = context["form_structure"]

        payload = request.get_json(silent=True) or {}
        form_data = payload.get("form_data") or {}
        selected_row = payload.get("selected_row") or {}
        selected_rows = payload.get("selected_rows") or []
        if not isinstance(form_data, dict):
            form_data = {}
        if not isinstance(selected_row, dict):
            selected_row = {}
        if not isinstance(selected_rows, list):
            selected_rows = []

        resolved = resolve_button_action(cfg, page_type, button_id)
        if not resolved:
            return jsonify({"error": f"Unknown button action '{button_id}'"}), 400

        action_type = str(resolved.action.get("type") or "").strip().lower()
        if action_type not in {"sql", "request", "operation", "navigate"}:
            return jsonify({"error": f"Unsupported button action type '{action_type or 'unknown'}'"}), 400
        if action_type == "sql" and not str(resolved.action.get("sql") or "").strip():
            return jsonify({"error": f"Button action '{button_id}' is missing SQL"}), 400
        if action_type == "operation" and not str(resolved.action.get("operation") or "").strip():
            return jsonify({"error": f"Button action '{button_id}' is missing an operation"}), 400

        from Web.page_system.rendering.helpers.param_utils import extract_and_cast
        url_params = extract_and_cast(request.args, cfg.get("parameters", {}), logger=current_app.logger)

        request_key = request.headers.get("Idempotency-Key") if action_type == "operation" else None
        sent = {"payload": payload, "params": request.args.to_dict()}
        if request_key:
            from Web.page_system.rendering.helpers.page_operations import repeated_page_operation

            # Checked first: the work already done may be what makes the button unavailable now.
            repeated = repeated_page_operation(
                resolved.action["operation"], page_name=page_name, button_id=button_id, request_key=request_key, payload=sent
            )
            if repeated is not None:
                return jsonify(build_action_response(
                    resolved, action_result=repeated, url_params=url_params, form_data=form_data,
                    selected_row=selected_row, selected_rows=selected_rows, db_session=db.session, pages_model=Pages,
                    logger=current_app.logger,
                ))

        record, record_error = _action_record(context, payload)
        if record_error is not None:
            return record_error
        if payload.get("select_all") is not None:
            if resolved.page_kind != "table" or resolved.action.get("selection") != "multiple":
                return jsonify({"error": "This action does not take every row"}), 400
            try:
                selected_row = {}
                selected_rows = load_all_matching_rows(
                    context["page_obj"], context["page_version"], cfg, request.args, payload["select_all"]
                )
            except ValueError as exc:
                db.session.rollback()
                return jsonify({"error": str(exc)}), 400

        from Web.page_system.conditions import behavior_state
        rows = selected_rows or ([selected_row] if selected_row else [])
        condition_context = {"form": form_data, "params": request.args.to_dict(),
                             "row": rows[0] if len(rows) == 1 and isinstance(rows[0], dict) else {},
                             "selection": {"count": len(rows)}, "record": record}
        behavior = behavior_state(resolved.button or {}, condition_context)
        if not behavior["visible"] or behavior["disabled"]:
            reason = render_message_template((resolved.button or {}).get("disabled_reason") or "", {
                "form": form_data, "row": condition_context["row"], "params": condition_context["params"], "record": record or {},
            }).strip()
            return jsonify({"error": reason or "This action is unavailable for the current values."}), 400

        if resolved.page_kind == "form" and action_type != "navigate":
            from Web.page_system.rendering.helpers.form_validator import FormValidator

            from datetime import datetime
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
            try:
                timezone = ZoneInfo(request.args.get("timezone") or "UTC")
            except (ZoneInfoNotFoundError, ValueError):
                return jsonify({"error": "Invalid timezone"}), 400
            validator = FormValidator(form_structure, logger=current_app.logger, today=datetime.now(timezone).date(), condition_context=condition_context)
            is_valid, errors = validator.validate(form_data)
            if not is_valid:
                return jsonify({"errors": errors}), 400
        else:
            selection_error = validate_selection_requirement(
                resolved.action.get("selection") or "single",
                selected_row,
                selected_rows,
            )
            if selection_error:
                return jsonify({"error": selection_error}), 400

        sql_params = build_action_parameters(
            resolved,
            url_params,
            form_data,
            selected_row,
            selected_rows,
            record=record,
            logger=current_app.logger,
        )

        try:
            if action_type == "navigate":
                action_result = {}
            elif action_type == "operation":
                from Web.page_system.rendering.helpers.page_operations import execute_page_operation

                action_result = execute_page_operation(
                    resolved.action.get("operation"),
                    sql_params,
                    page_name=page_name,
                    button_id=button_id,
                    request_key=request_key,
                    payload=sent,
                )
            else:
                action_executor_cfg = build_action_executor_config(
                    resolved, selected_row=selected_row, selected_rows=selected_rows, record=record
                )
                if not action_executor_cfg:
                    return jsonify({"error": f"Unable to execute button action '{button_id}'"}), 400

                from Web.page_system.rendering.helpers.form_action_executor import (
                    ActionExecutor,
                )

                executor = ActionExecutor(
                    action_executor_cfg,
                    resolved.form_structure,
                    logger=current_app.logger,
                )
                action_result = executor.execute(sql_params)
        except Exception as exc:
            db.session.rollback()
            return _build_submit_error_response(
                exc,
                page_name=page_name,
                action_id=button_id,
                form_structure=form_structure,
            )

        response_payload = build_action_response(
            resolved,
            action_result=action_result,
            url_params=url_params,
            form_data=form_data,
            selected_row=selected_row,
            selected_rows=selected_rows,
            db_session=db.session,
            pages_model=Pages,
            record=record,
            logger=current_app.logger,
        )

        if legacy_response:
            response_payload["action_result"] = response_payload.get("result")
            navigate = normalize_navigate_config((response_payload or {}).get("navigate"))
            if navigate and navigate.get("open_mode") == "direct":
                try:
                    response_payload["redirect_url"] = url_for(
                        "view_page",
                        page=navigate["page"],
                        **{
                            key: "" if value is None else value
                            for key, value in dict(navigate.get("params") or {}).items()
                        },
                    )
                except Exception:
                    current_app.logger.error(
                        "Legacy redirect URL resolution failed for button '%s'",
                        button_id,
                        exc_info=True,
                    )
        return jsonify(response_payload)

    except Exception as exc:
        db.session.rollback()
        return _build_submit_error_response(
            exc,
            page_name=page_name,
            action_id=button_id,
            form_structure=form_structure,
        )


@forms_bp.route('/gui/page/<page_name>/form/load')
@login_required
def gui_form_load(page_name):
    """Load initial form data using the page's load_sql and parameters.

    Returns JSON: { values: {..}, autocomplete_texts: {..} }
    """
    try:
        page_name = unquote(page_name)

        page_obj = get_page_by_name(page_name)
        if not page_obj:
            return jsonify({"error": "Page not found"}), 404
        if not bool(page_obj.active):
            return jsonify({"error": "Page not found"}), 404

        try:
            if not user_has_access_to_page(page_obj):
                return jsonify({"error": "Permission denied"}), 403
        except Exception:
            current_app.logger.exception('Error during page permission check (form load)')
            return jsonify({"error": "Internal server error"}), 500

        page_version = get_live_version(page_obj)
        if not page_version:
            return jsonify({"error": "No live version found"}), 404

        preview = '_preview_draft' in request.args
        if preview:
            from Web.page_system.routes.configuration.config import _require_admin_for_page_edit
            denied = _require_admin_for_page_edit(page_obj)
            if denied:
                return denied
            draft_id = request.args.get('_preview_draft', type=int)
            draft = PageVersions.query.filter_by(page_id=page_obj.id, id=draft_id, live_version=False).first()
            if not draft or not (draft.version or '').startswith('AI draft from '):
                return jsonify(error="Draft not found for this form"), 404
            page_version = draft

        cfg = parse_page_config(page_version)
        if not _is_form_page(cfg, page_obj):
            return jsonify({"error": f"Page '{page_name}' is not a form page"}), 400

        from Web.page_system.rendering.helpers.param_utils import extract_and_cast
        from Web.page_system.rendering.helpers.param_utils import current_user_binds
        url_params = {
            **extract_and_cast(request.args, cfg.get('parameters', {}), logger=current_app.logger),
            **current_user_binds(),
        }

        load_sql = cfg.get('load_sql') or ''
        form_structure = cfg.get('form_structure', [])
        load_source = cfg.get('load_source')
        if isinstance(load_source, dict) and load_source.get('type') == 'operation':
            # Values from a registered page operation instead of load_sql. Its
            # dict fills fields by autoPopulateColumn exactly as a load_sql row.
            from Web.page_system.rendering.helpers.form_data_loader import DataLoader
            from Web.page_system.rendering.helpers.page_operations import execute_page_operation
            operation_params = {k: v for k, v in url_params.items() if k not in ('current_user_id', 'current_user_email')}
            try:
                row = execute_page_operation(
                    load_source.get('operation'), operation_params, page_name=page_name, button_id='load_source'
                )
            except ValueError as exc:
                db.session.rollback()
                return jsonify({"error": str(exc) or "Unable to load this form"}), 400
            if row is not None and not isinstance(row, dict):
                return jsonify({"error": "The form's load operation must return an object"}), 500
            loader = DataLoader(load_sql='', form_structure=form_structure, logger=current_app.logger)
            values, autocomplete_texts = loader.fill(row or {})
            return jsonify({"values": values, "autocomplete_texts": autocomplete_texts})
        if not load_sql:
            return jsonify({"values": {}, "autocomplete_texts": {}})

        from Web.page_system.rendering.helpers.form_data_loader import DataLoader
        loader = DataLoader(load_sql=load_sql, form_structure=form_structure, logger=current_app.logger)
        if preview:
            from Web.api.sql_rule_common import normalize_rule_sql
            from sqlalchemy.exc import SQLAlchemyError
            try:
                from Web.page_system.assistant_library import preview_safe_sql
                from Web.page_system.assistant_sql import describe_error, reads_private_data
                # Previews run read-only: show the next sequence value without consuming it.
                sql = preview_safe_sql(normalize_rule_sql(load_sql))
                loader.load_sql = f"SELECT * FROM (\n{sql}\n) AS form_preview LIMIT 1"
                with db.engine.connect() as conn, conn.begin() as tx:
                    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                    conn.exec_driver_sql("SET LOCAL statement_timeout = '2500ms'")
                    # Report mistakes in the query before any row is read.
                    planned = {name: url_params.get(name) for name in text(loader.load_sql).compile().params}
                    reads_private_data(conn, loader.load_sql, planned)
                    values, autocomplete_texts = loader.load(url_params, connection=conn)
                    tx.rollback()
            except ValueError as exc:
                return jsonify(error=str(exc)[:300]), 400
            except SQLAlchemyError as exc:
                # The designer reports this message to the model, so it must not quote a row.
                return jsonify(error=f"Draft load_sql failed: {describe_error(exc)['error']}"), 400
            response = jsonify(values=values, autocomplete_texts=autocomplete_texts)
            response.cache_control.no_store = True
            return response
        values, autocomplete_texts = loader.load(url_params)
        return jsonify({"values": values, "autocomplete_texts": autocomplete_texts})

    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Error loading form data")
        if '_preview_draft' in request.args:
            return jsonify(error="The draft form could not be loaded."), 500
        return jsonify({"error": admin_error_text(e, "Unable to load this form")}), 500


@forms_bp.route('/gui/page/<page_name>/form/preview-load')
@login_required
def gui_form_preview_load(page_name):
    """Preview the form's load_sql returning headers and up to 10 rows.

    Response JSON: { headers: string[], rows: any[][] }
    """
    try:
        page_name = unquote(page_name)

        page_obj = get_page_by_name(page_name)
        if not page_obj:
            return jsonify({"error": "Page not found"}), 404
        if not bool(page_obj.active):
            return jsonify({"error": "Page not found"}), 404

        try:
            if not user_has_access_to_page(page_obj):
                return jsonify({"error": "Permission denied"}), 403
        except Exception:
            current_app.logger.exception('Error during page permission check (form preview)')
            return jsonify({"error": "Internal server error"}), 500

        page_version = get_live_version(page_obj)
        if not page_version:
            return jsonify({"error": "No live version found"}), 404

        cfg = parse_page_config(page_version)
        if not _is_form_page(cfg, page_obj):
            return jsonify({"error": f"Page '{page_name}' is not a form page"}), 400

        from Web.page_system.rendering.helpers.param_utils import extract_and_cast
        url_params = extract_and_cast(request.args, cfg.get('parameters', {}), logger=current_app.logger)

        load_sql = cfg.get('load_sql') or ''
        if not load_sql:
            return jsonify({"headers": [], "rows": []})

        limit = 10
        sql = load_sql
        try:
            if ' limit ' not in sql.lower():
                sql = f"{sql} LIMIT {limit}"
        except Exception:
            pass

        from Web.page_system.rendering.helpers.param_utils import current_user_binds
        result = db.session.execute(text(sql), {**url_params, **current_user_binds()})
        headers = list(result.keys())
        rows = [list(row) for row in result.fetchmany(limit)]
        result.close()
        db.session.rollback()
        return jsonify({"headers": headers, "rows": rows})

    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Error previewing form load_sql")
        return jsonify({"error": admin_error_text(e, "Unable to preview this form")}), 500


@forms_bp.route('/gui/page/<page_name>/form/submit', methods=['POST'])
@login_required
def gui_form_submit(page_name):
    """Submit a form action.

    Body JSON: { action_id: string, form_data: object }
    Returns: { status: 'ok', redirect_url?: string, action_result?: object }
    On validation error: 400 { errors: { field: message } }
    """
    payload = request.get_json(silent=True) or {}
    action_id = payload.get("action_id")
    if not action_id:
        return jsonify({"error": "Missing action_id"}), 400
    return _execute_page_button_action(page_name, str(action_id), legacy_response=True)


@forms_bp.route('/gui/page/<page_name>/actions/<button_id>/execute', methods=['POST'])
@login_required
def gui_page_button_action_execute(page_name, button_id):
    """Execute a canonical button-local action for form or table pages."""
    if not button_id:
        return jsonify({"error": "Missing button_id"}), 400
    return _execute_page_button_action(page_name, str(button_id))
