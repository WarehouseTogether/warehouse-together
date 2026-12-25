"""Upgrades of the supplied handset processes, with the real sources, manifest and SQL.

Run with LIFECYCLE_POSTGRES_TESTS=1. Uses its own database, which it creates and drops.
"""

import json
import os
from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from deployment.engine_setup import core as engine_setup
from process_catalog import core as process_catalog

pytestmark = pytest.mark.skipif(os.getenv("LIFECYCLE_POSTGRES_TESTS") != "1", reason="requires PostgreSQL")

MANIFEST = json.loads(engine_setup.MANIFEST_PATH.read_text(encoding="utf-8"))
SUPPLIED = sorted({install["script_location"] for install in MANIFEST["handset_process_installs"]})
SOURCES = process_catalog.discover_processes()
INSTALLS = """
    SELECT i.*, i.settings::text AS settings,
           ARRAY(SELECT role_id FROM engine.roles_handset_process_installs WHERE install_id = i.id ORDER BY 1) AS roles
      FROM engine.handset_process_installs i ORDER BY i.id
"""


class Site:
    def __init__(self, session, models):
        self.session = session
        self.db = SimpleNamespace(session=session)
        self.sources = deepcopy(SOURCES)
        self.runtime = {"app": SimpleNamespace(app_context=nullcontext), "db": self.db, **models}

    def source(self, script):
        return next(process for process in self.sources if process.script_location == script)

    def sync(self):
        """Both steps, in the order the installer runs them. Returns what they did."""
        processes = process_catalog.sync_catalog(apply=True)
        setup = engine_setup.EngineSetupResult(apply=True)
        engine_setup._sync_handset_installs(self.db, MANIFEST, setup, True)
        assert not setup.conflicts
        self.session.commit()
        return [(action.action, action.target) for action in processes.actions + setup.actions]

    def descriptions(self):
        rows = self.session.execute(text("SELECT script_location, description FROM engine.handset_processes"))
        return dict(rows.all())

    def installs(self):
        return [dict(row) for row in self.session.execute(text(INSTALLS)).mappings()]

    def run(self, sql, **values):
        assert self.session.execute(text(sql), values).rowcount > 0
        self.session.commit()


@pytest.fixture(scope="module")
def database():
    from Web import models
    from Web.config import SQLALCHEMY_DATABASE_URI

    name = "handset_upgrade_test_" + uuid4().hex
    server = create_engine(SQLALCHEMY_DATABASE_URI, isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.exec_driver_sql(f"CREATE DATABASE {name}")
    engine = create_engine(server.url.set(database=name))
    used = {
        "Role": models.Role,
        "HandsetProcesses": models.HandsetProcesses,
        "HandsetProcessInstalls": models.HandsetProcessInstalls,
        "HandsetProcessInstallRoles": models.HandsetProcessInstallRoles,
    }
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE SCHEMA engine")
            tables = [model.__table__ for model in (*used.values(), models.EngineSetupCatalogState)]
            models.db.metadata.create_all(connection, tables=tables)
            connection.exec_driver_sql("ALTER TABLE engine.handset_process_installs ADD COLUMN category varchar")
        yield engine, used
    finally:
        engine.dispose()
        with server.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE {name}")
        server.dispose()


@pytest.fixture
def site(database, monkeypatch):
    """A fresh install that nobody has changed. Each test's changes are rolled back."""
    engine, models = database
    monkeypatch.delenv("WT_KEEP_LOCAL_CHANGES", raising=False)
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            site = Site(session, models)
            monkeypatch.setattr(process_catalog, "_load_runtime", lambda: site.runtime)
            monkeypatch.setattr(process_catalog, "discover_processes", lambda **_: deepcopy(site.sources))
            monkeypatch.setenv("WT_CATALOG_BOOTSTRAP", "1")
            site.sync()
            monkeypatch.delenv("WT_CATALOG_BOOTSTRAP")
            yield site
        transaction.rollback()


def test_repeating_the_sync_finds_nothing_to_do(site):
    assert site.sync() == []


@pytest.mark.parametrize("script", SUPPLIED)
def test_untouched_install_accepts_a_changed_description(site, script):
    installs = site.installs()
    for description in ("Next release", "The release after"):
        site.source(script).description = description
        assert site.sync() == [("update_process", script)]
        assert site.descriptions()[script] == description
        assert site.installs() == installs
        assert site.sync() == []


def test_untouched_install_accepts_every_kind_of_metadata_change(site):
    installs = site.installs()
    for release in ("one", "two"):
        for script in SUPPLIED:
            process = site.source(script)
            process.name += release
            process.default_menu_path = f"{release}/3. {process.name}"
            process.sort_order = 3
            process.roles = ["admin"] if release == "one" else ["admin", "superuser"]
            process.settings["screen_title"] = {"type": "String", "default": release, "value": release}
        assert site.sync() == [
            ("update_process", source.script_location) for source in SOURCES if source.script_location in SUPPLIED
        ]
        assert site.installs() == installs
        assert site.sync() == []


def test_a_group_added_by_the_site_is_kept_without_a_conflict(site):
    site.run("INSERT INTO public.role (name) VALUES ('Site Auditors')")
    site.run(
        "INSERT INTO engine.roles_handset_process_installs (install_id, role_id) "
        "SELECT i.id, r.id FROM engine.handset_process_installs i, public.role r "
        "WHERE r.name = 'Site Auditors' AND i.menu_path IN ('4. Pack/2. Move Cage', '3. Pick/1. Container Picking')"
    )
    installs = site.installs()
    for script in ("Move/move_lp.py", "Picking/Container_Picking.py"):
        site.source(script).description = "Next release"
    site.sync()
    assert site.descriptions()["Move/move_lp.py"] == "Next release"
    assert site.descriptions()["Picking/Container_Picking.py"] == "Next release"
    assert site.installs() == installs


EDITS = {
    # The menu entry that both steps wrote to.
    "shared entry": (
        "Picking/Container_Picking.py",
        "UPDATE engine.handset_process_installs SET display_name = 'Ours' WHERE menu_path = '3. Pick/1. Container Picking'",
    ),
    # One of three entries that only the engine setup wrote.
    "supplied entry": (
        "Move/move_lp.py",
        "UPDATE engine.handset_process_installs SET settings = '{\"ours\": {\"value\": 1}}' WHERE menu_path = '4. Pack/2. Move Cage'",
    ),
    "supplied entry turned off": (
        "Stock/location_count.py",
        "UPDATE engine.handset_process_installs SET active = FALSE WHERE menu_path = '8. Other/2. Inventory/2. Location Count'",
    ),
    "process": (
        "Move/move_lp.py",
        "UPDATE engine.handset_processes SET description = 'Ours' WHERE script_location = 'Move/move_lp.py'",
    ),
    "entry of a process without supplied entries": (
        "Picking/unpick_stock.py",
        "UPDATE engine.handset_process_installs SET display_name = 'Ours' WHERE menu_path = '3. Pick/Unpick Stock'",
    ),
}


@pytest.mark.parametrize("script,edit", EDITS.values(), ids=EDITS)
def test_a_local_edit_conflicts_and_can_be_kept(site, monkeypatch, script, edit):
    site.run(edit)
    descriptions, installs = site.descriptions(), site.installs()

    # Nothing new in the release: the edit stays, without a conflict.
    site.sync()
    assert (site.descriptions(), site.installs()) == (descriptions, installs)

    site.source(script).description = "Next release"
    with pytest.raises(process_catalog.CatalogConflictError) as raised:
        site.sync()
    assert [item["script_location"] for item in json.loads(str(raised.value))["conflicts"]] == [script]
    assert (site.descriptions(), site.installs()) == (descriptions, installs)

    monkeypatch.setenv("WT_KEEP_LOCAL_CHANGES", "1")
    assert ("keep_local_process", script) in site.sync()
    assert (site.descriptions(), site.installs()) == (descriptions, installs)

    # Later upgrades keep it too, and ask again only when the supplied version changes again.
    monkeypatch.delenv("WT_KEEP_LOCAL_CHANGES")
    site.sync()
    assert (site.descriptions(), site.installs()) == (descriptions, installs)
    site.source(script).description = "The release after"
    with pytest.raises(process_catalog.CatalogConflictError):
        site.sync()
