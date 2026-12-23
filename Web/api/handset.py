from flask import jsonify, current_app, request, g
from flask.views import MethodView
from flask_security import current_user
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, post_dump, pre_load
import json
import shutil
import marshmallow as ma
import os
import ast
import re
import logging
import sqlalchemy as sa
from sqlalchemy import text
from typing import Optional

from Web.models import (
    User, Role,
    HandsetProcesses,
    HandsetProcessInstalls, HandsetProcessInstallRoles,
    HandsetProcessCategory
)
from datetime import datetime
from Web.database import db
from .auth_utils import require_session_or_api_key, validate_session_or_api_key

blp = Blueprint(
    'handset', 'handset', url_prefix='/handset',
    description='Handset API'
)


@blp.before_request
def _require_handset_api_auth():
    if request.endpoint == 'handset.HandsetSessionRecovery':
        from Handset_Server.support_auth import verify, BadData
        try:
            g.handset_recovery = verify(current_app.config['SECRET_KEY'], 'recover', request.headers.get('X-Handset-Support', ''))
        except BadData:
            abort(403, message='Invalid handset recovery authority')
        return
    validate_session_or_api_key()
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        is_admin = bool(
            getattr(current_user, "is_authenticated", False)
            and getattr(current_user, "has_role", lambda *_: False)("admin")
        )
        if not is_admin:
            abort(403, message="Administrator access is required to change handset configuration")


def _support_admin():
    if not current_user.is_authenticated or not current_user.active or not current_user.has_role('admin'):
        abort(403, message='Administrator access is required to inspect handset sessions')
    if request.method == 'POST':
        from flask_wtf.csrf import validate_csrf
        try:
            validate_csrf(request.headers.get('X-CSRFToken'))
        except Exception:
            abort(400, message='CSRF token missing or invalid')
    return current_user.id


@blp.route('/sessions')
class HandsetSessions(MethodView):
    def get(self):
        from Web.services.handset_support import proxy
        return proxy({'action': 'list', 'actor_id': _support_admin(), 'search': request.args.get('search', '')[:200]})


@blp.route('/sessions/<string:session_id>')
class HandsetSessionDetail(MethodView):
    def get(self, session_id):
        from Web.services.handset_support import proxy, operator_work
        actor_id = _support_admin()
        current_app.logger.info('Handset diagnostic history viewed', extra={'actor_id': actor_id, 'handset_session_id': session_id})
        before = request.args.get('before', type=int)
        payload, status = proxy({'action': 'detail', 'actor_id': actor_id, 'session_id': session_id, 'before': before})
        snapshot = payload.get('session') if isinstance(payload, dict) else None
        if status == 200 and snapshot and snapshot.get('user_id') and snapshot.get('status') in {'active', 'disconnected', 'resetting', 'recovery_required'}:
            snapshot['work'] = operator_work(db.session, snapshot['user_id'])
        return payload, status

    def post(self, session_id):
        from Web.services.handset_support import proxy
        actor_id = _support_admin()
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get('action') not in {'reset', 'end', 'debug_on', 'debug_off'}:
            abort(400, message='Choose a valid session action')
        return proxy({'action': data['action'], 'actor_id': actor_id, 'session_id': session_id,
                      'command_id': data.get('command_id'), 'outcome_review': data.get('outcome_review')})


@blp.route('/sessions/recovery')
class HandsetSessionRecovery(MethodView):
    def post(self):
        from Web.services.handset_support import detach_operator, proxy
        data = g.handset_recovery
        try:
            state, status = proxy({'action': 'recovery_state', 'session_id': data['session_id'],
                                   'command_id': data['command_id'], 'actor_id': data['actor_id']})
            if status != 200 or not state.get('ready'):
                abort(409, message='This recovery command is no longer ready. Refresh the session and try again.')
            result = detach_operator(db.session, user_id=data['user_id'], expected_credential=data['credential_hash'], actor_id=data['actor_id'], end_session=data.get('end_session') is True)
            return result
        except PermissionError as exc:
            db.session.rollback()
            abort(403, message=str(exc))
        except (ValueError, KeyError) as exc:
            db.session.rollback()
            abort(409, message=str(exc))

def _processes_root() -> str:
    return os.path.abspath(os.path.join(current_app.root_path, "..", "Handset_Server", "Handset", "Processes"))


def _safe_segment(value: str, default: str = "process") -> str:
    """Sanitize a string for use in a file path segment, preserving case."""
    if not value:
        return default
    # Replace non-alphanumeric (except underscore) with underscore
    sanitized = re.sub(r'[^a-zA-Z0-9_]', '_', value.strip())
    # Collapse multiple underscores
    sanitized = re.sub(r'_+', '_', sanitized).strip('_')
    return sanitized or default


def _suggest_script_location(process: HandsetProcesses) -> str:
    """
    Suggest a script location based on process_key.

    If process_key = "inbound.receivePO", returns "inbound/receivePO.py"
    If process_key = "stock.check.sku", returns "stock/check/sku.py"
    Falls back to category/name if no process_key.
    """
    existing = (process.script_location or "").strip()
    if existing:
        # Check for conflicts with other processes
        conflict = HandsetProcesses.query.filter(
            HandsetProcesses.script_location == existing,
            HandsetProcesses.id != process.id
        ).first()
        if not conflict:
            return existing

    # Derive path from process_key (requires at least one dot)
    if process.process_key and '.' in process.process_key:
        parts = process.process_key.split(".")
        folder = "/".join(_safe_segment(p) for p in parts[:-1])
        filename = _safe_segment(parts[-1])
        return f"{folder}/{filename}.py"

    # Fallback: use category/name (for processes without process_key)
    folder = _safe_segment(process.category or "Custom", "Custom")
    filename = _safe_segment(process.name or f"process_{process.id}", f"process_{process.id}")
    return f"{folder}/{filename}.py"


def _resolve_script_path(script_location: str) -> str:
    base_dir = _processes_root()
    script_path = os.path.abspath(os.path.join(base_dir, script_location))
    if not script_path.startswith(base_dir + os.sep):
        raise ValueError("Invalid script location (path traversal blocked).")
    return script_path


def _archive_existing_script(script_location: str) -> None:
    base_dir = _processes_root()
    script_path = _resolve_script_path(script_location)
    if not os.path.exists(script_path):
        return

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    rel_dir = os.path.dirname(script_location)
    base_name = os.path.basename(script_location)
    name, ext = os.path.splitext(base_name)
    archive_dir = os.path.join(base_dir, "Archive", rel_dir)
    archive_name = f"{name}_{timestamp}{ext or '.py'}"
    archive_path = os.path.abspath(os.path.join(archive_dir, archive_name))
    if not archive_path.startswith(base_dir + os.sep):
        raise ValueError("Invalid archive path (path traversal blocked).")
    os.makedirs(archive_dir, exist_ok=True)
    shutil.copy2(script_path, archive_path)


def _write_process_code(process: HandsetProcesses, code: str) -> str:
    script_location = _suggest_script_location(process)
    script_path = _resolve_script_path(script_location)
    os.makedirs(os.path.dirname(script_path), exist_ok=True)

    existing = None
    if os.path.exists(script_path):
        with open(script_path, "r", encoding="utf-8") as f:
            existing = f.read()

    if existing is not None and existing.strip() != code.strip():
        _archive_existing_script(script_location)

    with open(script_path, "w", encoding="utf-8") as f:
        f.write(code)

    if process.script_location != script_location:
        process.script_location = script_location

    return script_location


def _coerce_setting_scalar(value, setting_type):
    """Coerce a setting scalar value based on declared setting type."""
    if setting_type == "Boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        if isinstance(value, str):
            return value.strip().lower() in {"true", "1", "yes", "y", "on"}
        return bool(value)

    if setting_type == "Integer":
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    if setting_type == "Float":
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    return value


def _normalize_settings_blob(settings_raw):
    """
    Normalize settings dict to ensure declared typed values are stored in typed form.

    Supports legacy JSON-string payloads and returns a plain dict.
    """
    if settings_raw is None:
        return {}

    if isinstance(settings_raw, str):
        try:
            settings_raw = json.loads(settings_raw)
        except Exception:
            return {}

    if not isinstance(settings_raw, dict):
        return {}

    normalized = {}
    for key, setting in settings_raw.items():
        if not isinstance(setting, dict):
            normalized[key] = setting
            continue

        item = dict(setting)
        setting_type = item.get("type")
        options = item.get("options")
        if options is not None:
            if isinstance(options, (list, tuple)):
                item["options"] = [str(opt) for opt in options]
            else:
                item.pop("options", None)
        if setting_type in {"Boolean", "Integer", "Float"}:
            if "default" in item:
                item["default"] = _coerce_setting_scalar(item.get("default"), setting_type)
            if "value" in item:
                item["value"] = _coerce_setting_scalar(item.get("value"), setting_type)

        category = item.get("category")
        if category is not None:
            category = str(category).strip()
            if category:
                item["category"] = category
            else:
                item.pop("category", None)

        sort_order = item.get("sort_order", item.get("order"))
        if sort_order is not None:
            try:
                item["sort_order"] = int(sort_order)
            except (TypeError, ValueError):
                item.pop("sort_order", None)
        else:
            item.pop("sort_order", None)
        item.pop("order", None)
        normalized[key] = item

    return normalized


def _merge_settings(existing_settings_raw, incoming_settings_raw):
    """
    Merge incoming settings into existing settings by key.
    For dict values, merge shallowly so single-key updates can be patched safely.
    """
    existing = _normalize_settings_blob(existing_settings_raw)
    incoming = _normalize_settings_blob(incoming_settings_raw)

    if not incoming:
        return existing

    merged = dict(existing)
    for key, incoming_value in incoming.items():
        existing_value = merged.get(key)
        if isinstance(existing_value, dict) and isinstance(incoming_value, dict):
            next_value = dict(existing_value)
            next_value.update(incoming_value)
            setting_type = next_value.get("type")
            if setting_type in {"Boolean", "Integer", "Float"}:
                if "default" in next_value:
                    next_value["default"] = _coerce_setting_scalar(next_value.get("default"), setting_type)
                if "value" in next_value:
                    next_value["value"] = _coerce_setting_scalar(next_value.get("value"), setting_type)
            merged[key] = next_value
        else:
            merged[key] = incoming_value
    return merged


def _load_discovered_settings_for_process(process: HandsetProcesses) -> dict:
    """Load settings discovered from the process script on disk."""
    all_scripts = discover_scripts()
    script_data = next((s for s in all_scripts if s['script_location'] == process.script_location), None)
    if not script_data:
        abort(404, message="Script not found for this process")
    return _normalize_settings_blob(script_data.get('settings_definition', {}) or {})


def _repair_settings_schema(existing_settings_raw, discovered_settings_raw, keep_values: bool = True) -> dict:
    """
    Repair a settings blob against discovered script settings.

    Behavior:
    - Remove keys no longer present in discovered schema.
    - Add newly discovered keys.
    - Patch schema metadata (type/default/description) from discovered definitions.
    - Optionally preserve existing values when keys still exist.
    """
    existing = _normalize_settings_blob(existing_settings_raw)
    discovered = _normalize_settings_blob(discovered_settings_raw)

    repaired = {}
    for key, discovered_item in discovered.items():
        if not isinstance(discovered_item, dict):
            repaired[key] = discovered_item
            continue

        previous_item = existing.get(key) if isinstance(existing.get(key), dict) else {}
        next_item = dict(previous_item)
        next_item.update(discovered_item)

        if keep_values and isinstance(previous_item, dict) and "value" in previous_item:
            next_item["value"] = previous_item.get("value")
        elif "value" not in next_item:
            next_item["value"] = next_item.get("default")

        setting_type = next_item.get("type")
        if setting_type in {"Boolean", "Integer", "Float"}:
            if "default" in next_item:
                next_item["default"] = _coerce_setting_scalar(next_item.get("default"), setting_type)
            if "value" in next_item:
                next_item["value"] = _coerce_setting_scalar(next_item.get("value"), setting_type)

        repaired[key] = next_item

    return repaired


def _engine_table_columns(table_name: str) -> set[str]:
    bind = db.session.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table(table_name, schema="engine"):
        return set()
    return {column["name"] for column in inspector.get_columns(table_name, schema="engine")}


def _install_category_supported() -> bool:
    return "category" in _engine_table_columns("handset_process_installs")


def _ensure_install_category_supported() -> bool:
    if _install_category_supported():
        return True

    bind = db.session.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("handset_process_installs", schema="engine"):
        return False

    try:
        db.session.execute(
            text(
                """
                ALTER TABLE engine.handset_process_installs
                ADD COLUMN IF NOT EXISTS category VARCHAR
                """
            )
        )
        db.session.execute(
            text(
                """
                CREATE INDEX IF NOT EXISTS ix_handset_process_installs_category
                    ON engine.handset_process_installs (category)
                """
            )
        )
        return True
    except Exception:
        db.session.rollback()
        logging.exception("Failed to ensure handset install category column exists")
        return False


def _attach_install_categories(installs):
    if not installs:
        return installs

    fallback_map = {
        install.id: ((install.process.category if install.process else None) or None)
        for install in installs
    }

    resolved_map = dict(fallback_map)
    if _install_category_supported():
        rows = db.session.execute(
            text(
                """
                SELECT id, category
                  FROM engine.handset_process_installs
                 WHERE id = ANY(:install_ids)
                """
            ),
            {"install_ids": [install.id for install in installs]},
        ).fetchall()
        for row in rows:
            resolved_map[row.id] = row.category or fallback_map.get(row.id)

    for install in installs:
        install.resolved_category = resolved_map.get(install.id)

    return installs


def _update_install_category(install_id: int, category: Optional[str]) -> None:
    if not _ensure_install_category_supported():
        return

    db.session.execute(
        text(
            """
            UPDATE engine.handset_process_installs
               SET category = :category
             WHERE id = :install_id
            """
        ),
        {"install_id": install_id, "category": category},
    )


def _build_setting_entry(
    existing_entry,
    setting_type,
    default_value,
    description,
    options=None,
    category=None,
    sort_order=None,
):
    """
    Build a setting entry while preserving existing value when key already exists.
    """
    entry = {
        "default": default_value,
        "type": setting_type,
        "description": description or ""
    }

    if options is not None:
        entry["options"] = [str(opt) for opt in options]
    elif isinstance(existing_entry, dict) and isinstance(existing_entry.get("options"), list):
        entry["options"] = [str(opt) for opt in existing_entry.get("options")]

    if isinstance(existing_entry, dict) and "value" in existing_entry:
        entry["value"] = existing_entry.get("value")
    else:
        entry["value"] = default_value

    if setting_type in {"Boolean", "Integer", "Float"}:
        entry["default"] = _coerce_setting_scalar(entry.get("default"), setting_type)
        entry["value"] = _coerce_setting_scalar(entry.get("value"), setting_type)

    if category is None and isinstance(existing_entry, dict):
        category = existing_entry.get("category")
    if category is not None:
        category = str(category).strip()
        if category:
            entry["category"] = category

    if sort_order is None and isinstance(existing_entry, dict):
        sort_order = existing_entry.get("sort_order", existing_entry.get("order"))
    if sort_order is not None:
        entry["sort_order"] = int(sort_order)

    return entry


# Define Marshmallow Schemas
class HandsetProcessSchema(Schema):
    id = fields.Integer(dump_only=True)
    name = fields.String(required=True)
    default_menu_path = fields.String(allow_none=True)
    handset_path = fields.String(attribute="default_menu_path", allow_none=True, dump_only=True)
    description = fields.String(allow_none=True)
    script_location = fields.String(allow_none=True)
    active = fields.Boolean()
    settings = fields.Raw(allow_none=True) # Use Raw to handle both dict and potential legacy strings robustly
    is_template = fields.Boolean()
    category = fields.String(allow_none=True)
    
    # Process composition field
    process_key = fields.String(allow_none=True)
    is_library = fields.Boolean(load_default=False)

    @pre_load
    def map_legacy_handset_path(self, data, **kwargs):
        if isinstance(data, dict) and "default_menu_path" not in data and "handset_path" in data:
            data = dict(data)
            data["default_menu_path"] = data.pop("handset_path")
        return data

    @post_dump
    def ensure_dict_settings(self, data, **kwargs):
        if 'settings' in data and isinstance(data['settings'], str):
            try:
                data['settings'] = json.loads(data['settings'])
            except:
                data['settings'] = {}
        return data


class HandsetProcessInstallSchema(Schema):
    """
    A handset "installed" menu item (button). We keep fields simple for the handset client:
    - id is the install_id (stable per button)
    - menu_path drives folder structure
    - display_name is what shows on the handset
    - process contains the underlying process definition needed for execution
    """
    id = fields.Integer(dump_only=True)
    process_id = fields.Integer(required=True)  # underlying definition id
    menu_path = fields.String(allow_none=True)
    display_name = fields.String(required=True)
    category = fields.String(attribute="resolved_category", allow_none=True, dump_only=True)
    active = fields.Boolean()
    sort_order = fields.Integer()
    settings = fields.Raw(allow_none=True)
    process = fields.Nested(HandsetProcessSchema, dump_only=True)

    @post_dump
    def ensure_dict_settings(self, data, **kwargs):
        if 'settings' in data and isinstance(data['settings'], str):
            try:
                data['settings'] = json.loads(data['settings'])
            except:
                data['settings'] = {}
        return data


class HandsetProcessInstallCreateSchema(Schema):
    process_id = fields.Integer(required=True)
    menu_path = fields.String(allow_none=True)
    display_name = fields.String(allow_none=True)
    category = fields.String(allow_none=True)
    active = fields.Boolean(load_default=True)
    sort_order = fields.Integer(load_default=0)
    settings = fields.Raw(allow_none=True)


class HandsetProcessInstallUpdateSchema(Schema):
    menu_path = fields.String(allow_none=True)
    display_name = fields.String(allow_none=True)
    category = fields.String(allow_none=True)
    active = fields.Boolean()
    sort_order = fields.Integer()
    settings = fields.Raw(allow_none=True)

class HandsetUserSchema(Schema):
    id = fields.Integer()
    email = fields.String()
    username = fields.String()

class CreateSettingSchema(Schema):
    name = fields.String(required=True)
    type = fields.String(required=True, validate=lambda x: x in ["String", "Integer", "Boolean", "Float"])
    default_value = fields.Raw(required=True)
    description = fields.String(required=False, allow_none=True)
    options = fields.List(fields.String(), required=False, allow_none=True)
    category = fields.String(required=False, allow_none=True)
    sort_order = fields.Integer(required=False, allow_none=True)

    @pre_load
    def map_order_alias(self, data, **kwargs):
        if isinstance(data, dict) and "sort_order" not in data and "order" in data:
            data = dict(data)
            data["sort_order"] = data.pop("order")
        return data

    @ma.validates_schema
    def validate_type_and_default_value(self, data, **kwargs):
        setting_type = data.get("type")
        default_value = data.get("default_value")

        if setting_type == "Boolean" and not isinstance(default_value, bool):
            raise ma.ValidationError("default_value must be a boolean for type Boolean.")
        if setting_type == "Integer" and not isinstance(default_value, int):
            raise ma.ValidationError("default_value must be an integer for type Integer.")
        if setting_type == "String" and not isinstance(default_value, str):
            raise ma.ValidationError("default_value must be a string for type String.")
        if setting_type == "Float" and not isinstance(default_value, (int, float)):
            raise ma.ValidationError("default_value must be a number for type Float.")

        options = data.get("options")
        if options is not None:
            if setting_type != "String":
                raise ma.ValidationError("options are only supported for type String.")
            if len(options) == 0:
                raise ma.ValidationError("options must contain at least one value when provided.")
            if default_value not in options:
                raise ma.ValidationError("default_value must be one of the provided options.")

        category = data.get("category")
        if category is not None and not str(category).strip():
            data["category"] = None

class HandsetProcessRolesSchema(Schema):
    role_ids = fields.List(fields.Integer(), required=True)

class DuplicateHandsetProcessSchema(Schema):
    name = fields.String(required=False, allow_none=True)
    default_menu_path = fields.String(required=False, allow_none=True)
    handset_path = fields.String(required=False, allow_none=True, load_only=True)

    @pre_load
    def map_legacy_handset_path(self, data, **kwargs):
        if isinstance(data, dict) and "default_menu_path" not in data and "handset_path" in data:
            data = dict(data)
            data["default_menu_path"] = data.pop("handset_path")
        return data

class DiscoveredScriptSchema(Schema):
    name = fields.String()
    description = fields.String()
    category = fields.String()
    default_menu_path = fields.String()
    handset_path = fields.String(attribute="default_menu_path", dump_only=True)
    script_location = fields.String()
    settings_definition = fields.Dict()

# --- Discovery Logic (copied from process_admin.py) ---
class SettingsVisitor(ast.NodeVisitor):
    def __init__(self):
        self.settings = {}

    def _extract_literal(self, value_node):
        try:
            return ast.literal_eval(value_node)
        except Exception:
            pass

        if isinstance(value_node, ast.Constant):
            return value_node.value
        if isinstance(value_node, ast.Str):
            return value_node.s
        if isinstance(value_node, ast.Num):
            return value_node.n
        if isinstance(value_node, ast.NameConstant):
            return value_node.value
        return None

    def visit_Await(self, node):
        self.visit(node.value)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Attribute):
            if node.func.attr == 'get':
                if isinstance(node.func.value, ast.Name) and node.func.value.id == 'config':
                    self._extract_setting(node)
        elif isinstance(node.func, ast.Name):
            # Support local helper wrappers like:
            # _config_get(config, "key", default, "String", "description", options=[...])
            if node.func.id in {"_config_get"}:
                self._extract_setting_from_wrapper(node)
        self.generic_visit(node)

    def _extract_setting(self, node):
        setting_key = None
        setting_info = {
            'type': None,
            'description': None,
            'default': None,
            'options': None,
            'category': None,
            'sort_order': None,
        }
        if len(node.args) >= 1:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                setting_key = arg.value
            elif isinstance(arg, ast.Str):
                 setting_key = arg.s
        if not setting_key: return
        for keyword in node.keywords:
            arg_name = keyword.arg
            normalized_arg_name = "sort_order" if arg_name == "order" else arg_name
            if normalized_arg_name in setting_info:
                extracted_value = self._extract_literal(keyword.value)
                if extracted_value is None:
                    continue
                if normalized_arg_name == "options":
                    if isinstance(extracted_value, (list, tuple)):
                        setting_info["options"] = [str(opt) for opt in extracted_value]
                else:
                    setting_info[normalized_arg_name] = extracted_value
        if setting_info['type'] is not None and setting_info['description'] is not None and setting_info['default'] is not None:
            setting_info['value'] = setting_info['default']
            if setting_info.get("options") is None:
                setting_info.pop("options", None)
            if setting_info.get("category") is None:
                setting_info.pop("category", None)
            if setting_info.get("sort_order") is None:
                setting_info.pop("sort_order", None)
            self.settings[setting_key] = setting_info

    def _extract_setting_from_wrapper(self, node):
        """
        Extract settings from helper calls with positional args:
            _config_get(config, key, default, type, description, options=...)
        """
        setting_info = {
            'type': None,
            'description': None,
            'default': None,
            'options': None,
            'category': None,
            'sort_order': None,
        }

        if len(node.args) < 5:
            return

        config_arg = node.args[0]
        if not (isinstance(config_arg, ast.Name) and config_arg.id == "config"):
            return

        key_value = self._extract_literal(node.args[1])
        default_value = self._extract_literal(node.args[2])
        type_value = self._extract_literal(node.args[3])
        description_value = self._extract_literal(node.args[4])

        if not isinstance(key_value, str):
            return

        setting_info["default"] = default_value
        setting_info["type"] = type_value
        setting_info["description"] = description_value

        # options may be passed positionally (arg index 5) or as keyword.
        if len(node.args) >= 6:
            options_value = self._extract_literal(node.args[5])
            if isinstance(options_value, (list, tuple)):
                setting_info["options"] = [str(opt) for opt in options_value]

        for keyword in node.keywords or []:
            normalized_arg_name = "sort_order" if keyword.arg == "order" else keyword.arg
            if normalized_arg_name == "options":
                options_value = self._extract_literal(keyword.value)
                if isinstance(options_value, (list, tuple)):
                    setting_info["options"] = [str(opt) for opt in options_value]
            elif normalized_arg_name in {"category", "sort_order"}:
                setting_info[normalized_arg_name] = self._extract_literal(keyword.value)

        if (
            setting_info['type'] is not None
            and setting_info['description'] is not None
            and setting_info['default'] is not None
        ):
            setting_info['value'] = setting_info['default']
            if setting_info.get("options") is None:
                setting_info.pop("options", None)
            if setting_info.get("category") is None:
                setting_info.pop("category", None)
            if setting_info.get("sort_order") is None:
                setting_info.pop("sort_order", None)
            self.settings[key_value] = setting_info

BASE_PROCESS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../Handset_Server/Handset/Processes'))

def discover_scripts():
    scripts = []
    if not os.path.exists(BASE_PROCESS_DIR):
        return []
    for root, dirs, lfiles in os.walk(BASE_PROCESS_DIR):
        dirs[:] = [d for d in dirs if d.lower() not in {'__pycache__', 'archive', 'forks'}]
        for file in lfiles:
            if file.endswith(".py"):
                script_path_full = os.path.join(root, file)
                script_location_relative = os.path.relpath(script_path_full, BASE_PROCESS_DIR)
                metadata = {
                    'name': os.path.splitext(file)[0],
                    'description': '',
                    'category': '',
                    'default_menu_path': os.path.splitext(file)[0],
                    'script_location': script_location_relative.replace('\\', '/'),
                    'settings_definition': {}
                }
                try:
                    with open(script_path_full, 'r', encoding='utf-8') as f:
                        content = f.read()
                        name_match = re.search(r'^__name__\s*=\s*["\'](.*?)["\']', content, re.MULTILINE)
                        desc_match = re.search(r'^__description__\s*=\s*["\'](.*?)["\']', content, re.MULTILINE)
                        cat_match = re.search(r'^__category__\s*=\s*["\'](.*?)["\']', content, re.MULTILINE)
                        path_match = re.search(r'^__default_handset_path__\s*=\s*["\'](.*?)["\']', content, re.MULTILINE)
                        if name_match: metadata['name'] = name_match.group(1)
                        if desc_match: metadata['description'] = desc_match.group(1)
                        if cat_match: metadata['category'] = cat_match.group(1)
                        if path_match: metadata['default_menu_path'] = path_match.group(1)
                        try:
                            tree = ast.parse(content)
                            visitor = SettingsVisitor()
                            visitor.visit(tree)
                            metadata['settings_definition'] = visitor.settings
                        except: pass
                except: pass
                scripts.append(metadata)
    return scripts

# API Endpoints

def _user_for_handset_request(handset_id):
    """Resolve the existing user route without putting new bearer tokens in URLs.

    ``self`` uses the handset header. Token paths remain supported for older
    clients; centralized logging masks those legacy paths.
    """
    header_token = request.headers.get("X-Handset-Token")
    if handset_id == "self":
        if not header_token:
            abort(401, message="Handset token is required.")
        handset_token = header_token
    else:
        if header_token and header_token != handset_id:
            abort(403, message="Handset token mismatch.")
        handset_token = handset_id

    user = User.query.filter_by(handset_token=handset_token).first()
    if not user or not user.active:
        abort(404, message="User not found")
    return user

@blp.route('/user/<string:handset_id>')
class UserByHandsetAPI(MethodView):

    @blp.response(200, HandsetUserSchema)
    def get(self, handset_id):
        """Authenticate user and get their details"""
        user = _user_for_handset_request(handset_id)

        return user

@blp.route('/user/<string:handset_id>/processes')
class HandsetProcessPermissionsAPI(MethodView):

    @blp.response(200, HandsetProcessInstallSchema(many=True))
    def get(self, handset_id):
        """
        Legacy endpoint: return install-based menu buttons for this user.
        """
        user = _user_for_handset_request(handset_id)

        user_role_ids = [role.id for role in user.roles]

        # Get distinct install IDs the user can access (avoids duplicates when user has multiple matching roles)
        allowed_install_ids = db.session.query(HandsetProcessInstalls.id)\
            .join(HandsetProcessInstallRoles, HandsetProcessInstalls.id == HandsetProcessInstallRoles.install_id)\
            .join(Role, HandsetProcessInstallRoles.role_id == Role.id)\
            .filter(
                Role.id.in_(user_role_ids),
                HandsetProcessInstalls.active == True,
            )\
            .distinct()\
            .subquery()

        # Fetch full install objects with proper ordering
        installs = HandsetProcessInstalls.query\
            .join(HandsetProcesses, HandsetProcessInstalls.process_id == HandsetProcesses.id)\
            .filter(HandsetProcessInstalls.id.in_(allowed_install_ids))\
            .order_by(HandsetProcessInstalls.menu_path, HandsetProcessInstalls.sort_order, HandsetProcessInstalls.id)\
            .all()

        return _attach_install_categories(installs)


@blp.route('/user/<string:handset_id>/process-installs')
class HandsetProcessInstallPermissionsAPI(MethodView):

    @blp.response(200, HandsetProcessInstallSchema(many=True))
    def get(self, handset_id):
        """Retrieve list of process installs (menu buttons) a user can access."""
        user = _user_for_handset_request(handset_id)

        user_role_ids = [role.id for role in user.roles]

        # Get distinct install IDs the user can access (avoids duplicates when user has multiple matching roles)
        allowed_install_ids = db.session.query(HandsetProcessInstalls.id)\
            .join(HandsetProcessInstallRoles, HandsetProcessInstalls.id == HandsetProcessInstallRoles.install_id)\
            .join(Role, HandsetProcessInstallRoles.role_id == Role.id)\
            .filter(
                Role.id.in_(user_role_ids),
                HandsetProcessInstalls.active == True,
            )\
            .distinct()\
            .subquery()

        # Fetch full install objects with proper ordering
        installs = HandsetProcessInstalls.query\
            .join(HandsetProcesses, HandsetProcessInstalls.process_id == HandsetProcesses.id)\
            .filter(HandsetProcessInstalls.id.in_(allowed_install_ids))\
            .order_by(HandsetProcessInstalls.menu_path, HandsetProcessInstalls.sort_order, HandsetProcessInstalls.id)\
            .all()

        return _attach_install_categories(installs)


@blp.route('/process-installs')
class HandsetProcessInstallsAPI(MethodView):

    @blp.response(200, HandsetProcessInstallSchema(many=True))
    def get(self):
        """List all handset process installs."""
        return _attach_install_categories(HandsetProcessInstalls.query.all())

    @blp.arguments(HandsetProcessInstallCreateSchema)
    @blp.response(201, HandsetProcessInstallSchema)
    def post(self, new_data):
        """Create a new handset process install."""
        process = HandsetProcesses.query.get_or_404(new_data["process_id"])

        display_name = (new_data.get("display_name") or process.name or "Process").strip()
        menu_path = new_data.get("menu_path")
        if menu_path is not None:
            menu_path = menu_path.strip() or None
        else:
            menu_path = (process.default_menu_path or "").strip() or None

        category = new_data.get("category")
        if category is not None:
            category = category.strip() or None
        else:
            category = (process.category or "").strip() or None

        settings = new_data.get("settings")
        if settings is None:
            settings = process.settings
        settings = _normalize_settings_blob(settings)

        install = HandsetProcessInstalls(
            process_id=process.id,
            menu_path=menu_path,
            display_name=display_name,
            active=bool(new_data.get("active", True)),
            sort_order=int(new_data.get("sort_order", 0)),
            settings=settings,
        )
        db.session.add(install)
        db.session.commit()
        _update_install_category(install.id, category)
        if _install_category_supported():
            db.session.commit()
        return _attach_install_categories([install])[0]


@blp.route('/process-installs/<int:install_id>')
class HandsetProcessInstallDetailAPI(MethodView):

    @blp.response(200, HandsetProcessInstallSchema)
    def get(self, install_id):
        """Get install details including underlying process definition."""
        install = HandsetProcessInstalls.query.get_or_404(install_id)
        return _attach_install_categories([install])[0]

    @blp.arguments(HandsetProcessInstallUpdateSchema)
    @blp.response(200, HandsetProcessInstallSchema)
    def patch(self, update_data, install_id):
        """Update an install (menu button)."""
        install = HandsetProcessInstalls.query.get_or_404(install_id)
        for field, value in update_data.items():
            if field == "settings":
                value = _merge_settings(install.settings, value)
            elif field in {"menu_path", "display_name", "category"} and value is not None:
                value = value.strip() or None
            if field == "category":
                _update_install_category(install.id, value)
                continue
            setattr(install, field, value)
        db.session.commit()
        return _attach_install_categories([install])[0]

    @blp.response(204)
    def delete(self, install_id):
        """Delete an install."""
        install = HandsetProcessInstalls.query.get_or_404(install_id)
        db.session.delete(install)
        db.session.commit()
        return ""


@blp.route('/process-installs/<int:install_id>/settings')
class HandsetProcessInstallSettings(MethodView):

    def get(self, install_id):
        """Retrieve settings for a specific install."""
        install = HandsetProcessInstalls.query.filter_by(id=install_id).first()
        if not install:
            abort(404, message="Install not found")
        normalized = _normalize_settings_blob(install.settings)
        if normalized != (install.settings or {}):
            install.settings = normalized
            db.session.commit()
        return normalized

    @blp.arguments(CreateSettingSchema, location="json")
    @blp.response(201)
    def post(self, new_setting_data, install_id):
        """Create a new setting for the given install (same shape as legacy process settings)."""
        install = HandsetProcessInstalls.query.filter_by(id=install_id).first()
        if not install:
            abort(404, message="Install not found")

        existing_settings = _normalize_settings_blob(install.settings)

        setting_name = new_setting_data["name"]
        setting_type = new_setting_data["type"]
        default_value = new_setting_data["default_value"]
        description = new_setting_data.get("description", "")
        options = new_setting_data.get("options")
        category = new_setting_data.get("category")
        sort_order = new_setting_data.get("sort_order")

        existing_entry = existing_settings.get(setting_name)
        existing_settings[setting_name] = _build_setting_entry(
            existing_entry=existing_entry,
            setting_type=setting_type,
            default_value=default_value,
            description=description,
            options=options,
            category=category,
            sort_order=sort_order,
        )
        install.settings = existing_settings
        db.session.commit()

        return {
            "message": (
                f"Setting '{setting_name}' created on install {install_id}."
                if existing_entry is None
                else f"Setting '{setting_name}' already existed on install {install_id}; value preserved."
            ),
            "settings": existing_settings
        }


@blp.route('/process-installs/<int:install_id>/refresh-settings')
class HandsetProcessInstallSettingsRefresh(MethodView):

    @blp.response(200, HandsetProcessInstallSchema)
    def post(self, install_id):
        """Repair settings from script definitions while preserving existing values."""
        install = HandsetProcessInstalls.query.get_or_404(install_id)
        process = HandsetProcesses.query.get_or_404(install.process_id)

        discovered_settings = _load_discovered_settings_for_process(process)
        repaired_process_settings = _repair_settings_schema(
            process.settings,
            discovered_settings,
            keep_values=True
        )
        repaired_install_settings = _repair_settings_schema(
            install.settings,
            discovered_settings,
            keep_values=True
        )

        changed = False
        if repaired_process_settings != _normalize_settings_blob(process.settings):
            process.settings = repaired_process_settings
            changed = True
        if repaired_install_settings != _normalize_settings_blob(install.settings):
            install.settings = repaired_install_settings
            changed = True

        if changed:
            db.session.commit()

        return _attach_install_categories([install])[0]


@blp.route('/process-installs/<int:install_id>/reset-defaults')
class HandsetProcessInstallSettingsResetDefaults(MethodView):

    @blp.response(200, HandsetProcessInstallSchema)
    def post(self, install_id):
        """Reset install setting values to discovered defaults while repairing schema."""
        install = HandsetProcessInstalls.query.get_or_404(install_id)
        process = HandsetProcesses.query.get_or_404(install.process_id)

        discovered_settings = _load_discovered_settings_for_process(process)
        reset_install_settings = _repair_settings_schema(
            install.settings,
            discovered_settings,
            keep_values=False
        )

        if reset_install_settings != _normalize_settings_blob(install.settings):
            install.settings = reset_install_settings
            db.session.commit()

        return _attach_install_categories([install])[0]


@blp.route('/process-installs/<int:install_id>/roles')
class HandsetProcessInstallRolesAPI(MethodView):
    @require_session_or_api_key
    def get(self, install_id):
        """Get roles assigned to an install."""
        try:
            roles = db.session.query(Role.id).join(
                HandsetProcessInstallRoles, Role.id == HandsetProcessInstallRoles.role_id
            ).filter(HandsetProcessInstallRoles.install_id == install_id).all()
            return jsonify([r[0] for r in roles])
        except Exception as e:
            logging.error(f"Error in HandsetProcessInstallRolesAPI.get: {e}")
            abort(500, message="Internal server error")

    @require_session_or_api_key
    @blp.arguments(HandsetProcessRolesSchema)
    def post(self, role_data, install_id):
        """Assign roles to an install."""
        try:
            install = HandsetProcessInstalls.query.get_or_404(install_id)
            role_ids = role_data['role_ids']

            HandsetProcessInstallRoles.query.filter_by(install_id=install_id).delete()
            for rid in role_ids:
                db.session.add(HandsetProcessInstallRoles(install_id=install.id, role_id=rid))

            db.session.commit()
            return {"status": "success", "role_ids": role_ids}
        except Exception as e:
            db.session.rollback()
            logging.error(f"Error in HandsetProcessInstallRolesAPI.post: {e}")
            abort(500, message="Internal server error")


@blp.route('/processes/discover')
class HandsetProcessDiscoveryAPI(MethodView):
    @blp.response(200, DiscoveredScriptSchema(many=True))
    def get(self):
        """Discover new handset processes from scripts"""
        return discover_scripts()


@blp.route('/processes/by-key/<string:process_key>')
class HandsetProcessByKeyAPI(MethodView):
    @blp.response(200, HandsetProcessSchema)
    def get(self, process_key):
        """Find a process by its stable process_key (for sub-process calling)"""
        process = HandsetProcesses.query.filter_by(process_key=process_key, active=True).first()
        if not process:
            abort(404, message=f"Process with key '{process_key}' not found or inactive")
        return process


@blp.route('/processes')
class HandsetProcessesAPI(MethodView):
    @blp.response(200, HandsetProcessSchema(many=True))
    def get(self):
        """List all handset processes"""
        return HandsetProcesses.query.filter_by(is_template=False).all()

    @blp.arguments(HandsetProcessSchema)
    @blp.response(201, HandsetProcessSchema)
    def post(self, new_data):
        """Create a new handset process"""
        # Validate process_key format (must contain at least one dot if provided)
        process_key = new_data.get('process_key')
        if process_key and '.' not in process_key:
            abort(400, message="process_key must contain at least one dot (e.g., 'category.processName')")

        if "settings" in new_data:
            new_data["settings"] = _normalize_settings_blob(new_data.get("settings"))

        process = HandsetProcesses(**new_data)
        db.session.add(process)
        db.session.commit()
        return process

@blp.route('/processes/templates')
class HandsetProcessTemplatesAPI(MethodView):
    @blp.response(200, HandsetProcessSchema(many=True))
    def get(self):
        """List all handset process templates"""
        return HandsetProcesses.query.filter_by(is_template=True).all()

@blp.route('/processes/<int:process_id>')
class HandsetProcessDetailAPI(MethodView):
    @blp.response(200, HandsetProcessSchema)
    def get(self, process_id):
        """Get details of a specific process"""
        return HandsetProcesses.query.get_or_404(process_id)

    @blp.arguments(HandsetProcessSchema(partial=True))
    @blp.response(200, HandsetProcessSchema)
    def patch(self, update_data, process_id):
        """Update a process"""
        # Validate process_key format (must contain at least one dot if provided)
        process_key = update_data.get('process_key')
        if process_key and '.' not in process_key:
            abort(400, message="process_key must contain at least one dot (e.g., 'category.processName')")

        process = HandsetProcesses.query.get_or_404(process_id)
        for field, value in update_data.items():
            if field == "settings":
                value = _merge_settings(process.settings, value)
            setattr(process, field, value)
        db.session.commit()
        return process

    @blp.response(204)
    def delete(self, process_id):
        """Delete a process"""
        process = HandsetProcesses.query.get_or_404(process_id)
        try:
            install_ids = [
                row[0] for row in db.session.query(HandsetProcessInstalls.id)
                .filter_by(process_id=process_id).all()
            ]
            if install_ids:
                HandsetProcessInstallRoles.query.filter(
                    HandsetProcessInstallRoles.install_id.in_(install_ids)
                ).delete(synchronize_session=False)
                HandsetProcessInstalls.query.filter(
                    HandsetProcessInstalls.id.in_(install_ids)
                ).delete(synchronize_session=False)

            db.session.delete(process)
            db.session.commit()
            return ""
        except Exception as e:
            db.session.rollback()
            logging.error(f"Error deleting handset process {process_id}: {e}")
            abort(500, message=f"Error deleting process: {e}")

@blp.route('/processes/<int:process_id>/duplicate')
class HandsetProcessDuplicateAPI(MethodView):
    @require_session_or_api_key
    @blp.arguments(DuplicateHandsetProcessSchema)
    @blp.response(201, HandsetProcessSchema)
    def post(self, data, process_id):
        """Duplicate a process definition."""
        source_process = HandsetProcesses.query.get_or_404(process_id)
        
        # Determine new name
        new_name = data.get('name') or f"{source_process.name} (Copy)"
        
        # Handle unique process_key
        new_process_key = None
        if source_process.process_key:
            timestamp = datetime.utcnow().strftime('%Y%m%d%H%M%S')
            new_process_key = f"{source_process.process_key}_copy_{timestamp}"
            
        # Create new process definition
        new_process = HandsetProcesses(
            name=new_name,
            description=source_process.description,
            default_menu_path=source_process.default_menu_path,
            script_location=source_process.script_location,
            active=source_process.active,
            settings=source_process.settings,
            category=source_process.category,
            process_key=new_process_key,
            is_library=source_process.is_library
        )
        
        db.session.add(new_process)
        db.session.commit()
        return new_process


@blp.route('/processes/<int:process_id>/flow')
class HandsetProcessFlowAPI(MethodView):
    @blp.response(200)
    def get(self, process_id):
        """Screens and flow derived from the process source. Read-only; the script is not run."""
        from pathlib import Path
        from Handset_Server.process_catalog.flow import extract_flow

        process = HandsetProcesses.query.get_or_404(process_id)
        try:
            flow = extract_flow(Path(_resolve_script_path(process.script_location or "")))
        except (ValueError, OSError):
            abort(404, message="Script not found or not readable for this process")
        return _flow_for_install(flow, process_id, request.args.get("install_id", type=int))


def _flow_for_install(flow, process_id, install_id):
    """Narrow a flow to what one installed app shows, using that app's settings."""
    if not install_id:
        return flow
    from Handset_Server.process_catalog.flow import apply_settings

    install = HandsetProcessInstalls.query.filter_by(id=install_id, process_id=process_id).first()
    if not install:
        abort(404, message="App not found for this process")
    values = {}
    for key, setting in _normalize_settings_blob(install.settings).items():
        if not isinstance(setting, dict):
            values[key] = setting
        elif "value" in setting:
            values[key] = setting["value"]
    return apply_settings(flow, values)


class HandsetFlowTextSpanSchema(Schema):
    line = fields.Int(required=True)
    col = fields.Int(required=True)
    end_line = fields.Int(required=True)
    end_col = fields.Int(required=True)


class HandsetFlowTextEditSchema(Schema):
    span = fields.Nested(HandsetFlowTextSpanSchema, required=True)
    expected_text = fields.Str(required=True)
    text = fields.Str(required=True)
    install_id = fields.Int(load_default=None, allow_none=True)
    # Set when the text lives in a shared flow rather than the process script.
    file = fields.Str(load_default=None, allow_none=True)


def _handset_source_root() -> str:
    return os.path.dirname(_processes_root())


def _resolve_shared_source(location: str) -> str:
    """A shared handset source file, named relative to the Handset folder (e.g. Common/Flows/x.py)."""
    base_dir = _handset_source_root()
    path = os.path.abspath(os.path.join(base_dir, location))
    if not path.startswith(base_dir + os.sep) or not path.endswith(".py") or not os.path.isfile(path):
        raise ValueError("Invalid shared source file.")
    return path


def _archive_shared_source(path: str) -> None:
    """Keep the previous copy of a shared file next to the archived process scripts."""
    relative = os.path.relpath(path, _handset_source_root())
    name, ext = os.path.splitext(os.path.basename(relative))
    archive_dir = os.path.join(_processes_root(), "Archive", "Shared", os.path.dirname(relative))
    os.makedirs(archive_dir, exist_ok=True)
    shutil.copy2(path, os.path.join(archive_dir, f"{name}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}{ext}"))


def _require_handset_admin():
    if not (getattr(current_user, "is_authenticated", False) and current_user.has_role("admin")):
        abort(403, message="Administrator access is required")


@blp.route('/processes/<int:process_id>/flow/text')
class HandsetProcessFlowTextAPI(MethodView):
    @blp.arguments(HandsetFlowTextEditSchema)
    @blp.response(200)
    def patch(self, edit, process_id):
        """Rewrite one screen's text and return the process's new flow.

        The text is in the process script, or in the shared flow named by ``file``,
        in which case every process using that flow changes. Administrators only
        (enforced for every write on this blueprint). The previous file is archived
        first; the change applies from the next launch.
        """
        from pathlib import Path
        from Handset_Server.process_catalog.flow import TextEditError, extract_flow, replace_text

        process = HandsetProcesses.query.get_or_404(process_id)
        script_location = process.script_location or ""
        shared = edit.get("file")
        try:
            script_path = Path(_resolve_script_path(script_location))
            if shared:
                shared_path = _resolve_shared_source(shared)
                replace_text(
                    Path(shared_path), edit["span"], edit["expected_text"], edit["text"],
                    before_write=lambda: _archive_shared_source(shared_path),
                )
                flow = extract_flow(script_path)
            else:
                flow = replace_text(
                    script_path, edit["span"], edit["expected_text"], edit["text"],
                    before_write=lambda: _archive_existing_script(script_location),
                )
        except TextEditError as exc:
            abort(409, message=str(exc))
        except (ValueError, OSError):
            abort(404, message="Script not found or not writable for this process")
        logging.getLogger(__name__).info(
            "Handset screen text edited in %s line %s by user %s",
            shared or script_location, edit["span"]["line"], getattr(current_user, "id", None),
        )
        return _flow_for_install(flow, process_id, edit.get("install_id"))


@blp.route('/processes/<int:process_id>/flow/source')
class HandsetProcessFlowSourceAPI(MethodView):
    @blp.response(200)
    def get(self, process_id):
        """The source lines behind one part of a process, for reading only. Administrators only."""
        _require_handset_admin()
        process = HandsetProcesses.query.get_or_404(process_id)
        shared = request.args.get("file")
        first = max(1, request.args.get("line", default=1, type=int))
        last = request.args.get("end_line", default=first, type=int)
        try:
            path = _resolve_shared_source(shared) if shared else _resolve_script_path(process.script_location or "")
            with open(path, "r", encoding="utf-8") as source:
                lines = source.read().splitlines()
        except (ValueError, OSError):
            abort(404, message="Source not found for this process")
        last = min(max(first, last), len(lines), first + 400)
        return {"line": first, "end_line": last, "lines": lines[first - 1:last]}


FORKS_FOLDER = "Forks"


@blp.route('/process-installs/<int:install_id>/fork')
class HandsetProcessInstallForkAPI(MethodView):
    @blp.response(201, HandsetProcessInstallSchema)
    def post(self, install_id):
        """Give one installed app its own copy of its process script.

        The script is copied into the Forks folder, a new process definition points
        at the copy, and this app is moved onto it. Other apps keep the base process.
        The app's settings, roles and menu placement are unchanged.
        """
        install = HandsetProcessInstalls.query.get_or_404(install_id)
        base = HandsetProcesses.query.get_or_404(install.process_id)
        base_location = base.script_location or ""
        if base_location.startswith(FORKS_FOLDER + "/"):
            abort(409, message="This app already has its own copy of the process.")
        try:
            base_path = _resolve_script_path(base_location)
            if not os.path.isfile(base_path):
                raise ValueError("missing")
            stem = os.path.splitext(os.path.basename(base_location))[0]
            fork_location = "/".join(
                part for part in (FORKS_FOLDER, os.path.dirname(base_location), f"{stem}__app_{install.id}.py") if part
            )
            fork_path = _resolve_script_path(fork_location)
        except ValueError:
            abort(404, message="Script not found for this process")
        if os.path.exists(fork_path):
            abort(409, message="A copy for this app already exists on disk.")

        os.makedirs(os.path.dirname(fork_path), exist_ok=True)
        shutil.copy2(base_path, fork_path)
        try:
            fork = HandsetProcesses(
                name=f"{base.name} ({install.display_name if install.display_name != base.name else 'own copy'})",
                description=base.description,
                default_menu_path=base.default_menu_path,
                script_location=fork_location,
                active=base.active,
                settings=base.settings,
                category=base.category,
                process_key=f"{base.process_key}_app_{install.id}" if base.process_key else None,
                is_library=base.is_library,
            )
            db.session.add(fork)
            db.session.flush()
            install.process_id = fork.id
            db.session.commit()
        except Exception:
            db.session.rollback()
            os.remove(fork_path)
            raise
        logging.getLogger(__name__).info(
            "Handset app %s forked %s to %s by user %s",
            install.id, base_location, fork_location, getattr(current_user, "id", None),
        )
        return _attach_install_categories([install])[0]


@blp.route('/processes/<int:process_id>/settings')
class HandsetProcessSettings(MethodView):

    def get(self, process_id):
        """
        Retrieve settings for a specific process.
        """
        if not process_id:
            abort(400, message="Process ID is required")

        process = HandsetProcesses.query.filter_by(id=process_id).first()
        if not process:
            abort(404, message="Process not found")

        normalized = _normalize_settings_blob(process.settings)
        if normalized != (process.settings or {}):
            process.settings = normalized
            db.session.commit()
        return normalized

    # POST method to create a new setting
    @blp.arguments(CreateSettingSchema, location="json")
    @blp.response(201)
    def post(self, new_setting_data, process_id):
        """
        Create a new setting for the given process.
        
        Expected JSON body:
        {
          "name": "capture_lpn",
          "type": "Boolean",
          "default_value": true,
          "description": "Should users scan an LPN during receipt..."
        }
        """
        if not process_id:
            abort(400, message="Process ID is required")

        process = HandsetProcesses.query.filter_by(id=process_id).first()
        if not process:
            abort(404, message="Process not found")

        existing_settings = _normalize_settings_blob(process.settings)

        # Extract fields from the validated data
        setting_name = new_setting_data["name"]
        setting_type = new_setting_data["type"]
        default_value = new_setting_data["default_value"]
        description = new_setting_data.get("description", "")
        options = new_setting_data.get("options")
        category = new_setting_data.get("category")
        sort_order = new_setting_data.get("sort_order")

        existing_entry = existing_settings.get(setting_name)
        existing_settings[setting_name] = _build_setting_entry(
            existing_entry=existing_entry,
            setting_type=setting_type,
            default_value=default_value,
            description=description,
            options=options,
            category=category,
            sort_order=sort_order,
        )

        # Update the process settings (this triggers SQLAlchemy change detection)
        process.settings = existing_settings

        # Save changes to the database
        db.session.commit()

        return {
            "message": (
                f"Setting '{setting_name}' created on process {process_id}."
                if existing_entry is None
                else f"Setting '{setting_name}' already existed on process {process_id}; value preserved."
            ),
            "settings": existing_settings
        }

@blp.route('/config')
class HandsetConfigAPI(MethodView):
    
    @require_session_or_api_key
    def get(self):
        """Get handset configuration for React app"""
        handset_server_port = int(os.getenv('HANDSET_SERVER_PORT', '8081'))
        
        return jsonify({
            "handset_server_port": handset_server_port,
            "status": "ok"
        })


# --- Handset Process Categories API ---

class HandsetProcessCategorySchema(Schema):
    id = fields.Integer(dump_only=True)
    name = fields.String(required=True)
    sort_order = fields.Integer(load_default=0)


class HandsetProcessCategoryUpdateSchema(Schema):
    name = fields.String()
    sort_order = fields.Integer()


class HandsetProcessCategoryReorderSchema(Schema):
    ordered_ids = fields.List(fields.Integer(), required=True)


@blp.route('/process-categories')
class HandsetProcessCategoriesAPI(MethodView):

    @blp.response(200, HandsetProcessCategorySchema(many=True))
    def get(self):
        """List all process categories ordered by sort_order"""
        return HandsetProcessCategory.query.order_by(HandsetProcessCategory.sort_order).all()

    @blp.arguments(HandsetProcessCategorySchema)
    @blp.response(201, HandsetProcessCategorySchema)
    def post(self, data):
        """Create a new process category"""
        name = (data.get('name') or '').strip()
        if not name:
            abort(400, message="Category name is required")
        existing = HandsetProcessCategory.query.filter_by(name=name).first()
        if existing:
            abort(409, message=f"Category '{name}' already exists")
        max_order = db.session.query(db.func.coalesce(db.func.max(HandsetProcessCategory.sort_order), -1)).scalar()
        cat = HandsetProcessCategory(
            name=name,
            sort_order=data.get('sort_order', max_order + 1)
        )
        db.session.add(cat)
        db.session.commit()
        return cat


@blp.route('/process-categories/<int:category_id>')
class HandsetProcessCategoryDetailAPI(MethodView):

    @blp.arguments(HandsetProcessCategoryUpdateSchema)
    @blp.response(200, HandsetProcessCategorySchema)
    def patch(self, data, category_id):
        """Update a process category name or sort_order"""
        cat = HandsetProcessCategory.query.get_or_404(category_id)
        new_name = data.get('name')
        if new_name is not None:
            new_name = new_name.strip()
            if not new_name:
                abort(400, message="Category name cannot be empty")
            conflict = HandsetProcessCategory.query.filter(
                HandsetProcessCategory.name == new_name,
                HandsetProcessCategory.id != category_id
            ).first()
            if conflict:
                abort(409, message=f"Category '{new_name}' already exists")
            old_name = cat.name
            cat.name = new_name
            # Update process defaults and installs that reference the old name.
            if old_name != new_name:
                HandsetProcesses.query.filter_by(category=old_name).update({'category': new_name})
                HandsetProcessInstalls.query.filter_by(category=old_name).update({'category': new_name})
        if 'sort_order' in data:
            cat.sort_order = data['sort_order']
        db.session.commit()
        return cat

    @blp.response(204)
    def delete(self, category_id):
        """Delete a process category and null out processes/installs using it."""
        cat = HandsetProcessCategory.query.get_or_404(category_id)
        HandsetProcesses.query.filter_by(category=cat.name).update({'category': None})
        HandsetProcessInstalls.query.filter_by(category=cat.name).update({'category': None})
        db.session.delete(cat)
        db.session.commit()
        return ""


@blp.route('/process-categories/reorder')
class HandsetProcessCategoryReorderAPI(MethodView):

    @blp.arguments(HandsetProcessCategoryReorderSchema)
    @blp.response(200, HandsetProcessCategorySchema(many=True))
    def post(self, data):
        """Reorder categories by providing ordered list of IDs"""
        ordered_ids = data['ordered_ids']
        cats = HandsetProcessCategory.query.filter(HandsetProcessCategory.id.in_(ordered_ids)).all()
        cat_map = {c.id: c for c in cats}
        for idx, cid in enumerate(ordered_ids):
            if cid in cat_map:
                cat_map[cid].sort_order = idx
        db.session.commit()
        return HandsetProcessCategory.query.order_by(HandsetProcessCategory.sort_order).all()
