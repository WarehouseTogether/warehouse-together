"""Process metadata hashes include retained custom grants without hiding drift."""

from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import Boolean, Column, Integer, JSON, String, create_engine, text
from sqlalchemy.orm import Session, declarative_base

from process_catalog import core


Base = declarative_base()


class Role(Base):
    __tablename__ = "role"
    __table_args__ = {"schema": "public"}
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True)


class Process(Base):
    __tablename__ = "handset_processes"
    __table_args__ = {"schema": "engine"}
    id = Column(Integer, primary_key=True)
    name = Column(String)
    description = Column(String)
    category = Column(String)
    default_menu_path = Column(String)
    script_location = Column(String)
    process_key = Column(String)
    settings = Column(JSON)
    active = Column(Boolean)
    is_template = Column(Boolean)
    is_library = Column(Boolean)


class Install(Base):
    __tablename__ = "handset_process_installs"
    __table_args__ = {"schema": "engine"}
    id = Column(Integer, primary_key=True)
    process_id = Column(Integer)
    menu_path = Column(String)
    display_name = Column(String)
    sort_order = Column(Integer)
    active = Column(Boolean)
    settings = Column(JSON)


class InstallRole(Base):
    __tablename__ = "roles_handset_process_installs"
    __table_args__ = {"schema": "engine"}
    install_id = Column(Integer, primary_key=True)
    role_id = Column(Integer, primary_key=True)


@pytest.fixture
def catalog(monkeypatch):
    source = core.DiscoveredProcess(
        name="Location Count", description="Count a location", category="Stock",
        default_menu_path="Stock/Count", script_location="Stock/location_count.py",
        process_key="stock.location_count",
        settings={"post_adjustments": {"type": "Boolean", "default": True, "value": True,
                                        "description": "Post count adjustments"}},
        roles=["admin", "stock_control", "superuser"],
    )
    # Uppercase custom names must use the same order in source and live hashes.
    live = replace(source, roles=["admin", "Site Auditors", "stock_control", "superuser"])
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        connection.execute(text("ATTACH DATABASE ':memory:' AS public"))
        connection.execute(text("ATTACH DATABASE ':memory:' AS engine"))
        Base.metadata.create_all(connection)
        connection.commit()
        with Session(connection) as session:
            fields = source.to_dict()
            fields.pop("sort_order")
            fields.pop("roles")
            process = Process(id=1, **fields)
            install = Install(id=2, process_id=1, menu_path=source.default_menu_path,
                              display_name=source.name, sort_order=0, active=True,
                              settings=deepcopy(source.settings))
            session.add_all([process, install])
            for number, name in enumerate(live.roles, start=1):
                session.add(Role(id=number, name=name))
                session.add(InstallRole(install_id=2, role_id=number))
            session.commit()
            db = SimpleNamespace(session=session)
            state = {source.script_location: {"metadata_hash": core._metadata_hash(live), "install_id": 2}}
            runtime = {"app": SimpleNamespace(app_context=nullcontext), "db": db,
                       "HandsetProcessInstallRoles": InstallRole, "HandsetProcessInstalls": Install,
                       "HandsetProcesses": Process, "Role": Role}
            monkeypatch.setattr(core, "_load_runtime", lambda: runtime)
            monkeypatch.setattr(core, "_load_manifest", lambda *args: {"catalog_version": "four-groups"})
            monkeypatch.setattr(core, "discover_processes", lambda **kwargs: [deepcopy(source)])
            monkeypatch.setattr(core, "_ensure_state_table", lambda *args: None)
            monkeypatch.setattr(core, "_state_table_exists", lambda *args: True)
            monkeypatch.setattr(core, "_load_state", lambda *args: state)

            def upsert_state(db, process, version, metadata_hash, process_id, install_id):
                state[process.script_location] = {"metadata_hash": metadata_hash, "install_id": install_id}

            monkeypatch.setattr(core, "_upsert_state", upsert_state)
            yield SimpleNamespace(source=source, db=db, state=state, install=install, process=process)
    engine.dispose()


def test_process_sync_preserves_custom_grants_and_repeats_without_conflicts(catalog):
    catalog.source.description = "Count all stock in the scanned location"
    result = core.sync_catalog(apply=True)
    assert [action.action for action in result.actions] == ["update_process"]
    assert core._role_names_for_install(catalog.db, 2) == ["admin", "Site Auditors", "stock_control", "superuser"]
    expected = replace(catalog.source, roles=["admin", "Site Auditors", "stock_control", "superuser"])
    assert catalog.state[catalog.source.script_location]["metadata_hash"] == core._metadata_hash(expected)

    for apply in (False, True):
        repeated = core.sync_catalog(apply=apply)
        assert not repeated.actions
        assert not repeated.conflicts


def test_process_sync_still_rejects_competing_settings_changes(catalog):
    catalog.source.description = "Updated source instructions"
    catalog.install.settings = {"post_adjustments": {**catalog.source.settings["post_adjustments"], "value": False}}
    catalog.db.session.commit()
    original_hash = catalog.state[catalog.source.script_location]["metadata_hash"]
    with pytest.raises(core.CatalogConflictError):
        core.sync_catalog(apply=True)
    assert catalog.install.settings["post_adjustments"]["value"] is False
    assert catalog.process.description == "Count a location"
    assert catalog.state[catalog.source.script_location]["metadata_hash"] == original_hash


@pytest.mark.parametrize("apply", [False, True])
def test_process_sync_adopts_matching_live_and_source_with_stale_tracking(catalog, apply):
    original_hash = catalog.state[catalog.source.script_location]["metadata_hash"]
    catalog.source.description = "Already published instructions"
    catalog.process.description = catalog.source.description
    catalog.db.session.commit()

    result = core.sync_catalog(apply=apply)

    assert not result.conflicts
    assert not result.actions
    expected = replace(catalog.source, roles=["admin", "Site Auditors", "stock_control", "superuser"])
    assert core._role_names_for_install(catalog.db, 2) == expected.roles
    assert catalog.state[catalog.source.script_location]["metadata_hash"] == (
        core._metadata_hash(expected) if apply else original_hash
    )
    assert catalog.db.session.query(Process).count() == 1
    assert catalog.db.session.query(Install).count() == 1

    if apply:
        catalog.source.description = "Next release instructions"
        upgraded = core.sync_catalog(apply=True)
        assert not upgraded.conflicts
        assert catalog.process.description == catalog.source.description


def test_process_sync_preserves_local_settings_when_source_unchanged(catalog):
    original_hash = catalog.state[catalog.source.script_location]["metadata_hash"]
    catalog.install.settings = {"post_adjustments": {**catalog.source.settings["post_adjustments"], "value": False}}
    catalog.db.session.commit()

    result = core.sync_catalog(apply=True)

    assert not result.conflicts
    assert [action.action for action in result.actions] == ["preserve_local_process"]
    assert catalog.install.settings["post_adjustments"]["value"] is False
    assert catalog.state[catalog.source.script_location]["metadata_hash"] == original_hash


@pytest.mark.parametrize("role_name", ["operative", "receiver"])
def test_process_sync_does_not_fold_builtin_or_legacy_drift_into_desired_defaults(catalog, role_name):
    catalog.source.description = "Updated source instructions"
    role = Role(name=role_name)
    catalog.db.session.add(role)
    catalog.db.session.flush()
    catalog.db.session.add(InstallRole(install_id=2, role_id=role.id))
    catalog.db.session.commit()
    with pytest.raises(core.CatalogConflictError) as raised:
        core.sync_catalog(apply=True)
    expected = replace(catalog.source, roles=["admin", "Site Auditors", "stock_control", "superuser"])
    assert core._metadata_hash(expected) in str(raised.value)


def setting(value, default="A", **extra):
    return {"type": "String", "default": default, "value": value, "description": "Example", **extra}


@pytest.fixture
def fuller_script(catalog):
    """The script always had these settings. Only a later release reads all of them."""
    catalog.source.compared_settings = catalog.source.settings
    catalog.source.settings = {
        **catalog.source.settings,
        "added": setting("A"),
        "saved": setting("A", options=["A", "B"]),
    }
    catalog.install.settings = {**catalog.install.settings, "saved": setting("B")}
    catalog.db.session.commit()
    return catalog


def test_sync_adds_missing_settings_and_keeps_saved_values(fuller_script):
    catalog = fuller_script
    recorded = catalog.state[catalog.source.script_location]["metadata_hash"]
    preview = core.sync_catalog()
    assert [action.action for action in preview.actions] == ["update_process", "update_install"]
    assert "added" not in catalog.install.settings

    core.sync_catalog(apply=True)
    assert catalog.install.settings["added"] == setting("A")
    assert catalog.install.settings["saved"] == setting("B", options=["A", "B"])
    assert set(catalog.process.settings) == {"post_adjustments", "added", "saved"}
    assert catalog.state[catalog.source.script_location]["metadata_hash"] == recorded
    assert not core.sync_catalog(apply=True).actions


@pytest.mark.parametrize("release_changed", [False, True])
def test_a_process_kept_with_local_changes_still_gets_missing_settings(fuller_script, monkeypatch, release_changed):
    catalog = fuller_script
    catalog.install.display_name = "Our count"
    catalog.install.settings = {
        **catalog.install.settings,
        "post_adjustments": {**catalog.source.settings["post_adjustments"], "value": False},
    }
    catalog.db.session.commit()
    if release_changed:
        catalog.source.description = "Updated source instructions"
        monkeypatch.setenv("WT_KEEP_LOCAL_CHANGES", "1")

    result = core.sync_catalog(apply=True)

    kept = "keep_local_process" if release_changed else "preserve_local_process"
    assert [action.action for action in result.actions] == [kept, "add_process_settings"]
    assert catalog.install.display_name == "Our count"
    values = {key: entry["value"] for key, entry in catalog.install.settings.items()}
    assert values == {"post_adjustments": False, "added": "A", "saved": "B"}
    repeated = core.sync_catalog(apply=True)
    assert [action.action for action in repeated.actions] == ["preserve_local_process"]


def test_a_setting_added_by_a_later_release_is_not_a_conflict(fuller_script):
    catalog = fuller_script
    catalog.install.display_name = "Our count"
    catalog.db.session.commit()
    core.sync_catalog(apply=True)
    catalog.source.settings = {**catalog.source.settings, "newest": setting("A")}
    core.sync_catalog(apply=True)
    assert catalog.install.settings["newest"] == setting("A")


def test_a_default_that_was_once_unreadable_is_filled_in(catalog):
    unreadable = {"mode": setting(None, default=None)}
    catalog.source.settings = unreadable
    catalog.install.settings = catalog.process.settings = unreadable
    catalog.db.session.commit()
    live = replace(catalog.source, roles=["admin", "Site Auditors", "stock_control", "superuser"])
    catalog.state[catalog.source.script_location]["metadata_hash"] = core._metadata_hash(live)
    catalog.source.compared_settings = unreadable
    catalog.source.settings = {"mode": setting("A", options=["A", "B"])}

    core.sync_catalog(apply=True)
    assert catalog.install.settings["mode"] == setting("A", options=["A", "B"])
    # The filled value is the script's own, so a later release does not see a local change.
    catalog.source.description = "Updated source instructions"
    core.sync_catalog(apply=True)
    assert catalog.process.description == "Updated source instructions"


def test_engine_setup_keeps_charge_of_the_installs_it_supplies(fuller_script, monkeypatch):
    catalog = fuller_script
    monkeypatch.setattr(
        core, "_engine_setup_installs", lambda: {(catalog.source.script_location, catalog.install.menu_path)}
    )
    before = deepcopy(catalog.install.settings)
    core.sync_catalog(apply=True)
    assert catalog.install.settings == before
    assert "added" in catalog.process.settings


def test_recorded_hashes_ignore_settings_that_earlier_releases_missed(tmp_path):
    folder = tmp_path / "Processes" / "Stock"
    folder.mkdir(parents=True)
    script = folder / "count.py"
    source = 'MODE = "A"\nasync def start(client, user, config):\n    config.get("old", MODE, "String", "Old")\n'

    def hash_of(text):
        script.write_text(text, encoding="utf-8")
        (process,) = core.discover_processes(processes_dir=folder.parent)
        return process, core._metadata_hash(process)

    process, original = hash_of(source)
    assert process.settings["old"]["value"] == "A"
    # What releases up to 1.1.0 recorded for this script.
    recorded = {**process.to_dict(), "settings": {"old": {**process.settings["old"], "default": None, "value": None}}}
    assert original == core._metadata_hash(core.DiscoveredProcess(**recorded))
    more = '    config.get("new", default="B", type="String", description="New")\n'
    process, changed = hash_of(source + more)
    assert set(process.settings) == {"old", "new"}
    assert changed == original
