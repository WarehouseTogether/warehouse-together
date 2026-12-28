from __future__ import annotations

"""Action executor helper extracted from FormRenderer.

Responsible for:
  • Preparing SQL parameters (checkbox handling, UUID generation)
  • Executing *action_sql* and committing/rolling back the session
  • Returning any result row as dict (or None)

It purposefully leaves exception classification to the caller so that
FormRenderer can translate DB errors into user-facing flash messages.
"""

import re
import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Dict, List, Optional

from flask import current_app, request
from sqlalchemy import text

from Web.database import db


def _json_safe_value(value: Any) -> Any:
    """Convert SQL-oriented form values into values accepted by JSON encoders."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: _json_safe_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe_value(item) for item in value]
    return value


class ActionExecutor:
    """Runs a single action defined in the form JSON."""

    def __init__(
        self,
        action_cfg: Dict[str, Any],
        form_structure: List[Dict[str, Any]],
        logger: Optional[Any] = None,
    ) -> None:
        self.action_cfg = action_cfg
        self.form_structure = form_structure
        self.logger = logger or current_app.logger

        self.action_sql: Optional[str] = action_cfg.get("action_sql")
        self.action_id: Optional[str] = action_cfg.get("id")
        # Optional REST action configuration
        # Expected structure:
        # {
        #   "method": "POST|GET|PUT|DELETE",
        #   "url": "/api/..." or "http(s)://...",
        #   "json_mapping": { target_key: { type, value } },
        #   "query_mapping": { target_key: { type, value } },
        #   "path_mapping": { placeholder_name: { type, value } }
        # }
        self.action_rest: Optional[Dict[str, Any]] = action_cfg.get("action_rest")

    # ------------------------------------------------------------------
    # param pre-processing
    # ------------------------------------------------------------------
    def build_sql_params(self, url_params: Dict[str, Any], form_data: Dict[str, Any]) -> Dict[str, Any]:
        """Combine url_params & form_data plus checkbox + autogen_id handling."""
        sql_params: Dict[str, Any] = {**url_params}

        # Process form data with type casting based on form structure
        for field_name, value in form_data.items():
            # Find the field definition in form structure
            field_def = None
            for field in self.form_structure:
                if field.get("name") == field_name:
                    field_def = field
                    break

            if field_def:
                field_type = field_def.get("type", "string")
                # Cast the value based on field type
                sql_params[field_name] = self._cast_form_value(field_name, value, field_type)
            else:
                # No field definition found, keep as string
                sql_params[field_name] = value

        # Handle checkboxes – treat missing as False and respect explicit False
        for field in self.form_structure:
            field_name = field.get("name")
            if field.get("type") == "checkbox" and field_name:
                # React JSON may send explicit booleans; legacy HTML omitted unchecked entirely
                raw_val = form_data.get(field_name, None)
                sql_params[field_name] = bool(raw_val)

        # Generate UUIDs for autogen_id fields if missing
        for field in self.form_structure:
            if field.get("type") == "autogen_id":
                field_name = field.get("name")
                if field_name and field_name not in sql_params:
                    generated_id = str(uuid.uuid4())
                    sql_params[field_name] = generated_id
                    self.logger.debug("Generated ID for '%s': %s", field_name, generated_id)

        return sql_params

    def _cast_form_value(self, field_name: str, value: Any, field_type: str) -> Any:
        """Cast a form field value based on its type."""
        # Handle empty strings for numeric types
        if value == "" and field_type in ("number", "integer", "bigint", "float", "decimal"):
            return None

        # Import Decimal here to avoid circular imports
        from decimal import Decimal, InvalidOperation

        try:
            if field_type == "number":
                return Decimal(str(value)) if value is not None else None
            elif field_type == "checkbox":
                # Checkboxes are handled separately above
                return value
            else:
                # Default to string for all other types
                return value
        except (ValueError, InvalidOperation) as e:
            self.logger.warning(
                "Failed to cast form field '%s' (value: '%s') to type '%s': %s. Using original value.",
                field_name, value, field_type, e
            )
            return value

    def _loggable(self, sql_params: Dict[str, Any]) -> Dict[str, Any]:
        """Parameters for a debug log line, with password fields masked."""
        secrets = {f.get("name") for f in self.form_structure if isinstance(f, dict) and f.get("type") == "password"}
        return {key: ("***" if key in secrets else value) for key, value in sql_params.items()}

    # ------------------------------------------------------------------
    # main execution
    # ------------------------------------------------------------------
    def execute(self, sql_params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Execute configured actions in a safe, backward-compatible order.

        Behaviour:
        - If only action_sql is present: execute SQL and return first-row dict or None.
        - If only action_rest is present: call REST and return its JSON (if any) or None.
        - If both are present: execute SQL first (commit), then call REST. Return REST
          JSON if present; otherwise return SQL result. This preserves existing
          forwarding that depends on SQL while enabling REST side-effects.
        """
        sql_result: Optional[Dict[str, Any]] = None

        # --- SQL phase (legacy) ---
        if self.action_sql:
            self.logger.debug(
                "Executing action_sql for action '%s': %s", self.action_id, self.action_sql
            )
            self.logger.debug("With action_sql parameters: %s", self._loggable(sql_params))

            from Web.audit import push_audit_context
            from Web.page_system.rendering.helpers.param_utils import current_user_binds

            # Database triggers record who made the change.
            push_audit_context(db.session)
            # Server-set binds go last so no form, URL or row value replaces them.
            result_proxy = db.session.execute(text(self.action_sql), {**sql_params, **current_user_binds()})
            if result_proxy.returns_rows and result_proxy.rowcount > 0:
                row = result_proxy.fetchone()
                if row is not None:
                    sql_result = dict(row._mapping)
                    self.logger.debug("action_sql returned: %s", sql_result)

            # Commit regardless of DML vs SELECT to preserve legacy behaviour
            db.session.commit()
            self.logger.info("Action '%s' SQL committed successfully.", self.action_id)

        # --- REST phase (optional) ---
        rest_result: Optional[Dict[str, Any]] = None
        if self.action_rest:
            try:
                # Skip if action_rest exists but has no URL/path configured
                if (self.action_rest or {}).get("url") or (self.action_rest or {}).get("path"):
                    rest_result = self._execute_rest(sql_params, sql_result)
                else:
                    self.logger.debug("Skipping REST for action '%s' because no url/path configured.", self.action_id)
            except Exception as rest_err:
                # Do not rollback DB here (already committed). Propagate for caller handling.
                self.logger.error("REST action failed for '%s': %s", self.action_id, rest_err, exc_info=True)
                raise

        return rest_result if rest_result is not None else sql_result

    # ------------------------------------------------------------------
    # REST execution
    # ------------------------------------------------------------------
    def _execute_rest(
        self,
        sql_params: Dict[str, Any],
        sql_result: Optional[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        import requests
        from urllib.parse import quote, urljoin, urlparse

        cfg = self.action_rest or {}
        method = (cfg.get("method") or "POST").upper()
        url = cfg.get("url") or cfg.get("path")
        if not url:
            raise ValueError("action_rest requires a 'url' (or 'path')")

        url_template = str(url)
        parsed_url = urlparse(url_template)
        if parsed_url.scheme or parsed_url.netloc or url_template.startswith("//"):
            raise ValueError("External action_rest URLs are not allowed")

        # Build mapping resolver similar to forwarding
        def resolve_mapping(mapping: Dict[str, Any]) -> Dict[str, Any]:
            resolved: Dict[str, Any] = {}
            for target_key, spec in (mapping or {}).items():
                if not isinstance(spec, dict):
                    # Treat raw literal
                    resolved[target_key] = spec
                    continue
                src_type = spec.get("type")
                src_key = spec.get("value")
                if src_type == "form_field":
                    resolved[target_key] = sql_params.get(src_key)
                elif src_type == "url_param":
                    resolved[target_key] = sql_params.get(src_key)
                elif src_type in ("action_sql", "action_result"):
                    resolved[target_key] = (sql_result or {}).get(src_key)
                elif src_type == "literal":
                    resolved[target_key] = src_key
                else:
                    self.logger.warning(
                        "Unknown mapping type '%s' for key '%s' in action '%s'",
                        src_type, target_key, self.action_id,
                    )
            return resolved

        path_values = resolve_mapping(cfg.get("path_mapping", {}))

        def replace_path_placeholder(match: re.Match[str]) -> str:
            placeholder_name = match.group(1)
            if placeholder_name not in path_values:
                raise ValueError(f"Missing path_mapping value for '{placeholder_name}'")
            value = path_values.get(placeholder_name)
            if value is None or str(value).strip() == "":
                raise ValueError(f"Path mapping value for '{placeholder_name}' cannot be blank")
            return quote(str(value), safe="")

        resolved_url = re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", replace_path_placeholder, url_template)
        parsed_resolved_url = urlparse(resolved_url)
        if parsed_resolved_url.scheme or parsed_resolved_url.netloc or resolved_url.startswith("//"):
            raise ValueError("External action_rest URLs are not allowed")

        # Resolve same-application paths against a deployment-controlled origin.
        # request.host_url is intentionally not used because Host is supplied by
        # the caller and these requests carry the authenticated Flask session.
        base = str(current_app.config.get("INTERNAL_APPLICATION_URL") or "").strip()
        parsed_base = urlparse(base)
        if parsed_base.scheme not in {"http", "https"} or not parsed_base.netloc:
            raise RuntimeError("INTERNAL_APPLICATION_URL must be an absolute HTTP(S) URL")
        full_url = urljoin(base.rstrip("/") + "/", resolved_url.lstrip("/"))

        query_params = resolve_mapping(cfg.get("query_mapping", {}))
        json_body = (
            _json_safe_value(resolve_mapping(cfg.get("json_mapping", {})))
            if method in ("POST", "PUT", "PATCH", "DELETE")
            else None
        )

        # Forward session cookies and CSRF token so API sees the same
        # authenticated browser session as the page action request.
        cookie_name = current_app.config.get("SESSION_COOKIE_NAME", "session")
        session_cookie = request.cookies.get(cookie_name)
        headers = {"X-Requested-With": "XMLHttpRequest"}
        csrf_token = request.headers.get("X-CSRFToken") or request.headers.get("X-CSRF-Token")
        if csrf_token:
            headers["X-CSRFToken"] = csrf_token
        # Keep one request ID through the audit log.
        if request.headers.get("X-Request-Id"):
            headers["X-Request-Id"] = request.headers["X-Request-Id"]

        self.logger.info("Calling REST for action '%s': %s %s", self.action_id, method, full_url)
        with requests.Session() as s:
            if session_cookie:
                s.cookies.update({cookie_name: session_cookie})
            resp = s.request(method, full_url, params=query_params or None, json=json_body, headers=headers, timeout=15)

        if not (200 <= resp.status_code < 300):
            # Try to include JSON error body if any
            try:
                err_json = resp.json()
            except Exception:
                err_json = {"text": resp.text[:500]}
            raise RuntimeError(f"REST call failed ({resp.status_code})", err_json)

        # Parse JSON if any
        try:
            data = resp.json()
        except Exception:
            data = None

        return data if isinstance(data, dict) else ( {"data": data} if data is not None else None )
