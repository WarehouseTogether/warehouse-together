"""Catalog convergence adopts matching pages without weakening drift protection."""

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from sqlalchemy import Boolean, Column, Integer, JSON, String, create_engine, text
from sqlalchemy.orm import Session, declarative_base

from Web.page_system.catalog import core


Base = declarative_base()


class Folder(Base):
    __tablename__ = "page_folders"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    icon = Column(String)
    weight = Column(Integer)
    parent_id = Column(Integer)


class Page(Base):
    __tablename__ = "pages"
    id = Column(Integer, primary_key=True)
    name = Column(String)
    alias = Column(String)
    type = Column(String)
    folder_id = Column(Integer)
    weight = Column(Integer)
    active = Column(Boolean)
    visible_on_menu = Column(Boolean)


class Version(Base):
    __tablename__ = "page_versions"
    id = Column(Integer, primary_key=True)
    page_id = Column(Integer)
    version = Column(String)
    data = Column(JSON)
    live_version = Column(Boolean)


class Role(Base):
    __tablename__ = "role"
    id = Column(Integer, primary_key=True)
    name = Column(String)


class Permission(Base):
    __tablename__ = "page_permissions"
    __table_args__ = {"schema": "engine"}
    page_id = Column(Integer, primary_key=True)
    role_id = Column(Integer, primary_key=True)


def config(title):
    return {"type": "Table", "title": title, "elements": {"table": {"columns": {}, "buttons": {}, "sql": ""}}}


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    engine = create_engine("sqlite://")
    with engine.connect() as connection:
        connection.connection.driver_connection.create_function("NOW", 0, lambda: "2026-10-04T00:00:00")
        connection.execute(text("ATTACH DATABASE ':memory:' AS engine"))
        Base.metadata.create_all(connection)
        connection.execute(text("""
            CREATE TABLE engine.page_catalog_state (
                page_name TEXT PRIMARY KEY, source TEXT, catalog_version TEXT,
                config_hash TEXT, applied_version_id INTEGER, applied_at TEXT
            )
        """))
        connection.commit()
        with Session(connection) as session:
            db = SimpleNamespace(session=session)
            runtime = dict(app=SimpleNamespace(app_context=nullcontext), db=db, PageFolders=Folder,
                           Pages=Page, PageVersions=Version, Role=Role, PagePermissions=Permission)
            monkeypatch.setattr(core, "_load_runtime", lambda: runtime)
            # Only PostgreSQL table discovery/DDL needs adapting; exercise the
            # normal config comparison, version, state and transaction paths.
            monkeypatch.setattr(core, "_state_table_exists", lambda db: True)
            monkeypatch.setattr(core, "_ensure_state_table", lambda db: None)
            monkeypatch.delenv("WT_CATALOG_BOOTSTRAP", raising=False)
            session.add(Folder(id=1, name="Items", icon="package", weight=99))
            session.add(Page(id=1, name="items", alias="Items", type="Table", folder_id=1,
                             weight=99, active=True, visible_on_menu=True))
            session.add(Version(id=1, page_id=1, version="Locally published", data=config("Live"), live_version=True))
            session.add(Role(id=1, name="stock_control"))
            session.add(Permission(page_id=1, role_id=1))
            session.commit()

            manifest = {
                "catalog_schema": core.CATALOG_SCHEMA_VERSION,
                "catalog_version": "next",
                "folders": [{"name": "Items", "icon": "package", "weight": 99, "pages": [{
                    "name": "items", "alias": "Items", "type": "Table", "active": True,
                    "roles": ["stock_control"], "config": "pages/items.json", "hash": core.config_hash(config("Live")),
                }]}],
            }
            path = tmp_path / "manifest.json"
            path.write_text(json.dumps(manifest))
            config_path = tmp_path / "pages" / "items.json"
            config_path.parent.mkdir()
            config_path.write_text(json.dumps(config("Live")))
            yield SimpleNamespace(db=db, path=path, config_path=config_path)
    engine.dispose()


def track(catalog, title):
    core._upsert_state(catalog.db, "items", "previous", core.config_hash(config(title)), 1)
    catalog.db.session.commit()


def update_source(catalog, title):
    desired = config(title)
    catalog.config_path.write_text(json.dumps(desired))
    manifest = json.loads(catalog.path.read_text())
    manifest["folders"][0]["pages"][0]["hash"] = core.config_hash(desired)
    catalog.path.write_text(json.dumps(manifest))


@pytest.mark.parametrize("apply", [False, True])
def test_matching_live_and_source_adopt_stale_baseline_without_new_version(catalog, apply):
    track(catalog, "Original")

    result = core.sync_catalog(catalog.path, apply=apply)

    assert not result.conflicts
    assert not result.actions
    assert catalog.db.session.query(Version).count() == 1
    assert catalog.db.session.get(Version, 1).version == "Locally published"
    state = core._load_state(catalog.db)["items"]
    assert state["config_hash"] == core.config_hash(config("Live" if apply else "Original"))
    assert state["catalog_version"] == ("next" if apply else "previous")
    assert state["applied_version_id"] == 1

    if apply:
        # The adopted baseline must allow the next source-only upgrade normally.
        update_source(catalog, "Next release")
        upgraded = core.sync_catalog(catalog.path, apply=True)
        assert not upgraded.conflicts
        assert catalog.db.session.query(Version).count() == 2
        live = catalog.db.session.query(Version).filter_by(live_version=True).one()
        assert live.data == config("Next release")


def test_divergent_live_and_source_still_conflict_and_rollback(catalog):
    track(catalog, "Original")
    update_source(catalog, "Different source change")

    preview = core.sync_catalog(catalog.path)
    assert len(preview.conflicts) == 1
    assert preview.conflicts[0]["reason"] == "both the live page and source catalog changed"
    with pytest.raises(core.CatalogConflictError):
        core.sync_catalog(catalog.path, apply=True)

    assert catalog.db.session.query(Version).count() == 1
    assert catalog.db.session.get(Version, 1).data == config("Live")
    assert core._load_state(catalog.db)["items"]["config_hash"] == core.config_hash(config("Original"))


def test_unchanged_source_preserves_local_customization(catalog):
    track(catalog, "Original")
    update_source(catalog, "Original")

    result = core.sync_catalog(catalog.path, apply=True)

    assert not result.conflicts
    assert [action.action for action in result.actions] == ["preserve_local_page"]
    assert catalog.db.session.get(Version, 1).data == config("Live")
    assert catalog.db.session.query(Version).count() == 1
    assert core._load_state(catalog.db)["items"]["config_hash"] == core.config_hash(config("Original"))


def test_unmanaged_local_customization_still_conflicts(catalog):
    update_source(catalog, "Different source change")

    preview = core.sync_catalog(catalog.path)

    assert len(preview.conflicts) == 1
    assert preview.conflicts[0]["reason"] == "unmanaged existing page differs from source catalog"
    assert catalog.db.session.get(Version, 1).data == config("Live")


@pytest.mark.parametrize("tracked", [True, False])
def test_keeping_local_changes_resolves_the_conflict_until_the_source_changes_again(catalog, monkeypatch, tracked):
    if tracked:
        track(catalog, "Original")
    update_source(catalog, "Different source change")
    monkeypatch.setenv("WT_KEEP_LOCAL_CHANGES", "1")

    assert [action.action for action in core.sync_catalog(catalog.path).actions] == ["keep_local_page"]
    core.sync_catalog(catalog.path, apply=True)

    assert catalog.db.session.query(Version).count() == 1
    assert catalog.db.session.get(Version, 1).data == config("Live")

    # Settled: an ordinary upgrade no longer stops here, and still keeps the page.
    monkeypatch.delenv("WT_KEEP_LOCAL_CHANGES")
    again = core.sync_catalog(catalog.path, apply=True)
    assert [action.action for action in again.actions] == ["preserve_local_page"]

    update_source(catalog, "Third source change")
    assert len(core.sync_catalog(catalog.path).conflicts) == 1


def test_a_new_page_opens_for_the_groups_a_site_gave_a_similar_page(catalog):
    track(catalog, "Live")
    session = catalog.db.session
    session.add_all([Role(id=2, name="wave_desk"), Role(id=3, name="superuser"), Permission(page_id=1, role_id=2)])
    session.commit()
    manifest = json.loads(catalog.path.read_text())
    items = manifest["folders"][0]["pages"][0]
    manifest["folders"][0]["pages"].append({**items, "name": "items_add", "alias": "Add Items", "roles": ["superuser"], "access_like": "items"})
    catalog.path.write_text(json.dumps(manifest))

    def groups(name):
        page = session.query(Page).filter_by(name=name).one()
        query = session.query(Role.name).join(Permission, Permission.role_id == Role.id)
        return {role for (role,) in query.filter(Permission.page_id == page.id)}

    core.sync_catalog(catalog.path, apply=True)
    assert groups("items_add") == {"superuser", "wave_desk"}
    assert groups("items") == {"stock_control", "wave_desk"}

    # Only when the page is new: what a site takes away later stays away.
    page = session.query(Page).filter_by(name="items_add").one()
    session.delete(session.get(Permission, (page.id, 2)))
    session.commit()
    core.sync_catalog(catalog.path, apply=True)
    assert groups("items_add") == {"superuser"}


def test_access_like_must_name_a_page_in_the_catalogue(catalog):
    manifest = json.loads(catalog.path.read_text())
    manifest["folders"][0]["pages"][0]["access_like"] = "nowhere"
    catalog.path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="access_like"):
        core.validate_catalog(catalog.path)
