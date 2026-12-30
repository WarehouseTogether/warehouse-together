from __future__ import annotations

import importlib.util
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import text

from Web.permissions import BUILTIN_ROLE_NAMES, LEGACY_ROLE_MAPPING


CATALOG_DIR = Path(__file__).resolve().parent
REPO_ROOT = CATALOG_DIR.parents[1]
WEB_ROOT = REPO_ROOT / "Web"
MANIFEST_PATH = CATALOG_DIR / "manifest.json"
ENGINE_SCHEMA = "engine"
CATALOG_SCHEMA_VERSION = 1
STATE_TABLE = "engine_setup_catalog_state"
STATE_ITEM_HANDSET_INSTALL = "handset_install"
MANAGED_ROLE_NAMES = BUILTIN_ROLE_NAMES | LEGACY_ROLE_MAPPING.keys()


class CatalogConflictError(RuntimeError):
    """Raised when applying the engine catalog would overwrite local changes."""


LEGACY_INVENTORY_TRIGGER_NAMES = (
    "inventory_insert_trigger",
    "inventory_update_trigger",
    "inventory_delete_trigger",
)

INVENTORY_AUDIT_SPECS = (
    {
        "trigger_name": "inventory_txlog_insert",
        "function_name": "inventory_insert_log",
        "event": "INSERT",
        "description": "Canonical inventory insert audit trigger",
        "parameters": "to_jsonb(NEW), txid_current(), session_user, current_setting('application_name', true)",
        "display_weight": "100",
    },
    {
        "trigger_name": "inventory_txlog_update",
        "function_name": "inventory_update_log",
        "event": "UPDATE",
        "description": "Canonical inventory update audit trigger",
        "parameters": "to_jsonb(OLD), to_jsonb(NEW), txid_current(), session_user, current_setting('application_name', true)",
        "display_weight": "101",
    },
    {
        "trigger_name": "inventory_txlog_delete",
        "function_name": "inventory_delete_log",
        "event": "DELETE",
        "description": "Canonical inventory delete audit trigger",
        "parameters": "to_jsonb(OLD), txid_current(), session_user, current_setting('application_name', true)",
        "display_weight": "102",
    },
)


@dataclass
class EngineSetupAction:
    action: str
    target: str
    detail: str = ""

    def to_dict(self) -> Dict[str, str]:
        payload = {"action": self.action, "target": self.target}
        if self.detail:
            payload["detail"] = self.detail
        return payload


@dataclass
class EngineSetupResult:
    apply: bool
    actions: List[EngineSetupAction] = field(default_factory=list)
    conflicts: List[Dict[str, str]] = field(default_factory=list)

    def add(self, action: str, target: str, detail: str = "") -> None:
        self.actions.append(EngineSetupAction(action, target, detail))

    def to_dict(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {}
        for action in self.actions:
            counts[action.action] = counts.get(action.action, 0) + 1
        return {
            "apply": self.apply,
            "counts": counts,
            "conflicts": self.conflicts,
            "actions": [action.to_dict() for action in self.actions],
        }


def _ensure_runtime_paths() -> None:
    for path in (str(WEB_ROOT), str(REPO_ROOT)):
        if path not in sys.path:
            sys.path.insert(0, path)


def _load_runtime() -> Dict[str, Any]:
    _ensure_runtime_paths()
    from app import app

    # Use the canonical package import used by the Flask application. Importing
    # ``database`` as a second top-level module creates another SQLAlchemy
    # instance that is not registered with ``app``.
    from Web.database import db

    return {"app": app, "db": db}


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_manifest(path: Path = MANIFEST_PATH) -> Dict[str, Any]:
    manifest = _read_json(path)
    if manifest.get("catalog_schema") != CATALOG_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported engine setup catalog schema {manifest.get('catalog_schema')!r}; "
            f"expected {CATALOG_SCHEMA_VERSION}"
        )
    return manifest


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _metadata_hash(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_stable_json(value).encode("utf-8")).hexdigest()


def _catalog_state_hash(db, item_type: str, item_key: str) -> Optional[str]:
    if not _table_exists(db, ENGINE_SCHEMA, STATE_TABLE):
        return None
    return db.session.execute(
        text(
            f"SELECT metadata_hash FROM {ENGINE_SCHEMA}.{STATE_TABLE} "
            "WHERE item_type = :item_type AND item_key = :item_key"
        ),
        {"item_type": item_type, "item_key": item_key},
    ).scalar()


def _upsert_catalog_state(db, item_type: str, item_key: str, catalog_version: str, metadata_hash: str) -> None:
    if not _table_exists(db, ENGINE_SCHEMA, STATE_TABLE):
        return
    db.session.execute(
        text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.{STATE_TABLE}
                (item_type, item_key, catalog_version, metadata_hash, applied_at)
            VALUES (:item_type, :item_key, :catalog_version, :metadata_hash, NOW())
            ON CONFLICT (item_type, item_key) DO UPDATE
            SET catalog_version = EXCLUDED.catalog_version,
                metadata_hash = EXCLUDED.metadata_hash,
                applied_at = NOW()
            """
        ),
        {
            "item_type": item_type,
            "item_key": item_key,
            "catalog_version": catalog_version,
            "metadata_hash": metadata_hash,
        },
    )


def _same_value(left: Any, right: Any) -> bool:
    if left in (None, "") and right in (None, ""):
        return True
    if isinstance(left, (dict, list)) or isinstance(right, (dict, list)):
        return _stable_json(left) == _stable_json(right)
    return left == right


def _table_exists(db, schema: str, table: str) -> bool:
    row = db.session.execute(
        text(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = :schema AND table_name = :table
            """
        ),
        {"schema": schema, "table": table},
    ).first()
    return row is not None


def _column_exists(db, schema: str, table: str, column: str) -> bool:
    row = db.session.execute(
        text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = :schema AND table_name = :table AND column_name = :column
            """
        ),
        {"schema": schema, "table": table, "column": column},
    ).first()
    return row is not None


def _insert_sql(table: str, columns: Sequence[str], *, json_columns: Iterable[str] = ()) -> str:
    json_names = set(json_columns)
    insert_columns = list(columns)
    if _has_timestamp_update_column(table):
        insert_columns = insert_columns + ["created_at", "updated_at"]
    values = [f"CAST(:{column} AS json)" if column in json_names else f":{column}" for column in insert_columns]
    for index, column in enumerate(insert_columns):
        if column in {"created_at", "updated_at"}:
            values[index] = "NOW()"
    quoted_columns = [_quote_ident(column) for column in insert_columns]
    return f"INSERT INTO {ENGINE_SCHEMA}.{table} ({', '.join(quoted_columns)}) VALUES ({', '.join(values)})"


def _update_sql(table: str, columns: Sequence[str], key_column: str, *, json_columns: Iterable[str] = ()) -> str:
    json_names = set(json_columns)
    assignments = [
        f"{_quote_ident(column)} = CAST(:{column} AS json)"
        if column in json_names
        else f"{_quote_ident(column)} = :{column}"
        for column in columns
        if column != key_column
    ]
    if _has_timestamp_update_column(table):
        assignments.append("updated_at = NOW()")
    return (
        f"UPDATE {ENGINE_SCHEMA}.{table} SET {', '.join(assignments)} WHERE {_quote_ident(key_column)} = :{key_column}"
    )


def _has_timestamp_update_column(table: str) -> bool:
    return table in {
        "lookup_sources",
        "sequence_registry",
        "global_settings",
        "directed_move_rules",
        "allocation_search_rules",
        "allocation_templates",
    }


def _quote_ident(value: str) -> str:
    return f'"{_safe_identifier(value)}"'


def _row_by_key(db, table: str, key_column: str, key_value: Any) -> Optional[Dict[str, Any]]:
    row = (
        db.session.execute(
            text(f"SELECT * FROM {ENGINE_SCHEMA}.{table} WHERE {_quote_ident(key_column)} = :key_value"),
            {"key_value": key_value},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def _sync_keyed_rows(
    db,
    result: EngineSetupResult,
    *,
    table: str,
    key_column: str,
    rows: List[Dict[str, Any]],
    columns: Sequence[str],
    apply: bool,
    update_existing: bool = True,
) -> None:
    if not _table_exists(db, ENGINE_SCHEMA, table):
        result.add("missing_table", f"{ENGINE_SCHEMA}.{table}")
        return

    for row in rows:
        key = row[key_column]
        desired = {column: row.get(column) for column in columns}
        existing = _row_by_key(db, table, key_column, key)
        if existing is None:
            result.add(f"create_{table}", str(key))
            if apply:
                db.session.execute(text(_insert_sql(table, columns)), desired)
            continue

        changes = [
            column
            for column in columns
            if column != key_column and not _same_value(existing.get(column), desired.get(column))
        ]
        if not changes:
            continue

        action = f"update_{table}" if update_existing else f"keep_existing_{table}"
        result.add(action, str(key), ",".join(changes))
        if apply and update_existing:
            db.session.execute(text(_update_sql(table, columns, key_column)), desired)


def _safe_identifier(value: str) -> str:
    text_value = str(value or "")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text_value):
        raise ValueError(f"Unsafe SQL identifier: {value!r}")
    return text_value


def _create_or_update_sequence(db, row: Dict[str, Any], result: EngineSetupResult, apply: bool) -> None:
    schema = _safe_identifier(row["db_schema"])
    sequence = _safe_identifier(row["db_sequence_name"])
    qualified = f"{schema}.{sequence}"

    exists = db.session.execute(
        text(
            """
            SELECT 1
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = :schema
              AND c.relname = :sequence
              AND c.relkind = 'S'
            """
        ),
        {"schema": schema, "sequence": sequence},
    ).first()

    start_value = int(row.get("start_value") or 1)
    increment_by = int(row.get("increment_by") or 1)
    min_clause = f"MINVALUE {int(row['min_value'])}" if row.get("min_value") is not None else "NO MINVALUE"
    max_clause = f"MAXVALUE {int(row['max_value'])}" if row.get("max_value") is not None else "NO MAXVALUE"
    cycle_clause = "CYCLE" if row.get("cycle") else "NO CYCLE"

    if not exists:
        result.add("create_db_sequence", qualified)
        if apply:
            db.session.execute(
                text(
                    f"CREATE SEQUENCE IF NOT EXISTS {qualified} "
                    f"START WITH {start_value} INCREMENT BY {increment_by} {min_clause} {max_clause} {cycle_clause}"
                )
            )

    if apply:
        db.session.execute(
            text(f"ALTER SEQUENCE {qualified} INCREMENT BY {increment_by} {min_clause} {max_clause} {cycle_clause}")
        )


def _sync_sequences(db, manifest: Dict[str, Any], result: EngineSetupResult, apply: bool) -> None:
    rows = list(manifest.get("sequence_registry") or [])
    for row in rows:
        _create_or_update_sequence(db, row, result, apply)

    _sync_keyed_rows(
        db,
        result,
        table="sequence_registry",
        key_column="code",
        rows=rows,
        columns=(
            "code",
            "db_schema",
            "db_sequence_name",
            "description",
            "is_active",
            "start_value",
            "increment_by",
            "min_value",
            "max_value",
            "cycle",
            "prefix",
            "suffix",
            "pad_width",
            "pad_char",
        ),
        apply=apply,
    )


def _sync_allocation_templates(db, manifest: Dict[str, Any], result: EngineSetupResult, apply: bool) -> None:
    if not _table_exists(db, ENGINE_SCHEMA, "allocation_templates"):
        result.add("missing_table", "engine.allocation_templates")
        return

    for template_row in manifest.get("allocation_templates") or []:
        code = template_row["code"]
        desired = {
            "code": code,
            "description": template_row.get("description"),
            "usage_type": template_row.get("usage_type") or "ANY",
            "is_active": bool(template_row.get("is_active", True)),
        }
        existing = _row_by_key(db, "allocation_templates", "code", code)
        if existing is None:
            result.add("create_allocation_template", code)
            if apply:
                db.session.execute(
                    text(
                        _insert_sql(
                            "allocation_templates",
                            ("code", "description", "usage_type", "is_active"),
                        )
                    ),
                    desired,
                )
        else:
            changes = [
                column
                for column in ("description", "usage_type", "is_active")
                if not _same_value(existing.get(column), desired.get(column))
            ]
            if changes:
                result.add("update_allocation_template", code, ",".join(changes))
                if apply:
                    db.session.execute(
                        text(
                            _update_sql(
                                "allocation_templates",
                                ("code", "description", "usage_type", "is_active"),
                                "code",
                            )
                        ),
                        desired,
                    )

        template_id = db.session.execute(
            text("SELECT id FROM engine.allocation_templates WHERE code = :code"),
            {"code": code},
        ).scalar()
        if template_id is None and not apply:
            continue

        desired_sequences = template_row.get("sequences") or []
        sequences_match = template_id is not None and _allocation_template_sequences_match(
            db, int(template_id), desired_sequences
        )
        if desired_sequences and not sequences_match:
            result.add("replace_allocation_template_sequences", code, str(len(desired_sequences)))
        if apply and template_id is not None:
            if not sequences_match:
                db.session.execute(
                    text(
                        "DELETE FROM engine.allocation_template_sequences WHERE allocation_template_id = :template_id"
                    ),
                    {"template_id": template_id},
                )
                for sequence in desired_sequences:
                    rule_code = sequence["allocation_search_rule_code"]
                    rule_id = db.session.execute(
                        text("SELECT id FROM engine.allocation_search_rules WHERE code = :code"),
                        {"code": rule_code},
                    ).scalar()
                    if rule_id is None:
                        raise ValueError(f"Allocation template {code!r} references missing search rule {rule_code!r}")
                    db.session.execute(
                        text(
                            """
                            INSERT INTO engine.allocation_template_sequences (
                                allocation_template_id,
                                sequence,
                                step_name,
                                allocation_search_rule_id,
                                progression_mode,
                                must_fully_allocate
                            )
                            VALUES (
                                :template_id,
                                :sequence,
                                :step_name,
                                :rule_id,
                                :progression_mode,
                                :must_fully_allocate
                            )
                            """
                        ),
                        {
                            "template_id": template_id,
                            "sequence": sequence["sequence"],
                            "step_name": sequence.get("step_name"),
                            "rule_id": rule_id,
                            "progression_mode": sequence.get("progression_mode") or "CONTINUE_IF_REMAINING",
                            "must_fully_allocate": bool(sequence.get("must_fully_allocate")),
                        },
                    )


def _allocation_template_sequences_match(db, template_id: int, desired_sequences: List[Dict[str, Any]]) -> bool:
    rows = (
        db.session.execute(
            text(
                """
            SELECT
                s.sequence,
                s.step_name,
                r.code AS allocation_search_rule_code,
                s.progression_mode,
                s.must_fully_allocate
            FROM engine.allocation_template_sequences s
            JOIN engine.allocation_search_rules r ON r.id = s.allocation_search_rule_id
            WHERE s.allocation_template_id = :template_id
            ORDER BY s.sequence
            """
            ),
            {"template_id": template_id},
        )
        .mappings()
        .all()
    )
    current = [
        {
            "sequence": row["sequence"],
            "step_name": row["step_name"],
            "allocation_search_rule_code": row["allocation_search_rule_code"],
            "progression_mode": row["progression_mode"],
            "must_fully_allocate": row["must_fully_allocate"],
        }
        for row in rows
    ]
    desired = [
        {
            "sequence": row["sequence"],
            "step_name": row.get("step_name"),
            "allocation_search_rule_code": row["allocation_search_rule_code"],
            "progression_mode": row.get("progression_mode") or "CONTINUE_IF_REMAINING",
            "must_fully_allocate": bool(row.get("must_fully_allocate")),
        }
        for row in desired_sequences
    ]
    return current == desired


def _sync_handset_categories(db, manifest: Dict[str, Any], result: EngineSetupResult, apply: bool) -> None:
    _sync_keyed_rows(
        db,
        result,
        table="handset_process_categories",
        key_column="name",
        rows=list(manifest.get("handset_process_categories") or []),
        columns=("name", "sort_order"),
        apply=apply,
    )


def _role_id(db, role_name: str, apply: bool) -> Optional[int]:
    role_id = db.session.execute(
        text('SELECT id FROM public.role WHERE name = :name'),
        {"name": role_name},
    ).scalar()
    if role_id is not None or not apply:
        return role_id
    db.session.execute(text('INSERT INTO public.role (name) VALUES (:name)'), {"name": role_name})
    return db.session.execute(text('SELECT id FROM public.role WHERE name = :name'), {"name": role_name}).scalar()


def _find_process_id(db, install_row: Dict[str, Any]) -> Optional[int]:
    script_location = install_row.get("script_location")
    process_key = install_row.get("process_key")
    menu_path = install_row.get("menu_path")

    if script_location and menu_path:
        found = db.session.execute(
            text(
                """
                SELECT p.id
                FROM engine.handset_processes p
                JOIN engine.handset_process_installs i ON i.process_id = p.id
                WHERE p.script_location = :script_location
                  AND i.menu_path = :menu_path
                ORDER BY i.active DESC, p.active DESC, p.id DESC
                LIMIT 1
                """
            ),
            {"script_location": script_location, "menu_path": menu_path},
        ).scalar()
        if found is not None:
            return found

    if process_key:
        found = db.session.execute(
            text(
                """
                SELECT id
                FROM engine.handset_processes
                WHERE process_key = :process_key
                ORDER BY active DESC, id DESC
                LIMIT 1
                """
            ),
            {"process_key": process_key},
        ).scalar()
        if found is not None:
            return found
    if script_location:
        return db.session.execute(
            text(
                """
                SELECT id
                FROM engine.handset_processes
                WHERE script_location = :script_location
                ORDER BY active DESC, id DESC
                LIMIT 1
                """
            ),
            {"script_location": script_location},
        ).scalar()
    return None


def _find_handset_install(db, process_id: int, install_row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    row = (
        db.session.execute(
            text(
                """
            SELECT *
            FROM engine.handset_process_installs
            WHERE process_id = :process_id
              AND menu_path = :menu_path
            ORDER BY id
            LIMIT 1
            """
            ),
            {"process_id": process_id, "menu_path": install_row["menu_path"]},
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def _merged_install_roles(existing: Iterable[str], desired: Iterable[str]) -> List[str]:
    """Replace shipped role grants while preserving unrelated local groups."""
    return sorted(set(desired) | (set(existing) - MANAGED_ROLE_NAMES), key=str.casefold)


def _sync_install_roles(db, install_id: int, roles: List[str], result: EngineSetupResult, apply: bool) -> None:
    existing = {
        str(row[0])
        for row in db.session.execute(
            text(
                """
                SELECT r.name
                FROM engine.roles_handset_process_installs rhpi
                JOIN public.role r ON r.id = rhpi.role_id
                WHERE rhpi.install_id = :install_id
                """
            ),
            {"install_id": install_id},
        ).fetchall()
    }
    desired = set(_merged_install_roles(existing, roles))
    if existing == desired:
        return

    result.add("update_handset_install_roles", str(install_id), ",".join(sorted(desired, key=str.casefold)))
    if not apply:
        return

    for role_name in sorted(existing - desired, key=str.casefold):
        db.session.execute(
            text("""
                DELETE FROM engine.roles_handset_process_installs
                WHERE install_id = :install_id
                  AND role_id = (SELECT id FROM public.role WHERE name = :role_name)
            """),
            {"install_id": install_id, "role_name": role_name},
        )
    for role_name in sorted(desired - existing, key=str.casefold):
        role_id = _role_id(db, role_name, apply=True)
        db.session.execute(
            text(
                """
                INSERT INTO engine.roles_handset_process_installs (install_id, role_id)
                VALUES (:install_id, :role_id)
                """
            ),
            {"install_id": install_id, "role_id": role_id},
        )


def _script_settings() -> Dict[str, Dict[str, Any]]:
    """Every setting declared by each supplied handset script."""
    from Handset_Server.process_catalog.core import discover_processes

    return {process.script_location: process.settings for process in discover_processes()}


def _complete_settings(settings: Dict[str, Any], supplied: Dict[str, Any], script: Dict[str, Any]) -> Dict[str, Any]:
    """Add the settings this catalog does not supply, so the install lists everything its script reads."""
    from Handset_Server.process_catalog.core import _merge_settings

    missing = {key: entry for key, entry in script.items() if key not in supplied or key not in settings}
    return _merge_settings(settings, missing)


def _live_settings_to_compare(
    live: Dict[str, Any], supplied: Dict[str, Any], script: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """The settings this catalog may have written, without those added from the script.

    An added setting is not a local change. Only a hash of the last supplied settings is kept, so
    allow for this release supplying a setting that was added before, or no longer supplying one.
    """
    added = {key for key, entry in live.items() if entry == script.get(key)}
    extra = set(live) - set(supplied)
    newly_supplied = {key for key in added - extra if live[key] != supplied[key]}
    return [
        {key: entry for key, entry in live.items() if key not in left_out}
        for left_out in (extra, set(), extra & added, extra & set(script), extra | newly_supplied)
    ]


def _add_install_settings(
    db, existing: Dict[str, Any], settings: Dict[str, Any], target: str, result: EngineSetupResult, apply: bool
) -> None:
    """An install that keeps its local changes still gets the settings it lacks."""
    if _stable_json(existing.get("settings") or {}) == _stable_json(settings):
        return
    result.add("add_handset_install_settings", target)
    if apply:
        db.session.execute(
            text("UPDATE engine.handset_process_installs SET settings = CAST(:settings AS json) WHERE id = :id"),
            {"settings": json.dumps(settings, sort_keys=True), "id": existing["id"]},
        )


def _sync_handset_installs(
    db,
    manifest: Dict[str, Any],
    result: EngineSetupResult,
    apply: bool,
    script_settings: Optional[Dict[str, Dict[str, Any]]] = None,
) -> None:
    if not _table_exists(db, ENGINE_SCHEMA, "handset_process_installs"):
        result.add("missing_table", "engine.handset_process_installs")
        return

    desired_install_ids: set[int] = set()
    managed_process_ids: set[int] = set()
    has_category = _column_exists(db, ENGINE_SCHEMA, "handset_process_installs", "category")
    json_columns = {"settings"}

    for install_row in manifest.get("handset_process_installs") or []:
        process_id = _find_process_id(db, install_row)
        target = f"{install_row.get('script_location')}:{install_row.get('menu_path')}"
        if process_id is None:
            result.add("missing_handset_process", target)
            continue
        managed_process_ids.add(int(process_id))

        desired = {
            "process_id": process_id,
            "menu_path": install_row["menu_path"],
            "display_name": install_row.get("display_name"),
            "sort_order": int(install_row.get("sort_order") or 0),
            "active": bool(install_row.get("active", True)),
        }
        columns: List[str] = ["process_id", "menu_path", "display_name", "sort_order", "active", "settings"]
        if has_category:
            desired["category"] = install_row.get("category")
            columns.append("category")

        existing = _find_handset_install(db, process_id, install_row)
        supplied = install_row.get("settings") or {}
        script = (script_settings or {}).get(str(install_row.get("script_location")), {})
        live_settings = (existing.get("settings") if existing is not None else None) or {}
        desired["settings"] = json.dumps(
            _complete_settings({**live_settings, **supplied}, supplied, script), sort_keys=True
        )
        item_key = f"{install_row.get('process_key') or install_row.get('script_location')}::{install_row['menu_path']}"
        desired_payload = {
            "menu_path": desired["menu_path"],
            "display_name": desired["display_name"],
            "sort_order": desired["sort_order"],
            "active": desired["active"],
            "settings": supplied,
            "roles": sorted((str(role) for role in install_row.get("roles") or []), key=str.casefold),
        }
        if has_category:
            desired_payload["category"] = desired.get("category")
        if existing is not None:
            existing_roles = sorted(
                (
                    str(row[0])
                    for row in db.session.execute(
                        text(
                            """
                            SELECT r.name
                            FROM engine.roles_handset_process_installs rhpi
                            JOIN public.role r ON r.id = rhpi.role_id
                            WHERE rhpi.install_id = :install_id
                            """
                        ),
                        {"install_id": existing["id"]},
                    ).fetchall()
                ),
                key=str.casefold,
            )
            desired_payload["roles"] = _merged_install_roles(existing_roles, desired_payload["roles"])
            desired_hash = _metadata_hash(desired_payload)
            live_payload = {
                "menu_path": existing.get("menu_path"),
                "display_name": existing.get("display_name"),
                "sort_order": existing.get("sort_order"),
                "active": existing.get("active"),
                "roles": existing_roles,
            }
            if has_category:
                live_payload["category"] = existing.get("category")
            live_hashes = [
                _metadata_hash({**live_payload, "settings": settings})
                for settings in _live_settings_to_compare(live_settings, supplied, script)
            ]
            live_hash = live_hashes[0]
            applied_hash = _catalog_state_hash(db, STATE_ITEM_HANDSET_INSTALL, item_key)
            if applied_hash in live_hashes:
                live_hash = applied_hash
                # Everything in the matching settings was supplied before. Drop what no longer is.
                supplied_before = _live_settings_to_compare(live_settings, supplied, script)[
                    live_hashes.index(applied_hash)
                ]
                still_read = {
                    key: entry
                    for key, entry in live_settings.items()
                    if key in supplied or key in script or key not in supplied_before
                }
                desired["settings"] = json.dumps(
                    _complete_settings({**still_read, **supplied}, supplied, script), sort_keys=True
                )
            unmanaged_conflict = (
                applied_hash is None and not os.getenv("WT_CATALOG_BOOTSTRAP") and live_hash != desired_hash
            )
            divergent_conflict = (
                applied_hash is not None
                and live_hash not in (applied_hash, desired_hash)
                and desired_hash != applied_hash
            )
            kept_settings = _complete_settings(live_settings, supplied, script)
            if (unmanaged_conflict or divergent_conflict) and os.getenv("WT_KEEP_LOCAL_CHANGES"):
                # The supplied version becomes the baseline, so only its next change needs a decision.
                result.add("keep_local_handset_install", target, "the supplied setup changed too")
                desired_install_ids.add(int(existing["id"]))
                _add_install_settings(db, existing, kept_settings, target, result, apply)
                if apply:
                    catalog_version = str(manifest.get("catalog_version") or "unknown")
                    _upsert_catalog_state(db, STATE_ITEM_HANDSET_INSTALL, item_key, catalog_version, desired_hash)
                continue
            if unmanaged_conflict or divergent_conflict:
                result.conflicts.append(
                    {
                        "item": item_key,
                        "applied_hash": applied_hash or "unmanaged",
                        "live_hash": live_hash,
                        "catalog_hash": desired_hash,
                    }
                )
                continue
            if applied_hash is not None and live_hash != applied_hash and desired_hash == applied_hash:
                result.add("preserve_local_handset_install", target, "catalog unchanged")
                _add_install_settings(db, existing, kept_settings, target, result, apply)
                if existing.get("id") is not None:
                    desired_install_ids.add(int(existing["id"]))
                continue
        else:
            desired_hash = _metadata_hash(desired_payload)

        if existing is None:
            result.add("create_handset_install", target)
            if apply:
                db.session.execute(
                    text(_insert_sql("handset_process_installs", columns, json_columns=json_columns)),
                    desired,
                )
                existing = _find_handset_install(db, process_id, install_row)
        else:
            changes = []
            for column in columns:
                if column == "settings":
                    existing_value = _stable_json(existing.get(column) or {})
                    desired_value = _stable_json(json.loads(desired[column]))
                else:
                    existing_value = existing.get(column)
                    desired_value = desired.get(column)
                if existing_value != desired_value:
                    changes.append(column)
            if changes:
                result.add("update_handset_install", target, ",".join(changes))
                if apply:
                    db.session.execute(
                        text(
                            _update_sql("handset_process_installs", columns, "menu_path", json_columns=json_columns)
                            + " AND process_id = :process_id"
                        ),
                        desired,
                    )

        if existing is not None and existing.get("id") is not None:
            install_id = int(existing["id"])
            desired_install_ids.add(install_id)
            _sync_install_roles(db, install_id, list(install_row.get("roles") or []), result, apply)
            if apply:
                _upsert_catalog_state(
                    db,
                    STATE_ITEM_HANDSET_INSTALL,
                    item_key,
                    str(manifest.get("catalog_version") or "unknown"),
                    desired_hash,
                )

    _deactivate_file_catalog_installs_not_in_manifest(db, desired_install_ids, managed_process_ids, result, apply)


def _sync_scheduled_jobs(db, manifest: Dict[str, Any], result: EngineSetupResult, apply: bool) -> None:
    if not _table_exists(db, "public", "scheduled_jobs"):
        result.add("missing_table", "public.scheduled_jobs")
        return

    for job in manifest.get("scheduled_jobs") or []:
        job_id = job["id"]
        desired = {
            "id": job_id,
            "func_ref": job["func_ref"],
            "trigger": job.get("trigger") or "interval",
            "seconds": int(job.get("seconds") or 60),
            "args_json": json.dumps(job.get("args") or [], sort_keys=True),
            "kwargs_json": json.dumps(job.get("kwargs") or {}, sort_keys=True),
            "paused": bool(job.get("paused", False)),
            "settings": json.dumps(job.get("settings") or {}, sort_keys=True),
        }
        existing = (
            db.session.execute(
                text("SELECT * FROM public.scheduled_jobs WHERE id = :id"),
                {"id": job_id},
            )
            .mappings()
            .first()
        )

        if existing is None:
            result.add("create_scheduled_job", job_id)
            if apply:
                db.session.execute(
                    text(
                        """
                        INSERT INTO public.scheduled_jobs (
                            id,
                            func_ref,
                            trigger,
                            seconds,
                            args_json,
                            kwargs_json,
                            paused,
                            settings
                        )
                        VALUES (
                            :id,
                            :func_ref,
                            :trigger,
                            :seconds,
                            CAST(:args_json AS json),
                            CAST(:kwargs_json AS json),
                            :paused,
                            CAST(:settings AS json)
                        )
                        """
                    ),
                    desired,
                )
            continue

        changes = []
        for column in ("func_ref", "trigger", "seconds", "paused"):
            if not _same_value(existing.get(column), desired[column]):
                changes.append(column)
        for column in ("args_json", "kwargs_json", "settings"):
            existing_json = _stable_json(existing.get(column) or ([] if column == "args_json" else {}))
            desired_json = _stable_json(json.loads(desired[column]))
            if existing_json != desired_json:
                changes.append(column)

        if changes:
            result.add("update_scheduled_job", job_id, ",".join(changes))
            if apply:
                db.session.execute(
                    text(
                        """
                        UPDATE public.scheduled_jobs
                        SET func_ref = :func_ref,
                            trigger = :trigger,
                            seconds = :seconds,
                            args_json = CAST(:args_json AS json),
                            kwargs_json = CAST(:kwargs_json AS json),
                            paused = :paused,
                            settings = CAST(:settings AS json)
                        WHERE id = :id
                        """
                    ),
                    desired,
                )


def _deactivate_file_catalog_installs_not_in_manifest(
    db,
    desired_install_ids: set[int],
    managed_process_ids: set[int],
    result: EngineSetupResult,
    apply: bool,
) -> None:
    if not managed_process_ids or not _table_exists(db, ENGINE_SCHEMA, "handset_process_catalog_state"):
        return

    rows = db.session.execute(
        text(
            """
            SELECT DISTINCT s.install_id, i.process_id
            FROM engine.handset_process_catalog_state s
            JOIN engine.handset_process_installs i ON i.id = s.install_id
            WHERE s.source = 'handset_process_files'
            """
        )
    ).fetchall()

    for row in rows:
        install_id = int(row[0])
        # Engine installs replace defaults only for processes this manifest
        # manages. File-only workflows still rely on their generated install.
        if int(row[1]) not in managed_process_ids or install_id in desired_install_ids:
            continue
        active = db.session.execute(
            text("SELECT active FROM engine.handset_process_installs WHERE id = :install_id"),
            {"install_id": install_id},
        ).scalar()
        if active is not True:
            continue
        result.add("deactivate_handset_file_catalog_install", str(install_id))
        if apply:
            db.session.execute(
                text("UPDATE engine.handset_process_installs SET active = FALSE WHERE id = :install_id"),
                {"install_id": install_id},
            )


def _load_inventory_audit_sql() -> tuple[Dict[str, str], Dict[str, str]]:
    # Apply function revisions in order for both fresh installs and later syncs.
    # Released migrations remain immutable; follow-on revisions replace only
    # the functions they change, keeping the existing trigger wiring.
    functions, wrappers = {}, {}
    for name in (
        "20260405_150001_fix_inventory_audit_function_resolution.py",
        "20260926_120001_classify_condition_changes_in_inventory_audit.py",
        "20260928_120001_add_kitting.py",
        "20261108_120001_add_serial_tracking.py",
    ):
        migration = WEB_ROOT / "alembic" / "versions" / name
        spec = importlib.util.spec_from_file_location("_wt_inventory_audit_sql", migration)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Unable to load inventory audit SQL from {migration}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        functions.update(module.CANONICAL_FUNCTION_SQL)
        wrappers.update(getattr(module, "WRAPPER_SQL", {}))
    return functions, wrappers


def _ensure_audit_context_function(db, result: EngineSetupResult, apply: bool) -> None:
    exists = db.session.execute(
        text(
            """
            SELECT 1
            FROM pg_proc p
            JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = 'wms'
              AND p.proname = 'get_audit_context'
            """
        )
    ).first()
    if not exists:
        result.add("ensure_function", "wms.get_audit_context")
    if apply:
        db.session.execute(
            text(
                """
                CREATE OR REPLACE FUNCTION wms.get_audit_context(setting_name text)
                RETURNS jsonb
                LANGUAGE plpgsql
                STABLE
                AS $$
                DECLARE
                  raw text;
                BEGIN
                  raw := current_setting(setting_name, true);
                  IF raw IS NULL OR btrim(raw) = '' THEN
                    RETURN '{}'::jsonb;
                  END IF;
                  RETURN raw::jsonb;
                EXCEPTION
                  WHEN others THEN
                    RETURN '{}'::jsonb;
                END;
                $$;
                """
            )
        )


def _sync_inventory_audit_automation(db, result: EngineSetupResult, apply: bool) -> None:
    if not _table_exists(db, "wms", "inventory"):
        result.add("missing_table", "wms.inventory")
        return
    if not _table_exists(db, ENGINE_SCHEMA, "automation_triggers"):
        result.add("missing_table", "engine.automation_triggers")
        return
    if not _table_exists(db, ENGINE_SCHEMA, "automation_functions"):
        result.add("missing_table", "engine.automation_functions")
        return

    function_sql, wrapper_sql = _load_inventory_audit_sql()
    _ensure_audit_context_function(db, result, apply)

    for spec in INVENTORY_AUDIT_SPECS:
        trigger_name = spec["trigger_name"]
        desired_trigger = {
            "table": "wms.inventory",
            "trigger_function_start": "",
            "trigger_function_end": "",
            "trigger_function_parameters": spec["parameters"],
            "name": trigger_name,
            "description": spec["description"],
            "display_weight": spec["display_weight"],
            "trigger_name": trigger_name,
            "table_name": "wms.inventory",
            "timing": "AFTER",
            "events": spec["event"],
            "enabled": True,
        }
        _sync_keyed_rows(
            db,
            result,
            table="automation_triggers",
            key_column="trigger_name",
            rows=[desired_trigger],
            columns=tuple(desired_trigger.keys()),
            apply=apply,
        )
        trigger_id = db.session.execute(
            text("SELECT id FROM engine.automation_triggers WHERE trigger_name = :trigger_name"),
            {"trigger_name": trigger_name},
        ).scalar()
        desired_function = {
            "name": spec["function_name"],
            "function_name": spec["function_name"],
            "description": spec["description"],
            "trigger_id": trigger_id,
            "gpt_prompt": "",
            "gpt_response_description": "",
            "gpt_status": "",
            "sql": function_sql[spec["function_name"]],
            "status": "",
            "active": True,
            "library": False,
            "display_sequence": 0,
        }
        if trigger_id is not None:
            _sync_keyed_rows(
                db,
                result,
                table="automation_functions",
                key_column="function_name",
                rows=[desired_function],
                columns=tuple(desired_function.keys()),
                apply=apply,
            )

    for legacy_trigger_name in LEGACY_INVENTORY_TRIGGER_NAMES:
        needs_disable = db.session.execute(
            text(
                """
                SELECT 1
                FROM pg_trigger
                WHERE tgname = :trigger_name
                  AND NOT tgisinternal
                UNION ALL
                SELECT 1
                FROM engine.automation_triggers
                WHERE trigger_name = :trigger_name
                  AND enabled IS TRUE
                LIMIT 1
                """
            ),
            {"trigger_name": legacy_trigger_name},
        ).first()
        if needs_disable:
            result.add("disable_legacy_inventory_trigger", legacy_trigger_name)
        if apply:
            db.session.execute(text(f"DROP TRIGGER IF EXISTS {legacy_trigger_name} ON wms.inventory"))
            db.session.execute(text(f"DROP FUNCTION IF EXISTS wms.{legacy_trigger_name}_fn()"))
            db.session.execute(
                text(
                    """
                    UPDATE engine.automation_triggers
                    SET enabled = FALSE, updated_at = NOW()
                    WHERE trigger_name = :trigger_name
                    """
                ),
                {"trigger_name": legacy_trigger_name},
            )

    if apply:
        for sql in function_sql.values():
            db.session.execute(text(sql))
        for sql in wrapper_sql.values():
            db.session.execute(text(sql))
        for spec in INVENTORY_AUDIT_SPECS:
            trigger_name = spec["trigger_name"]
            db.session.execute(text(f"DROP TRIGGER IF EXISTS {trigger_name} ON wms.inventory"))
            db.session.execute(
                text(
                    f"""
                    CREATE TRIGGER {trigger_name}
                    AFTER {spec["event"]} ON wms.inventory
                    FOR EACH ROW EXECUTE FUNCTION public.{trigger_name}_fn()
                    """
                )
            )


def sync_engine_setup(
    manifest_path: Path = MANIFEST_PATH,
    *,
    apply: bool = False,
) -> EngineSetupResult:
    manifest = _load_manifest(Path(manifest_path))
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    result = EngineSetupResult(apply=apply)

    with app.app_context():
        _sync_keyed_rows(
            db,
            result,
            table="lookup_sources",
            key_column="code",
            rows=list(manifest.get("lookup_sources") or []),
            columns=(
                "code",
                "description",
                "sql_query",
                "is_active",
                "min_term_length",
                "default_limit",
                "max_limit",
                "timeout_ms",
            ),
            apply=apply,
        )
        _sync_sequences(db, manifest, result, apply)
        _sync_keyed_rows(
            db,
            result,
            table="global_settings",
            key_column="key",
            rows=list(manifest.get("global_settings") or []),
            columns=("key", "value", "description"),
            apply=apply,
            update_existing=False,
        )
        _sync_keyed_rows(
            db,
            result,
            table="directed_move_rules",
            key_column="code",
            rows=list(manifest.get("directed_move_rules") or []),
            columns=("code", "description", "subject_type", "sql_query", "is_active", "timeout_ms"),
            apply=apply,
        )
        _sync_keyed_rows(
            db,
            result,
            table="allocation_search_rules",
            key_column="code",
            rows=list(manifest.get("allocation_search_rules") or []),
            columns=("code", "description", "usage_type", "sql_query", "is_active", "timeout_ms"),
            apply=apply,
        )
        _sync_allocation_templates(db, manifest, result, apply)
        _sync_inventory_audit_automation(db, result, apply)
        _sync_handset_categories(db, manifest, result, apply)
        _sync_handset_installs(db, manifest, result, apply, _script_settings())
        _sync_scheduled_jobs(db, manifest, result, apply)

        if result.conflicts:
            db.session.rollback()
            raise CatalogConflictError(json.dumps({"conflicts": result.conflicts}, indent=2, sort_keys=True))
        if apply:
            db.session.commit()
        else:
            db.session.rollback()

    return result
