from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import text


CATALOG_DIR = Path(__file__).resolve().parent
HANDSET_ROOT = CATALOG_DIR.parent
REPO_ROOT = HANDSET_ROOT.parent
WEB_ROOT = REPO_ROOT / "Web"
PROCESSES_DIR = HANDSET_ROOT / "Handset" / "Processes"
MANIFEST_PATH = CATALOG_DIR / "manifest.json"
ENGINE_SCHEMA = "engine"
STATE_TABLE = "handset_process_catalog_state"
CATALOG_SOURCE = "handset_process_files"
CATALOG_SCHEMA_VERSION = 1


class CatalogConflictError(RuntimeError):
    """Raised when both a managed process and its source catalog changed."""


@dataclass
class CatalogAction:
    action: str
    target: str
    detail: str = ""

    def to_dict(self) -> Dict[str, str]:
        payload = {"action": self.action, "target": self.target}
        if self.detail:
            payload["detail"] = self.detail
        return payload


@dataclass
class CatalogSyncResult:
    apply: bool
    actions: List[CatalogAction] = field(default_factory=list)
    conflicts: List[Dict[str, str]] = field(default_factory=list)

    def add(self, action: str, target: str, detail: str = "") -> None:
        self.actions.append(CatalogAction(action, target, detail))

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


@dataclass
class DiscoveredProcess:
    name: str
    description: str
    category: str
    default_menu_path: str
    script_location: str
    process_key: str
    settings: Dict[str, Any]
    active: bool = True
    is_template: bool = False
    is_library: bool = False
    sort_order: int = 0
    roles: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "default_menu_path": self.default_menu_path,
            "script_location": self.script_location,
            "process_key": self.process_key,
            "settings": self.settings,
            "active": self.active,
            "is_template": self.is_template,
            "is_library": self.is_library,
            "sort_order": self.sort_order,
            "roles": self.roles,
        }


class SettingsVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.settings: Dict[str, Dict[str, Any]] = {}

    def _literal(self, node: ast.AST) -> Any:
        try:
            return ast.literal_eval(node)
        except Exception:
            if isinstance(node, ast.Constant):
                return node.value
            return None

    def visit_Await(self, node: ast.Await) -> None:
        self.visit(node.value)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Attribute) and node.func.attr == "get":
            if isinstance(node.func.value, ast.Name) and node.func.value.id == "config":
                self._extract_config_get(node)
        elif isinstance(node.func, ast.Name) and node.func.id == "_config_get":
            self._extract_wrapper_get(node)
        self.generic_visit(node)

    def _extract_config_get(self, node: ast.Call) -> None:
        if len(node.args) < 4:
            return
        key = self._literal(node.args[0])
        default = self._literal(node.args[1])
        setting_type = self._literal(node.args[2])
        description = self._literal(node.args[3])
        self._add_setting(node, key, default, setting_type, description)

    def _extract_wrapper_get(self, node: ast.Call) -> None:
        if len(node.args) < 5:
            return
        key = self._literal(node.args[1])
        default = self._literal(node.args[2])
        setting_type = self._literal(node.args[3])
        description = self._literal(node.args[4])
        self._add_setting(node, key, default, setting_type, description)

    def _add_setting(self, node: ast.Call, key: Any, default: Any, setting_type: Any, description: Any) -> None:
        if not key or setting_type is None or description is None:
            return

        entry: Dict[str, Any] = {
            "type": setting_type,
            "default": default,
            "value": default,
            "description": description,
        }

        for keyword in node.keywords:
            if keyword.arg is None:
                continue
            name = "sort_order" if keyword.arg == "order" else keyword.arg
            value = self._literal(keyword.value)
            if name == "options" and isinstance(value, (list, tuple)):
                entry["options"] = [str(item) for item in value]
            elif name in {"category", "sort_order"} and value is not None:
                entry[name] = value

        self.settings[str(key)] = entry


def _ensure_runtime_paths() -> None:
    for path in (str(WEB_ROOT), str(REPO_ROOT), str(HANDSET_ROOT)):
        if path not in sys.path:
            sys.path.insert(0, path)


def _load_runtime() -> Dict[str, Any]:
    _ensure_runtime_paths()
    from app import app
    from Web.database import db
    from Web.models import (
        HandsetProcessInstallRoles,
        HandsetProcessInstalls,
        HandsetProcesses,
        Role,
    )

    return {
        "app": app,
        "db": db,
        "HandsetProcessInstallRoles": HandsetProcessInstallRoles,
        "HandsetProcessInstalls": HandsetProcessInstalls,
        "HandsetProcesses": HandsetProcesses,
        "Role": Role,
    }


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _load_manifest(path: Path = MANIFEST_PATH) -> Dict[str, Any]:
    manifest = _read_json(path)
    if manifest.get("catalog_schema") != CATALOG_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported handset catalog schema {manifest.get('catalog_schema')!r}; expected {CATALOG_SCHEMA_VERSION}"
        )
    return manifest


def _stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _metadata_hash(process: DiscoveredProcess) -> str:
    payload = process.to_dict().copy()
    return "sha256:" + hashlib.sha256(_stable_json(payload).encode("utf-8")).hexdigest()


def _literal_assignment(tree: ast.AST, name: str) -> Optional[Any]:
    for node in getattr(tree, "body", []):
        if not isinstance(node, ast.Assign):
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
            try:
                return ast.literal_eval(node.value)
            except Exception:
                return None
    return None


def _has_start_function(tree: ast.AST) -> bool:
    return any(
        isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name == "start"
        for node in getattr(tree, "body", [])
    )


def _slug_part(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()
    return slug or "process"


def _process_key(script_location: str, explicit: Optional[str]) -> str:
    if explicit:
        return str(explicit)
    parts = Path(script_location).with_suffix("").parts
    return ".".join(_slug_part(part) for part in parts)


def _category_for(script_location: str, explicit: Optional[str]) -> str:
    if explicit:
        return str(explicit)
    parts = Path(script_location).parts
    return parts[0] if len(parts) > 1 else ""


def _sort_order(default_menu_path: str) -> int:
    leaf = [part for part in default_menu_path.split("/") if part][-1] if default_menu_path else ""
    match = re.match(r"^(\d+)\.", leaf.strip())
    return int(match.group(1)) if match else 0


def _matches_exclude(script_location: str, patterns: Iterable[str]) -> bool:
    if Path(script_location).name.startswith("test_"):
        return True
    return any(fnmatch.fnmatchcase(script_location, pattern) for pattern in patterns)


def _discover_settings(tree: ast.AST) -> Dict[str, Any]:
    visitor = SettingsVisitor()
    visitor.visit(tree)
    return visitor.settings


def discover_processes(
    processes_dir: Path = PROCESSES_DIR,
    manifest_path: Path = MANIFEST_PATH,
) -> List[DiscoveredProcess]:
    manifest = _load_manifest(manifest_path)
    default_roles = [str(role) for role in manifest.get("default_roles", [])]
    excludes = [str(pattern) for pattern in manifest.get("exclude", [])]
    processes: List[DiscoveredProcess] = []

    for script_path in sorted(Path(processes_dir).rglob("*.py")):
        script_location = script_path.relative_to(processes_dir).as_posix()
        if _matches_exclude(script_location, excludes):
            continue

        content = script_path.read_text(encoding="utf-8")
        tree = ast.parse(content, filename=str(script_path))
        if not _has_start_function(tree):
            continue

        raw_name = _literal_assignment(tree, "__name__")
        default_name = script_path.stem.replace("_", " ").title()
        name = str(raw_name or default_name)
        description = str(_literal_assignment(tree, "__description__") or "")
        explicit_category = _literal_assignment(tree, "__category__")
        default_menu_path = str(_literal_assignment(tree, "__default_handset_path__") or name)
        explicit_key = _literal_assignment(tree, "__process_key__")
        is_library = bool(_literal_assignment(tree, "__is_library__") or False)
        active = bool(
            _literal_assignment(tree, "__active__") if _literal_assignment(tree, "__active__") is not None else True
        )
        roles = _literal_assignment(tree, "__default_roles__")
        role_names = [str(role) for role in roles] if isinstance(roles, (list, tuple)) else list(default_roles)

        processes.append(
            DiscoveredProcess(
                name=name,
                description=description,
                category=_category_for(script_location, explicit_category),
                default_menu_path=default_menu_path,
                script_location=script_location,
                process_key=_process_key(script_location, explicit_key),
                settings=_discover_settings(tree),
                active=active,
                is_library=is_library,
                sort_order=_sort_order(default_menu_path),
                roles=sorted(role_names, key=str.casefold),
            )
        )

    return processes


def _ensure_state_table(db) -> None:
    db.session.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {ENGINE_SCHEMA}.{STATE_TABLE} (
                script_location TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT :source,
                catalog_version TEXT NOT NULL,
                metadata_hash TEXT NOT NULL,
                process_id BIGINT NULL REFERENCES {ENGINE_SCHEMA}.handset_processes(id) ON DELETE SET NULL,
                install_id BIGINT NULL REFERENCES {ENGINE_SCHEMA}.handset_process_installs(id) ON DELETE SET NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        ),
        {"source": CATALOG_SOURCE},
    )


def _state_table_exists(db) -> bool:
    row = db.session.execute(
        text(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = :schema AND table_name = :table
            """
        ),
        {"schema": ENGINE_SCHEMA, "table": STATE_TABLE},
    ).first()
    return row is not None


def _load_state(db) -> Dict[str, Dict[str, Any]]:
    rows = db.session.execute(
        text(
            f"""
            SELECT script_location, source, catalog_version, metadata_hash, process_id, install_id
            FROM {ENGINE_SCHEMA}.{STATE_TABLE}
            WHERE source = :source
            """
        ),
        {"source": CATALOG_SOURCE},
    ).mappings()
    return {str(row["script_location"]): dict(row) for row in rows}


def _upsert_state(
    db, process: DiscoveredProcess, catalog_version: str, metadata_hash: str, process_id: int, install_id: Optional[int]
) -> None:
    db.session.execute(
        text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.{STATE_TABLE}
                (script_location, source, catalog_version, metadata_hash, process_id, install_id, applied_at)
            VALUES
                (:script_location, :source, :catalog_version, :metadata_hash, :process_id, :install_id, NOW())
            ON CONFLICT (script_location) DO UPDATE
            SET source = EXCLUDED.source,
                catalog_version = EXCLUDED.catalog_version,
                metadata_hash = EXCLUDED.metadata_hash,
                process_id = EXCLUDED.process_id,
                install_id = EXCLUDED.install_id,
                applied_at = NOW()
            """
        ),
        {
            "script_location": process.script_location,
            "source": CATALOG_SOURCE,
            "catalog_version": catalog_version,
            "metadata_hash": metadata_hash,
            "process_id": process_id,
            "install_id": install_id,
        },
    )


def _merge_settings(existing: Any, desired: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(existing, dict):
        existing = {}

    merged: Dict[str, Any] = dict(existing)
    for key, desired_entry in desired.items():
        if isinstance(desired_entry, dict):
            existing_entry = existing.get(key)
            next_entry = dict(desired_entry)
            if isinstance(existing_entry, dict) and "value" in existing_entry:
                next_entry["value"] = existing_entry["value"]
            merged[key] = next_entry
        else:
            merged[key] = desired_entry
    return merged


def _find_install(
    db, HandsetProcessInstalls, process_id: int, process: DiscoveredProcess, state_row: Optional[Dict[str, Any]]
):
    if state_row and state_row.get("install_id"):
        install = db.session.query(HandsetProcessInstalls).filter_by(id=state_row["install_id"]).first()
        if install is not None:
            return install

    installs = db.session.query(HandsetProcessInstalls).filter_by(process_id=process_id).all()
    if len(installs) == 1:
        return installs[0]

    return (
        db.session.query(HandsetProcessInstalls)
        .filter_by(process_id=process_id, display_name=process.name, menu_path=process.default_menu_path)
        .first()
    )


def _role_names_for_install(db, install_id: int) -> List[str]:
    rows = db.session.execute(
        text(
            """
            SELECT r.name
            FROM engine.roles_handset_process_installs rhpi
            JOIN role r ON r.id = rhpi.role_id
            WHERE rhpi.install_id = :install_id
            ORDER BY r.name
            """
        ),
        {"install_id": install_id},
    ).fetchall()
    return sorted((str(row[0]) for row in rows), key=str.casefold)


def _ensure_install_roles(
    db, Role, HandsetProcessInstallRoles, install_id: int, role_names: List[str], result: CatalogSyncResult, apply: bool
) -> None:
    existing = set(_role_names_for_install(db, install_id))
    for role_name in role_names:
        if role_name in existing:
            continue
        result.add("add_install_role", str(install_id), role_name)
        if apply:
            role = db.session.query(Role).filter_by(name=role_name).first()
            if role is None:
                role = Role(name=role_name)
                db.session.add(role)
                db.session.flush()
            db.session.add(HandsetProcessInstallRoles(install_id=install_id, role_id=role.id))


def _live_process(db, db_process, install, process: DiscoveredProcess, supplied_by_setup: bool) -> DiscoveredProcess:
    """Read back what this catalog owns.

    It owns the process row, and the install it created. Where the engine setup supplies
    the installs, that setup owns them and this catalog owns only the process row.
    """
    live = DiscoveredProcess(
        name=str(db_process.name or ""),
        description=str(db_process.description or ""),
        category=str(db_process.category or ""),
        default_menu_path=process.default_menu_path,
        script_location=str(db_process.script_location or ""),
        process_key=str(db_process.process_key or ""),
        settings=dict(db_process.settings or {}),
        active=bool(db_process.active),
        is_template=bool(db_process.is_template),
        is_library=bool(db_process.is_library),
        sort_order=process.sort_order,
    )
    if supplied_by_setup:
        live.default_menu_path = str(db_process.default_menu_path or "")
        live.sort_order = _sort_order(live.default_menu_path)
        live.roles = process.roles
    elif install is not None:
        live.name = str(install.display_name or "")
        live.default_menu_path = str(install.menu_path)
        live.settings = dict(install.settings)
        live.active = bool(install.active)
        live.sort_order = int(install.sort_order)
        live.roles = _role_names_for_install(db, int(install.id))
    return live


def _matches_apart_from_roles(live: DiscoveredProcess, applied_hash: str, builtin_roles: Iterable[str]) -> bool:
    """Compare a process row with its recorded hash, which also covers roles.

    The row does not store roles, and the engine setup replaced those on the install. The
    recorded ones were some of the built-in groups, with or without the site's own groups.
    """
    builtin = sorted(builtin_roles)
    custom = [name for name in live.roles if name not in builtin]
    return any(
        _metadata_hash(replace(live, roles=sorted([*granted, *extra], key=str.casefold))) == applied_hash
        for size in range(len(builtin) + 1)
        for granted in combinations(builtin, size)
        for extra in ([], custom)
    )


def sync_catalog(
    manifest_path: Path = MANIFEST_PATH,
    *,
    apply: bool = False,
) -> CatalogSyncResult:
    manifest = _load_manifest(manifest_path)
    catalog_version = str(manifest.get("catalog_version") or "unknown")
    processes = discover_processes(manifest_path=manifest_path)
    runtime = _load_runtime()
    from deployment.engine_setup.core import load_supplied_install_hashes, supplied_installs_edited
    from Web.permissions import BUILTIN_ROLE_NAMES, LEGACY_ROLE_MAPPING

    managed_role_names = BUILTIN_ROLE_NAMES | LEGACY_ROLE_MAPPING.keys()
    app = runtime["app"]
    db = runtime["db"]
    HandsetProcessInstallRoles = runtime["HandsetProcessInstallRoles"]
    HandsetProcessInstalls = runtime["HandsetProcessInstalls"]
    HandsetProcesses = runtime["HandsetProcesses"]
    Role = runtime["Role"]
    result = CatalogSyncResult(apply=apply)
    keep_local = bool(os.getenv("WT_KEEP_LOCAL_CHANGES"))

    def keep_process(process, metadata_hash, db_process, install):
        # The supplied version becomes the baseline, so only its next change needs a decision.
        result.add("keep_local_process", process.script_location, "the supplied process changed too")
        if apply:
            install_id = int(install.id) if install is not None else None
            _upsert_state(db, process, catalog_version, metadata_hash, int(db_process.id), install_id)

    with app.app_context():
        if apply:
            _ensure_state_table(db)
        state = _load_state(db) if _state_table_exists(db) else {}
        supplied_hashes = load_supplied_install_hashes(db)

        for process in processes:
            state_row = state.get(process.script_location)
            db_process = db.session.query(HandsetProcesses).filter_by(process_key=process.process_key).first()
            if db_process is None:
                db_process = (
                    db.session.query(HandsetProcesses).filter_by(script_location=process.script_location).first()
                )

            existing_install = None
            if db_process is not None:
                existing_install = _find_install(
                    db,
                    HandsetProcessInstalls,
                    int(db_process.id),
                    process,
                    state_row,
                )

            if existing_install is not None:
                custom_roles = set(_role_names_for_install(db, int(existing_install.id))) - managed_role_names
                process.roles = sorted(set(process.roles) | custom_roles, key=str.casefold)
            metadata_hash = _metadata_hash(process)
            installs_edited = (
                supplied_installs_edited(db, int(db_process.id), supplied_hashes) if db_process is not None else None
            )
            supplied_by_setup = installs_edited is not None

            if db_process is not None and state_row is not None:
                live_process = _live_process(db, db_process, existing_install, process, supplied_by_setup)
                applied_hash = str(state_row.get("metadata_hash") or "")
                live_hash = _metadata_hash(live_process)
                if supplied_by_setup:
                    unchanged = not installs_edited and _matches_apart_from_roles(
                        live_process, applied_hash, BUILTIN_ROLE_NAMES
                    )
                else:
                    unchanged = live_hash == applied_hash
                # A separately published process may already match this catalog.
                if not unchanged and live_hash != metadata_hash:
                    if metadata_hash != applied_hash and keep_local:
                        keep_process(process, metadata_hash, db_process, existing_install)
                    elif metadata_hash != applied_hash:
                        result.conflicts.append(
                            {
                                "script_location": process.script_location,
                                "applied_hash": applied_hash,
                                "live_hash": live_hash,
                                "catalog_hash": metadata_hash,
                            }
                        )
                    else:
                        result.add("preserve_local_process", process.script_location, "catalog unchanged")
                    continue

            if db_process is not None and state_row is None and not os.getenv("WT_CATALOG_BOOTSTRAP"):
                live_process = _live_process(db, db_process, existing_install, process, supplied_by_setup)
                live_hash = _metadata_hash(live_process)
                if live_hash != metadata_hash:
                    if keep_local:
                        keep_process(process, metadata_hash, db_process, existing_install)
                        continue
                    result.conflicts.append(
                        {
                            "script_location": process.script_location,
                            "applied_hash": "unmanaged",
                            "live_hash": live_hash,
                            "catalog_hash": metadata_hash,
                        }
                    )
                    continue

            process_fields = {
                "name": process.name,
                "description": process.description,
                "default_menu_path": process.default_menu_path,
                "script_location": process.script_location,
                "active": process.active,
                "settings": process.settings,
                "is_template": process.is_template,
                "category": process.category,
                "process_key": process.process_key,
                "is_library": process.is_library,
            }

            if db_process is None:
                result.add("create_process", process.script_location, process.process_key)
                if apply:
                    db_process = HandsetProcesses(**process_fields)
                    db.session.add(db_process)
                    db.session.flush()
            else:
                changes = []
                for field_name, desired_value in process_fields.items():
                    # The site's own values are on the installs when the engine setup supplies them.
                    if field_name == "settings" and not supplied_by_setup:
                        desired_value = _merge_settings(getattr(db_process, field_name), desired_value)
                    if getattr(db_process, field_name) != desired_value:
                        changes.append(field_name)
                        if apply:
                            setattr(db_process, field_name, desired_value)
                if changes:
                    result.add("update_process", process.script_location, ",".join(changes))

            install = existing_install
            if not process.is_library and not supplied_by_setup:
                if install is None:
                    result.add("create_install", process.script_location, process.default_menu_path)
                    if apply:
                        install = HandsetProcessInstalls(
                            process_id=db_process.id,
                            menu_path=process.default_menu_path,
                            display_name=process.name,
                            sort_order=process.sort_order,
                            active=process.active,
                            settings=process.settings,
                        )
                        db.session.add(install)
                        db.session.flush()
                else:
                    install_fields = {
                        "menu_path": process.default_menu_path,
                        "display_name": process.name,
                        "sort_order": process.sort_order,
                        "active": process.active,
                        "settings": _merge_settings(install.settings, process.settings),
                    }
                    install_changes = []
                    for field_name, desired_value in install_fields.items():
                        if getattr(install, field_name) != desired_value:
                            install_changes.append(field_name)
                            if apply:
                                setattr(install, field_name, desired_value)
                    if install_changes:
                        result.add("update_install", process.script_location, ",".join(install_changes))

                if install is not None:
                    _ensure_install_roles(
                        db,
                        Role,
                        HandsetProcessInstallRoles,
                        int(install.id),
                        process.roles,
                        result,
                        apply,
                    )

            if apply and db_process is not None:
                _upsert_state(
                    db,
                    process,
                    catalog_version,
                    metadata_hash,
                    int(db_process.id),
                    int(install.id) if install is not None else None,
                )

        if result.conflicts:
            db.session.rollback()
            raise CatalogConflictError(json.dumps({"conflicts": result.conflicts}, indent=2, sort_keys=True))
        if apply:
            db.session.commit()
        else:
            db.session.rollback()

    return result
