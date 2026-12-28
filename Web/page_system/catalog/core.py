from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import bindparam, text

from Web.permissions import BUILTIN_ROLE_NAMES, LEGACY_ROLE_MAPPING


CATALOG_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = CATALOG_DIR / "manifest.json"
PAGES_DIR = CATALOG_DIR / "pages"
STATE_TABLE = "page_catalog_state"
ENGINE_SCHEMA = "engine"
CATALOG_SOURCE = "core"
CATALOG_SCHEMA_VERSION = 1
SUPPORTED_CATALOG_PAGE_TYPES = {
    "agent",
    "builtin",
    "inspection",
    "form",
    "inbound_schedule",
    "label",
    "newform",
    "packing_bench",
    "process_flow",
    "widget",
    "dashboard",
    "report",
    "table",
    "timeline",
    "matrix",
    "record",
    "wave_order_selection",
    "workbench",
    "warehouse_3d",
}
CATALOG_PAGE_ROLES = BUILTIN_ROLE_NAMES
MANAGED_ROLE_NAMES = BUILTIN_ROLE_NAMES | LEGACY_ROLE_MAPPING.keys()
TEST_NAME_PATTERN = re.compile(r"(^|[^a-z0-9])test([^a-z0-9]|$)", re.IGNORECASE)
CONFIG_HASH_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")
PERSONA_ROLE_PATTERN = re.compile(r"[a-z][a-z0-9_]*")
PAGE_REFERENCE_PATTERN = re.compile(r"[A-Za-z0-9_.-]+")


class CatalogConflictError(RuntimeError):
    """Raised when local page edits conflict with catalog changes."""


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


def _ensure_web_path() -> None:
    web_root = CATALOG_DIR.parents[1]
    repo_root = web_root.parent
    for path in (web_root, repo_root):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))


def _load_runtime() -> Dict[str, Any]:
    _ensure_web_path()
    from app import app
    from Web.database import db
    from Web.models import PageFolders, PagePermissions, PageVersions, Pages, Role

    return {
        "app": app,
        "db": db,
        "PageFolders": PageFolders,
        "PagePermissions": PagePermissions,
        "Pages": Pages,
        "PageVersions": PageVersions,
        "Role": Role,
    }


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    return value


def _stable_json(value: Any) -> str:
    return json.dumps(_json_safe(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def config_hash(config: Dict[str, Any]) -> str:
    payload = _stable_json(config).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _slug(value: str) -> str:
    lowered = str(value or "").strip().lower()
    slug = re.sub(r"[^a-z0-9._-]+", "-", lowered).strip("-")
    return slug or "unnamed"


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_json_safe(payload), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_manifest(path: Path = MANIFEST_PATH) -> Dict[str, Any]:
    manifest = _read_json(path)
    if manifest.get("catalog_schema") != CATALOG_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported page catalog schema {manifest.get('catalog_schema')!r}; expected {CATALOG_SCHEMA_VERSION}"
        )
    return manifest


def _validate_workbench_config(
    page_name: str,
    page_entry: Dict[str, Any],
    config: Dict[str, Any],
    page_entries: Dict[str, Dict[str, Any]],
    loaded_configs: Dict[str, Dict[str, Any]],
) -> List[str]:
    errors: List[str] = []
    if str(config.get("type") or "").casefold() != "workbench":
        return [f"workbench page {page_name!r} config must use type 'workbench'"]

    parameters = config.get("parameters")
    if not isinstance(parameters, dict):
        errors.append(f"workbench page {page_name!r} parameters must be an object")
        parameters = {}
    workbench = config.get("workbench")
    if not isinstance(workbench, dict):
        return errors + [f"workbench page {page_name!r} is missing workbench configuration"]

    layout = workbench.get("layout") or {}
    if not isinstance(layout, dict):
        errors.append(f"workbench page {page_name!r} layout must be an object")
    else:
        if layout.get("desktop", "columns") not in {"rows", "columns", "split", "stack"}:
            errors.append(f"workbench page {page_name!r} has unsupported desktop layout")
        if layout.get("form_width", "medium") not in {"narrow", "medium", "wide"}:
            errors.append(f"workbench page {page_name!r} has unsupported form width")
        if layout.get("section_style", "card") not in {"card", "flat"}:
            errors.append(f"workbench page {page_name!r} has unsupported section style")
        if layout.get("form_content_width", "contained") not in {"contained", "full"}:
            errors.append(f"workbench page {page_name!r} has unsupported form content width")
        if not isinstance(layout.get("show_section_headers", True), bool):
            errors.append(f"workbench page {page_name!r} has invalid show section headers setting")

    validation = workbench.get("validation")
    if not isinstance(validation, dict):
        errors.append(f"workbench page {page_name!r} must configure parent validation")
        validation = {}
    else:
        if validation.get("source") != "form_load" or validation.get("child") != "form":
            errors.append(f"workbench page {page_name!r} parent validation must use the form load contract")
        field = validation.get("field")
        if not isinstance(field, str) or not field.strip():
            errors.append(f"workbench page {page_name!r} parent validation must name a loaded form field")
        parent_parameter = validation.get("matches_parent_parameter")
        if not isinstance(parent_parameter, str) or parent_parameter not in parameters:
            errors.append(f"workbench page {page_name!r} parent validation references unknown parent parameter")
        if not isinstance(validation.get("message"), str) or not validation["message"].strip():
            errors.append(f"workbench page {page_name!r} parent validation must have a user-facing message")

    parent_roles = set(page_entry.get("roles") or [])
    child_names: List[str] = []
    for kind, allowed_types in (("form", {"form", "newform"}), ("table", {"table"})):
        child = workbench.get(kind)
        if not isinstance(child, dict):
            errors.append(f"workbench page {page_name!r} {kind} must be an object")
            continue
        child_name = child.get("page")
        if not isinstance(child_name, str) or PAGE_REFERENCE_PATTERN.fullmatch(child_name) is None:
            errors.append(f"workbench page {page_name!r} {kind} has an invalid child page name")
            continue
        child_names.append(child_name)
        if not isinstance(child.get("title"), str) or not child["title"].strip():
            errors.append(f"workbench page {page_name!r} {kind} must have a section title")

        child_entry = page_entries.get(child_name)
        if not child_entry or child_entry.get("active") is not True:
            errors.append(f"workbench page {page_name!r} {kind} references missing or inactive page {child_name!r}")
        else:
            if str(child_entry.get("type") or "").casefold() not in allowed_types:
                errors.append(f"workbench page {page_name!r} {kind} references incompatible page {child_name!r}")
            missing_roles = parent_roles - set(child_entry.get("roles") or [])
            if missing_roles:
                errors.append(
                    f"workbench page {page_name!r} {kind} child {child_name!r} is unavailable to roles "
                    f"{sorted(missing_roles)!r}"
                )

        mappings = child.get("parameters")
        if not isinstance(mappings, dict):
            errors.append(f"workbench page {page_name!r} {kind} parameter mappings must be an object")
            continue
        for target, mapping in mappings.items():
            if not isinstance(target, str) or not target.strip() or not isinstance(mapping, dict):
                errors.append(f"workbench page {page_name!r} {kind} has a malformed parameter mapping")
                continue
            mapping_type = mapping.get("type")
            if mapping_type == "url_param":
                source = mapping.get("value")
                if not isinstance(source, str) or source not in parameters:
                    errors.append(
                        f"workbench page {page_name!r} {kind} mapping {target!r} references unknown parent parameter"
                    )
            elif mapping_type == "literal":
                if not isinstance(mapping.get("value"), (str, int, float, bool)):
                    errors.append(f"workbench page {page_name!r} {kind} mapping {target!r} has invalid literal")
            else:
                errors.append(f"workbench page {page_name!r} {kind} mapping {target!r} has unsupported type")

        if kind == "table" and "show_actions" in child and not isinstance(child.get("show_actions"), bool):
            errors.append(f"workbench page {page_name!r} table show_actions must be boolean")

    if len(child_names) == 2 and child_names[0] == child_names[1]:
        errors.append(f"workbench page {page_name!r} form and table must reference different child pages")
    if page_name in child_names:
        errors.append(f"workbench page {page_name!r} cannot reference itself")

    form = workbench.get("form")
    form_name = form.get("page") if isinstance(form, dict) else None
    form_config = loaded_configs.get(form_name) if isinstance(form_name, str) else None
    validation_field = validation.get("field")
    if form_config is not None and isinstance(validation_field, str) and validation_field.strip():
        if not isinstance(form_config.get("load_sql"), str) or not form_config["load_sql"].strip():
            errors.append(f"workbench page {page_name!r} form child must configure load_sql for parent validation")
        form_structure = form_config.get("form_structure")
        matching_fields = (
            [field for field in form_structure if isinstance(field, dict) and field.get("name") == validation_field]
            if isinstance(form_structure, list)
            else []
        )
        if (
            not matching_fields
            or not isinstance(matching_fields[0].get("autoPopulateColumn"), str)
            or not matching_fields[0]["autoPopulateColumn"].strip()
        ):
            errors.append(
                f"workbench page {page_name!r} validation field {validation_field!r} must be populated by form load_sql"
            )
    return errors


def _validate_record_sections(
    page_name: str, page_entry: Dict[str, Any], config: Dict[str, Any], page_entries: Dict[str, Dict[str, Any]]
) -> List[str]:
    """A record page's tabs must be active Table or Form pages that everyone who can open the record can open."""
    from Web.page_system.records import SECTION_PAGE_TYPES

    errors: List[str] = []
    record = config.get("record")
    sections = record.get("sections") if isinstance(record, dict) else None
    for section in sections if isinstance(sections, list) else []:
        name = section.get("page") if isinstance(section, dict) else None
        target = page_entries.get(name) if isinstance(name, str) else None
        if not target or target.get("active") is not True:
            errors.append(f"record page {page_name!r} section references missing or inactive page {name!r}")
        elif str(target.get("type") or "").casefold() not in SECTION_PAGE_TYPES:
            errors.append(f"record page {page_name!r} section {name!r} must be a Table or Form page")
        elif not set(page_entry.get("roles") or []).issubset(set(target.get("roles") or [])):
            errors.append(f"record page {page_name!r} section {name!r} is unavailable to some page roles")
    return errors


def validate_catalog(path: Path = MANIFEST_PATH) -> Dict[str, Any]:
    """Validate the production catalog and return its parsed manifest."""
    manifest_path = Path(path).resolve()
    manifest = load_manifest(manifest_path)
    catalog_root = manifest_path.parent
    pages_root = (catalog_root / "pages").resolve()
    referenced_files: set[str] = set()
    errors: List[str] = []
    page_entries: Dict[str, Dict[str, Any]] = {
        str(page.get("name") or ""): page
        for folder in manifest.get("folders", [])
        for page in folder.get("pages", [])
        if page.get("name")
    }
    loaded_configs: Dict[str, Dict[str, Any]] = {}

    for folder in manifest.get("folders", []):
        for page in folder.get("pages", []):
            page_name = str(page.get("name") or "<unnamed>")
            raw_config = page.get("config")
            expected_hash = page.get("hash")
            hash_is_valid = isinstance(expected_hash, str) and CONFIG_HASH_PATTERN.fullmatch(expected_hash) is not None
            if expected_hash is None:
                errors.append(f"page {page_name!r} has no config hash")
            elif not hash_is_valid:
                errors.append(f"page {page_name!r} has invalid config hash: {expected_hash!r}")

            if not raw_config:
                errors.append(f"page {page_name!r} has no config file")
            else:
                config_path = (catalog_root / str(raw_config)).resolve()
                try:
                    config_path.relative_to(pages_root)
                except ValueError:
                    errors.append(f"page {page_name!r} config is outside pages/: {raw_config}")
                else:
                    relative_config = config_path.relative_to(catalog_root).as_posix()
                    referenced_files.add(relative_config)
                    if not config_path.is_file():
                        errors.append(f"page {page_name!r} config is missing: {raw_config}")
                    else:
                        try:
                            loaded_config = _read_json(config_path)
                            desired_hash = config_hash(loaded_config)
                        except (OSError, json.JSONDecodeError) as exc:
                            errors.append(f"page {page_name!r} config cannot be read: {raw_config} ({exc})")
                        else:
                            if isinstance(loaded_config, dict):
                                loaded_configs[page_name] = loaded_config
                            if hash_is_valid and expected_hash != desired_hash:
                                errors.append(
                                    f"Hash mismatch for {page_name}: manifest has {expected_hash}, "
                                    f"file has {desired_hash}"
                                )

            if page.get("active") is not True:
                errors.append(f"page {page_name!r} is not explicitly active")

            roles = page.get("roles")
            if not isinstance(roles, list):
                errors.append(f"page {page_name!r} has malformed roles; expected a list")
            elif not roles:
                errors.append(f"page {page_name!r} has no built-in role assignments")
            else:
                seen_roles: set[str] = set()
                for role in roles:
                    normalized_role = role.strip().casefold() if isinstance(role, str) else ""
                    if normalized_role and normalized_role in seen_roles:
                        errors.append(f"page {page_name!r} has duplicate role assignment {role!r}")
                    elif normalized_role:
                        seen_roles.add(normalized_role)

                    if (
                        not isinstance(role, str)
                        or role != role.strip()
                        or PERSONA_ROLE_PATTERN.fullmatch(role) is None
                    ):
                        errors.append(f"page {page_name!r} has malformed role assignment {role!r}")
                    elif role not in CATALOG_PAGE_ROLES:
                        errors.append(f"page {page_name!r} has unsupported built-in role {role!r}")

            page_type = str(page.get("type") or "").casefold()
            if page_type not in SUPPORTED_CATALOG_PAGE_TYPES:
                errors.append(f"page {page_name!r} has unsupported type {page.get('type')!r}")

            test_fields = (page_name, str(page.get("alias") or ""), str(raw_config or ""))
            if any(TEST_NAME_PATTERN.search(value) for value in test_fields):
                errors.append(f"page {page_name!r} has a test-named production entry")

    from Web.page_system.config_validator import ConfigValidator

    for page_name, config in loaded_configs.items():
        _, config_errors = ConfigValidator.validate_config(config, page_type=page_entries[page_name].get("type", ""))
        errors.extend(f"page {page_name!r}: {error}" for error in config_errors)

    for page_name, page_entry in page_entries.items():
        if str(page_entry.get("type") or "").casefold() == "dashboard":
            layout = loaded_configs.get(page_name, {}).get("dashboard")
            if not isinstance(layout, dict) or not isinstance(layout.get("widgets"), list):
                continue
            for tile in layout["widgets"]:
                name = tile.get("page") if isinstance(tile, dict) else None
                target = page_entries.get(name) if isinstance(name, str) else None
                if not target or not target.get("active") or str(target.get("type")).lower() != "widget":
                    errors.append(f"dashboard {page_name!r} references an invalid widget {name!r}")
                elif not set(page_entry.get("roles") or []).issubset(set(target.get("roles") or [])):
                    errors.append(f"dashboard {page_name!r} widget {name!r} is unavailable to some page roles")
        if str(page_entry.get("type") or "").casefold() == "record":
            errors.extend(
                _validate_record_sections(page_name, page_entry, loaded_configs.get(page_name, {}), page_entries)
            )
        access_like = page_entry.get("access_like")
        if access_like is not None and access_like not in page_entries:
            errors.append(f"page {page_name!r} access_like names an unknown page {access_like!r}")
        if str(page_entry.get("type") or "").casefold() == "warehouse_3d":
            config = loaded_configs.get(page_name, {})
            settings = config.get("warehouse_3d")
            if config.get("type") != "warehouse_3d" or not isinstance(settings, dict):
                errors.append(f"warehouse_3d page {page_name!r} requires warehouse_3d configuration")
                continue
            for key, expected_types in (("source_page", {"table"}), ("edit_page", {"form", "newform"})):
                target_name = settings.get(key)
                if key == "edit_page" and not target_name:
                    continue
                target = page_entries.get(target_name) if isinstance(target_name, str) else None
                if not target or str(target.get("type") or "").casefold() not in expected_types:
                    errors.append(f"warehouse_3d page {page_name!r} has an invalid {key}")
                elif not set(page_entry.get("roles") or []).issubset(set(target.get("roles") or [])):
                    errors.append(f"warehouse_3d page {page_name!r} {key} is unavailable to some page roles")
        if str(page_entry.get("type") or "").casefold() != "workbench":
            continue
        config = loaded_configs.get(page_name)
        if config is not None:
            errors.extend(_validate_workbench_config(page_name, page_entry, config, page_entries, loaded_configs))

    catalog_files = (
        {file.relative_to(catalog_root).as_posix() for file in pages_root.rglob("*") if file.is_file()}
        if pages_root.is_dir()
        else set()
    )
    for unreferenced in sorted(catalog_files - referenced_files):
        errors.append(f"unreferenced catalog file: {unreferenced}")

    if errors:
        raise ValueError("Invalid page catalog:\n- " + "\n- ".join(errors))
    return manifest


def _page_config_path(manifest_path: Path, page_entry: Dict[str, Any]) -> Path:
    raw = page_entry.get("config")
    if not raw:
        raise ValueError(f"Page {page_entry.get('name')!r} has no config path")
    return (manifest_path.parent / raw).resolve()


def _desired_pages(
    manifest: Dict[str, Any], manifest_path: Path
) -> Iterable[tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], str]]:
    for folder in manifest.get("folders", []):
        for page in folder.get("pages", []):
            config_path = _page_config_path(manifest_path, page)
            config = _read_json(config_path)
            desired_hash = config_hash(config)
            expected_hash = page.get("hash")
            if expected_hash and expected_hash != desired_hash:
                raise ValueError(
                    f"Hash mismatch for {page.get('name')}: manifest has {expected_hash}, file has {desired_hash}"
                )
            yield folder, page, config, desired_hash


def _live_or_latest_version(db, PageVersions, page) -> Any:
    live = (
        db.session.query(PageVersions)
        .filter_by(page_id=page.id, live_version=True)
        .order_by(PageVersions.id.desc())
        .first()
    )
    if live:
        return live
    return db.session.query(PageVersions).filter_by(page_id=page.id).order_by(PageVersions.id.desc()).first()


def _ensure_state_table(db) -> None:
    db.session.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS {ENGINE_SCHEMA}.{STATE_TABLE} (
                page_name TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT :source,
                catalog_version TEXT NOT NULL,
                config_hash TEXT NOT NULL,
                applied_version_id BIGINT NULL REFERENCES {ENGINE_SCHEMA}.page_versions(id) ON DELETE SET NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        ),
        {"source": CATALOG_SOURCE},
    )


def _load_state(db) -> Dict[str, Dict[str, Any]]:
    rows = db.session.execute(
        text(
            f"""
            SELECT page_name, source, catalog_version, config_hash, applied_version_id
            FROM {ENGINE_SCHEMA}.{STATE_TABLE}
            WHERE source = :source
            """
        ),
        {"source": CATALOG_SOURCE},
    ).mappings()
    return {str(row["page_name"]): dict(row) for row in rows}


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


def _upsert_state(db, page_name: str, catalog_version: str, desired_hash: str, version_id: Optional[int]) -> None:
    db.session.execute(
        text(
            f"""
            INSERT INTO {ENGINE_SCHEMA}.{STATE_TABLE}
                (page_name, source, catalog_version, config_hash, applied_version_id, applied_at)
            VALUES
                (:page_name, :source, :catalog_version, :config_hash, :version_id, NOW())
            ON CONFLICT (page_name) DO UPDATE
            SET source = EXCLUDED.source,
                catalog_version = EXCLUDED.catalog_version,
                config_hash = EXCLUDED.config_hash,
                applied_version_id = EXCLUDED.applied_version_id,
                applied_at = NOW()
            """
        ),
        {
            "page_name": page_name,
            "source": CATALOG_SOURCE,
            "catalog_version": catalog_version,
            "config_hash": desired_hash,
            "version_id": version_id,
        },
    )


def _role_names_for_page(db, page_id: int) -> List[str]:
    rows = db.session.execute(
        text(
            """
            SELECT r.name
            FROM engine.page_permissions pp
            JOIN role r ON r.id = pp.role_id
            WHERE pp.page_id = :page_id
            ORDER BY r.name
            """
        ),
        {"page_id": page_id},
    ).fetchall()
    return _sorted_role_names(str(row[0]) for row in rows)


def _sorted_role_names(role_names: Iterable[str]) -> List[str]:
    return sorted((str(role_name) for role_name in role_names), key=lambda value: value.casefold())


def _managed_role_names(role_names: Iterable[str]) -> List[str]:
    return _sorted_role_names(role for role in role_names if role in MANAGED_ROLE_NAMES)


def _sync_roles(db, Role, PagePermissions, page_id: int, role_names: List[str]) -> None:
    managed_role_ids = db.session.query(Role.id).filter(Role.name.in_(MANAGED_ROLE_NAMES))
    db.session.query(PagePermissions).filter(
        PagePermissions.page_id == page_id,
        PagePermissions.role_id.in_(managed_role_ids),
    ).delete(synchronize_session=False)
    for role_name in role_names:
        role = db.session.query(Role).filter_by(name=role_name).first()
        if role is None:
            role = Role(name=role_name)
            db.session.add(role)
            db.session.flush()
        db.session.add(PagePermissions(page_id=page_id, role_id=role.id))


def _copy_site_roles(db, Pages, PagePermissions, page_id: int, source_name: str) -> List[str]:
    """Give a new page the permission groups a site made itself that can open ``source_name``."""
    source = db.session.query(Pages).filter_by(name=source_name).first()
    if source is None:
        return []
    names = [name for name in _role_names_for_page(db, source.id) if name not in MANAGED_ROLE_NAMES]
    for (role_id,) in db.session.execute(
        text(
            "SELECT pp.role_id FROM engine.page_permissions pp JOIN role r ON r.id = pp.role_id "
            "WHERE pp.page_id = :page_id AND r.name NOT IN :managed"
        ).bindparams(bindparam("managed", expanding=True)),
        {"page_id": source.id, "managed": sorted(MANAGED_ROLE_NAMES)},
    ).fetchall():
        db.session.add(PagePermissions(page_id=page_id, role_id=role_id))
    db.session.flush()
    return names


def sync_catalog(
    manifest_path: Path = MANIFEST_PATH,
    *,
    apply: bool = False,
    force: bool = False,
) -> CatalogSyncResult:
    manifest_path = Path(manifest_path)
    manifest = validate_catalog(manifest_path)
    catalog_version = str(manifest.get("catalog_version") or "unknown")
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    PageFolders = runtime["PageFolders"]
    PagePermissions = runtime["PagePermissions"]
    Pages = runtime["Pages"]
    PageVersions = runtime["PageVersions"]
    Role = runtime["Role"]
    result = CatalogSyncResult(apply=apply)
    keep_local = bool(os.getenv("WT_KEEP_LOCAL_CHANGES"))

    def keep_page(page_name, desired_hash, version):
        # The supplied version becomes the baseline, so only its next change needs a decision.
        result.add("keep_local_page", page_name, "the supplied page changed too")
        if apply:
            _upsert_state(db, page_name, catalog_version, desired_hash, int(version.id) if version else None)

    with app.app_context():
        if apply:
            _ensure_state_table(db)
        state = _load_state(db) if _state_table_exists(db) else {}

        folders_by_name = {folder.name: folder for folder in db.session.query(PageFolders).all()}

        for folder_entry in manifest.get("folders", []):
            name = folder_entry["name"]
            folder = folders_by_name.get(name)
            if folder is None:
                result.add("create_folder", name)
                if apply:
                    folder = PageFolders(
                        name=name,
                        icon=folder_entry.get("icon") or "package",
                        weight=folder_entry.get("weight", 99),
                    )
                    db.session.add(folder)
                    db.session.flush()
                    folders_by_name[name] = folder
            else:
                changes = []
                if folder.icon != folder_entry.get("icon"):
                    changes.append("icon")
                if int(folder.weight or 0) != int(folder_entry.get("weight") or 0):
                    changes.append("weight")
                if changes:
                    result.add("update_folder", name, ",".join(changes))
                    if apply:
                        folder.icon = folder_entry.get("icon")
                        folder.weight = folder_entry.get("weight")

        if apply:
            db.session.flush()
            folders_by_name = {folder.name: folder for folder in db.session.query(PageFolders).all()}

        for folder_entry in manifest.get("folders", []):
            parent_name = folder_entry.get("parent")
            if not parent_name:
                continue
            folder = folders_by_name.get(folder_entry["name"])
            parent = folders_by_name.get(parent_name)
            if parent is None:
                raise ValueError(f"Folder {folder_entry['name']} references missing parent {parent_name}")
            if folder and folder.parent_id != parent.id:
                result.add("update_folder_parent", folder_entry["name"], parent_name)
                if apply:
                    folder.parent_id = parent.id

        if apply:
            db.session.flush()

        for folder_entry, page_entry, config, desired_hash in _desired_pages(manifest, manifest_path):
            page_name = page_entry["name"]
            page = db.session.query(Pages).filter_by(name=page_name).first()
            live_or_latest = _live_or_latest_version(db, PageVersions, page) if page else None
            current_hash = config_hash(live_or_latest.data or {}) if live_or_latest else None
            state_row = state.get(page_name)
            tracked_hash = state_row.get("config_hash") if state_row else None

            # Independently published pages can already match the new catalog.
            # Adopt that shared baseline without replacing the existing version.
            if page and tracked_hash and current_hash not in (tracked_hash, desired_hash) and not force:
                if desired_hash != tracked_hash and keep_local:
                    keep_page(page_name, desired_hash, live_or_latest)
                elif desired_hash != tracked_hash:
                    result.conflicts.append(
                        {
                            "page": page_name,
                            "reason": "both the live page and source catalog changed",
                            "current_hash": current_hash or "",
                            "tracked_hash": tracked_hash,
                            "desired_hash": desired_hash,
                        }
                    )
                else:
                    result.add("preserve_local_page", page_name, "catalog unchanged")
                continue

            if (
                page
                and not tracked_hash
                and current_hash != desired_hash
                and not force
                and not os.getenv("WT_CATALOG_BOOTSTRAP")
            ):
                if keep_local:
                    keep_page(page_name, desired_hash, live_or_latest)
                    continue
                result.conflicts.append(
                    {
                        "page": page_name,
                        "reason": "unmanaged existing page differs from source catalog",
                        "current_hash": current_hash or "",
                        "tracked_hash": "unmanaged",
                        "desired_hash": desired_hash,
                    }
                )
                continue

            folder = folders_by_name.get(folder_entry["name"])
            if folder is None and apply:
                raise ValueError(f"Folder {folder_entry['name']} was not created")

            role_names = _sorted_role_names(page_entry.get("roles") or [])
            version_id: Optional[int] = int(live_or_latest.id) if live_or_latest else None

            if page is None:
                result.add("create_page", page_name)
                if apply:
                    page = Pages(
                        name=page_name,
                        alias=page_entry.get("alias"),
                        type=page_entry.get("type") or (config or {}).get("type") or "Table",
                        folder_id=folder.id,
                        weight=page_entry.get("weight", 99),
                        active=page_entry.get("active", True),
                        visible_on_menu=page_entry.get("visible_on_menu", True),
                    )
                    db.session.add(page)
                    db.session.flush()
                    if page_entry.get("access_like"):
                        copied = _copy_site_roles(db, Pages, PagePermissions, page.id, page_entry["access_like"])
                        if copied:
                            result.add("copy_site_roles", page_name, ",".join(copied))
            else:
                metadata_changes = []
                desired_folder_id = folder.id if folder else page.folder_id
                updates = {
                    "alias": page_entry.get("alias"),
                    "type": page_entry.get("type") or (config or {}).get("type") or page.type,
                    "folder_id": desired_folder_id,
                    "weight": page_entry.get("weight", 99),
                    "active": page_entry.get("active", True),
                    "visible_on_menu": page_entry.get("visible_on_menu", True),
                }
                for attr, desired in updates.items():
                    if getattr(page, attr) != desired:
                        metadata_changes.append(attr)
                        if apply:
                            setattr(page, attr, desired)
                if metadata_changes:
                    result.add("update_page_metadata", page_name, ",".join(metadata_changes))

            if current_hash != desired_hash:
                result.add("update_page_config", page_name, desired_hash)
                if apply:
                    db.session.query(PageVersions).filter_by(page_id=page.id).update({PageVersions.live_version: False})
                    version = PageVersions(
                        page_id=page.id,
                        version=f"Catalog {catalog_version}",
                        data=config,
                        live_version=True,
                    )
                    db.session.add(version)
                    db.session.flush()
                    version_id = int(version.id)
            elif page and live_or_latest and not live_or_latest.live_version:
                result.add("set_live_version", page_name, str(live_or_latest.id))
                if apply:
                    db.session.query(PageVersions).filter_by(page_id=page.id).update({PageVersions.live_version: False})
                    live_or_latest.live_version = True
                    version_id = int(live_or_latest.id)

            if page is not None:
                existing_roles = _role_names_for_page(db, page.id)
                if _managed_role_names(existing_roles) != role_names:
                    result.add("update_page_roles", page_name, ",".join(role_names) or "(none)")
                    if apply:
                        _sync_roles(db, Role, PagePermissions, page.id, role_names)

            if apply and page is not None:
                _upsert_state(db, page_name, catalog_version, desired_hash, version_id)

        if result.conflicts and apply:
            db.session.rollback()
            raise CatalogConflictError(f"{len(result.conflicts)} page catalog conflict(s) found")

        if apply:
            db.session.commit()
        else:
            db.session.rollback()

    return result


def export_catalog(
    output_dir: Path = CATALOG_DIR,
    *,
    catalog_version: Optional[str] = None,
) -> Dict[str, Any]:
    output_dir = Path(output_dir)
    pages_dir = output_dir / "pages"
    runtime = _load_runtime()
    app = runtime["app"]
    db = runtime["db"]
    PageFolders = runtime["PageFolders"]
    Pages = runtime["Pages"]
    PageVersions = runtime["PageVersions"]

    manifest: Dict[str, Any] = {
        "catalog_schema": CATALOG_SCHEMA_VERSION,
        "catalog_version": catalog_version or datetime.now(timezone.utc).strftime("%Y.%m.%d"),
        "source": CATALOG_SOURCE,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "folders": [],
    }

    with app.app_context():
        folders = db.session.query(PageFolders).order_by(PageFolders.weight, PageFolders.name).all()
        folder_by_id = {folder.id: folder for folder in folders}

        for folder in folders:
            folder_slug = _slug(folder.name)
            folder_entry = {
                "name": folder.name,
                "icon": folder.icon,
                "weight": int(folder.weight or 0),
                "parent": folder_by_id.get(folder.parent_id).name if folder.parent_id in folder_by_id else None,
                "pages": [],
            }

            pages = db.session.query(Pages).filter_by(folder_id=folder.id).order_by(Pages.weight, Pages.name).all()
            for page in pages:
                version = _live_or_latest_version(db, PageVersions, page)
                config = version.data if version else {}
                config_file = pages_dir / folder_slug / f"{_slug(page.name)}.json"
                _write_json(config_file, config)
                rel_path = config_file.relative_to(output_dir).as_posix()
                page_entry = {
                    "name": page.name,
                    "alias": page.alias,
                    "type": page.type,
                    "weight": int(page.weight or 0),
                    "active": bool(page.active),
                    "visible_on_menu": bool(page.visible_on_menu),
                    "roles": _role_names_for_page(db, page.id),
                    "config": rel_path,
                    "hash": config_hash(config or {}),
                    "source_version": version.version if version else None,
                    "source_live": bool(version.live_version) if version else False,
                }
                folder_entry["pages"].append(page_entry)

            manifest["folders"].append(folder_entry)

    _write_json(output_dir / "manifest.json", manifest)
    return manifest
