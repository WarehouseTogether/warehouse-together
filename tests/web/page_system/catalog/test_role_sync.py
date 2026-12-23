"""Default catalog upgrades preserve local grants and detect install drift."""

from types import SimpleNamespace
import sqlite3

import pytest
from sqlalchemy import Column, Integer, String, create_engine, text
from sqlalchemy.orm import Session, declarative_base

from Web.page_system.catalog.core import _managed_role_names, _role_names_for_page, _sync_roles
from deployment.engine_setup import core as engine_catalog


Base = declarative_base()


class Role(Base):
    __tablename__ = "role"
    __table_args__ = {"schema": "public"}
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True)


class PagePermission(Base):
    __tablename__ = "page_permissions"
    __table_args__ = {"schema": "engine"}
    page_id = Column(Integer, primary_key=True)
    role_id = Column(Integer, primary_key=True)


@pytest.fixture
def db(monkeypatch):
    # Raw SQL should return actual booleans, as the production PostgreSQL driver does.
    monkeypatch.setitem(sqlite3.converters, "BOOLEAN", lambda value: bool(int(value)))
    engine = create_engine("sqlite://", connect_args={"detect_types": sqlite3.PARSE_DECLTYPES})
    with engine.connect() as connection:
        connection.execute(text("ATTACH DATABASE ':memory:' AS public"))
        connection.execute(text("ATTACH DATABASE ':memory:' AS engine"))
        Base.metadata.create_all(connection)
        connection.execute(text("""
            CREATE TABLE engine.roles_handset_process_installs (
                install_id INTEGER, role_id INTEGER, PRIMARY KEY (install_id, role_id)
            )
        """))
        with Session(connection) as session:
            yield SimpleNamespace(session=session)
    engine.dispose()


def seed_roles(db, names):
    roles = [Role(name=name) for name in names]
    db.session.add_all(roles)
    db.session.flush()
    return {role.name: role.id for role in roles}


def install_roles(db):
    return {row[0] for row in db.session.execute(text("""
        SELECT r.name FROM engine.roles_handset_process_installs i
        JOIN public.role r ON r.id = i.role_id WHERE i.install_id = 10
    """))}


def test_page_sync_replaces_builtin_grants_and_preserves_custom_grants(db):
    roles = seed_roles(db, ["receiver", "operative", "site_auditor"])
    db.session.add_all([PagePermission(page_id=1, role_id=value) for value in roles.values()])
    db.session.flush()

    for _ in range(2):
        _sync_roles(db, Role, PagePermission, 1, ["stock_control", "superuser"])
        db.session.flush()
        assert _role_names_for_page(db, 1) == ["site_auditor", "stock_control", "superuser"]
        # This is the comparison used by the complete sync; custom roles do not
        # cause a repeated update on the next catalog run.
        assert _managed_role_names(_role_names_for_page(db, 1)) == ["stock_control", "superuser"]


def test_install_role_sync_preserves_custom_grants_and_is_idempotent(db):
    roles = seed_roles(db, ["user", "Receiving", "operative", "site_auditor"])
    for role_id in roles.values():
        db.session.execute(text("INSERT INTO engine.roles_handset_process_installs VALUES (10, :role_id)"), {"role_id": role_id})
    result = engine_catalog.EngineSetupResult(apply=True)
    desired = ["admin", "stock_control", "superuser"]
    engine_catalog._sync_install_roles(db, 10, desired, result, True)
    assert install_roles(db) == set(desired) | {"site_auditor"}
    assert len(result.actions) == 1
    repeated = engine_catalog.EngineSetupResult(apply=True)
    engine_catalog._sync_install_roles(db, 10, desired, repeated, True)
    assert not repeated.actions


@pytest.mark.parametrize("drift", [None, "settings", "custom_role"])
def test_full_install_sync_preserves_custom_hash_and_detects_local_drift(db, monkeypatch, drift):
    roles = seed_roles(db, ["user", "site_auditor"])
    for role_id in roles.values():
        db.session.execute(text("INSERT INTO engine.roles_handset_process_installs VALUES (10, :role_id)"), {"role_id": role_id})
    existing = {
        "id": 10, "process_id": 20, "menu_path": "Stock/Count", "display_name": "Count",
        "sort_order": 0, "active": True, "settings": {"post_adjustments": {"value": True}},
        "category": "Stock",
    }
    original_payload = {key: value for key, value in existing.items() if key not in {"id", "process_id"}}
    original_payload["roles"] = ["site_auditor", "user"]
    stored_hash = [engine_catalog._metadata_hash(original_payload)]
    desired = {**existing, "process_key": "stock.location_count", "script_location": "Stock/location_count.py",
               "roles": ["admin", "stock_control", "superuser"]}
    monkeypatch.setattr(engine_catalog, "_table_exists", lambda *args: True)
    monkeypatch.setattr(engine_catalog, "_column_exists", lambda *args: True)
    monkeypatch.setattr(engine_catalog, "_find_process_id", lambda *args: 20)
    monkeypatch.setattr(engine_catalog, "_find_handset_install", lambda *args: existing)
    monkeypatch.setattr(engine_catalog, "_catalog_state_hash", lambda *args: stored_hash[0])
    monkeypatch.setattr(engine_catalog, "_upsert_catalog_state", lambda *args: stored_hash.__setitem__(0, args[-1]))
    monkeypatch.setattr(engine_catalog, "_deactivate_file_catalog_installs_not_in_manifest", lambda *args: None)
    if drift == "settings":
        existing["settings"] = {"post_adjustments": {"value": False}}
    elif drift == "custom_role":
        custom_role = seed_roles(db, ["local_counters"])["local_counters"]
        db.session.execute(text("INSERT INTO engine.roles_handset_process_installs VALUES (10, :role_id)"), {"role_id": custom_role})

    manifest = {"catalog_version": "four-groups", "handset_process_installs": [desired]}
    result = engine_catalog.EngineSetupResult(apply=True)
    engine_catalog._sync_handset_installs(db, manifest, result, True)
    if drift:
        assert len(result.conflicts) == 1
        assert "user" in install_roles(db)
        assert not result.actions
    else:
        assert not result.conflicts
        assert install_roles(db) == {"admin", "stock_control", "superuser", "site_auditor"}
        payload = {**original_payload, "roles": ["admin", "site_auditor", "stock_control", "superuser"]}
        assert stored_hash[0] == engine_catalog._metadata_hash(payload)
        repeated = engine_catalog.EngineSetupResult(apply=True)
        engine_catalog._sync_handset_installs(db, manifest, repeated, True)
        assert not repeated.conflicts
        assert not repeated.actions


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("matching", [False, True])
def test_install_sync_adopts_convergence_but_preserves_local_changes(db, monkeypatch, apply, matching):
    roles = seed_roles(db, ["stock_control", "site_auditor"])
    for role_id in roles.values():
        db.session.execute(text("INSERT INTO engine.roles_handset_process_installs VALUES (10, :role_id)"), {"role_id": role_id})
    existing = {
        "id": 10, "process_id": 20, "menu_path": "Stock/Count", "display_name": "Count",
        "sort_order": 0, "active": True, "settings": {"post_adjustments": {"value": True}},
        "category": "Stock",
    }
    desired = {**existing, "process_key": "stock.location_count", "script_location": "Stock/location_count.py",
               "roles": ["stock_control"]}
    payload = {key: value for key, value in existing.items() if key not in {"id", "process_id"}}
    payload["roles"] = ["site_auditor", "stock_control"]
    original_payload = {**payload, "display_name": "Old name"} if matching else payload
    original_hash = engine_catalog._metadata_hash(original_payload)
    stored_hash = [original_hash]
    if not matching:
        existing["settings"] = {"post_adjustments": {"value": False}}
    monkeypatch.setattr(engine_catalog, "_table_exists", lambda *args: True)
    monkeypatch.setattr(engine_catalog, "_column_exists", lambda *args: True)
    monkeypatch.setattr(engine_catalog, "_find_process_id", lambda *args: 20)
    monkeypatch.setattr(engine_catalog, "_find_handset_install", lambda *args: existing)
    monkeypatch.setattr(engine_catalog, "_catalog_state_hash", lambda *args: stored_hash[0])
    monkeypatch.setattr(engine_catalog, "_upsert_catalog_state", lambda *args: stored_hash.__setitem__(0, args[-1]))
    monkeypatch.setattr(engine_catalog, "_deactivate_file_catalog_installs_not_in_manifest", lambda *args: None)
    result = engine_catalog.EngineSetupResult(apply=apply)

    engine_catalog._sync_handset_installs(db, {"catalog_version": "next", "handset_process_installs": [desired]}, result, apply)

    assert not result.conflicts
    assert [action.action for action in result.actions] == ([] if matching else ["preserve_local_handset_install"])
    assert install_roles(db) == {"stock_control", "site_auditor"}
    assert existing["settings"]["post_adjustments"]["value"] is matching
    assert stored_hash[0] == (engine_catalog._metadata_hash(payload) if matching and apply else original_hash)


@pytest.mark.parametrize("apply", [False, True])
def test_preserved_file_catalog_install_stays_active_while_obsolete_install_is_deactivated(db, monkeypatch, apply):
    db.session.execute(text("CREATE TABLE engine.handset_process_installs (id INTEGER PRIMARY KEY, process_id INTEGER, active BOOLEAN)"))
    db.session.execute(text("CREATE TABLE engine.handset_process_catalog_state (install_id INTEGER, source TEXT)"))
    for install_id, process_id in ((10, 20), (11, 20), (12, 21)):
        db.session.execute(text("INSERT INTO engine.handset_process_installs VALUES (:id, :process_id, TRUE)"),
                           {"id": install_id, "process_id": process_id})
        db.session.execute(text("INSERT INTO engine.handset_process_catalog_state VALUES (:id, 'handset_process_files')"), {"id": install_id})
    role_id = seed_roles(db, ["stock_control"])["stock_control"]
    db.session.execute(text("INSERT INTO engine.roles_handset_process_installs VALUES (10, :role_id)"), {"role_id": role_id})
    existing = {
        "id": 10, "process_id": 20, "menu_path": "Stock/Count", "display_name": "Count",
        "sort_order": 0, "active": True, "settings": {"post_adjustments": {"value": False}},
        "category": "Stock",
    }
    desired = {**existing, "process_key": "stock.location_count", "script_location": "Stock/location_count.py",
               "settings": {"post_adjustments": {"value": True}}, "roles": ["stock_control"]}
    tracked_payload = {key: value for key, value in desired.items()
                       if key not in {"id", "process_id", "process_key", "script_location"}}
    monkeypatch.setattr(engine_catalog, "_table_exists", lambda *args: True)
    monkeypatch.setattr(engine_catalog, "_column_exists", lambda *args: True)
    monkeypatch.setattr(engine_catalog, "_find_process_id", lambda *args: 20)
    monkeypatch.setattr(engine_catalog, "_find_handset_install", lambda *args: existing)
    monkeypatch.setattr(engine_catalog, "_catalog_state_hash", lambda *args: engine_catalog._metadata_hash(tracked_payload))
    result = engine_catalog.EngineSetupResult(apply=apply)

    engine_catalog._sync_handset_installs(db, {"catalog_version": "next", "handset_process_installs": [desired]}, result, apply)

    assert not result.conflicts
    assert [(action.action, action.target) for action in result.actions] == [
        ("preserve_local_handset_install", "Stock/location_count.py:Stock/Count"),
        ("deactivate_handset_file_catalog_install", "11"),
    ]
    active = dict(db.session.execute(text("SELECT id, active FROM engine.handset_process_installs")).all())
    assert active[10] is True
    assert active[11] is (not apply)
    # Process 21 has no engine-catalog replacement and must retain its only menu entry.
    assert active[12] is True
    assert existing["settings"]["post_adjustments"]["value"] is False


@pytest.mark.parametrize("apply", [False, True])
def test_empty_engine_install_manifest_does_not_retire_file_catalog_installs(db, monkeypatch, apply):
    db.session.execute(text("CREATE TABLE engine.handset_process_installs (id INTEGER PRIMARY KEY, process_id INTEGER, active BOOLEAN)"))
    db.session.execute(text("CREATE TABLE engine.handset_process_catalog_state (install_id INTEGER, source TEXT)"))
    db.session.execute(text("INSERT INTO engine.handset_process_installs VALUES (10, 20, TRUE)"))
    db.session.execute(text("INSERT INTO engine.handset_process_catalog_state VALUES (10, 'handset_process_files')"))
    monkeypatch.setattr(engine_catalog, "_table_exists", lambda *args: True)
    monkeypatch.setattr(engine_catalog, "_column_exists", lambda *args: True)
    result = engine_catalog.EngineSetupResult(apply=apply)

    engine_catalog._sync_handset_installs(db, {"catalog_version": "next", "handset_process_installs": []}, result, apply)

    assert not result.conflicts
    assert not result.actions
    assert db.session.execute(text("SELECT active FROM engine.handset_process_installs WHERE id = 10")).scalar() is True
