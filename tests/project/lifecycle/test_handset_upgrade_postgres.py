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
CREATED = sorted({source.script_location for source in SOURCES if not source.is_library} - set(SUPPLIED))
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
        self.manifest = deepcopy(MANIFEST)
        self.runtime = {"app": SimpleNamespace(app_context=nullcontext), "db": self.db, **models}

    def source(self, script):
        return next(process for process in self.sources if process.script_location == script)

    def sync(self, conflicts=()):
        """Both steps, in the order the installer runs them. Returns what they did."""
        processes = process_catalog.sync_catalog(apply=True)
        setup = engine_setup.EngineSetupResult(apply=True)
        engine_setup._sync_handset_installs(self.db, self.manifest, setup, True)
        assert [conflict["item"] for conflict in setup.conflicts] == list(conflicts)
        if conflicts:
            self.session.rollback()  # As sync_engine_setup does.
            return []
        self.session.commit()
        return [(action.action, action.target) for action in processes.actions + setup.actions]

    def first_install(self):
        with pytest.MonkeyPatch.context() as environment:
            environment.setenv("WT_CATALOG_BOOTSTRAP", "1")
            self.sync()

    def grant(self, group, menu_path):
        self.session.execute(
            text(
                "INSERT INTO public.role (name) SELECT :g WHERE NOT EXISTS (SELECT 1 FROM public.role WHERE name = :g)"
            ),
            {"g": group},
        )
        self.run(
            "INSERT INTO engine.roles_handset_process_installs (install_id, role_id) SELECT i.id, r.id "
            "FROM engine.handset_process_installs i, public.role r WHERE r.name = :g AND i.menu_path = :path",
            g=group,
            path=menu_path,
        )

    def install(self, menu_path):
        return next(install for install in self.installs() if install["menu_path"] == menu_path)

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
def empty_site(database, monkeypatch):
    """Before the first install. Each test's changes are rolled back."""
    engine, models = database
    monkeypatch.delenv("WT_KEEP_LOCAL_CHANGES", raising=False)
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            site = Site(session, models)
            monkeypatch.setattr(process_catalog, "_load_runtime", lambda: site.runtime)
            monkeypatch.setattr(process_catalog, "discover_processes", lambda **_: deepcopy(site.sources))
            monkeypatch.delenv("WT_CATALOG_BOOTSTRAP", raising=False)
            yield site
        transaction.rollback()


@pytest.fixture
def site(empty_site):
    """A fresh install that nobody has changed."""
    empty_site.first_install()
    return empty_site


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


@pytest.mark.parametrize(
    "script,menu_path",
    [
        ("Stock/stock_enquiry.py", "8. Other/2. Inventory/3. Stock Enquiry"),  # created from the source file
        ("Picking/Container_Picking.py", "3. Pick/1. Container Picking"),  # created, then supplied
        ("Move/move_lp.py", "4. Pack/2. Move Cage"),  # supplied
    ],
)
def test_groups_added_by_the_site_are_kept_without_a_conflict(site, script, menu_path):
    for group in ("Site Auditors", "agency"):
        site.grant(group, menu_path)
        installs = site.installs()
        site.source(script).description = f"Release after {group}"
        site.sync()
        assert site.descriptions()[script] == f"Release after {group}"
        assert site.installs() == installs

    # Taking the access away again is the site's choice too.
    site.run(
        "DELETE FROM engine.roles_handset_process_installs WHERE role_id = "
        "(SELECT id FROM public.role WHERE name = 'agency')"
    )
    installs = site.installs()
    site.source(script).description = "Last release"
    site.sync()
    assert site.descriptions()[script] == "Last release"
    assert site.installs() == installs


def test_a_group_does_not_turn_an_older_edit_into_a_conflict(site):
    menu_path = "8. Other/2. Inventory/3. Stock Enquiry"
    site.run("UPDATE engine.handset_process_installs SET display_name = 'Ours' WHERE menu_path = :path", path=menu_path)
    site.grant("Site Auditors", menu_path)
    installs = site.installs()
    assert site.sync() == [("preserve_local_process", "Stock/stock_enquiry.py")]
    assert site.installs() == installs


@pytest.mark.parametrize("script", CREATED)
def test_untouched_install_accepts_changed_setting_defaults(site, script):
    def setting(value):
        return {"type": "String", "default": value, "value": value, "description": "Test"}

    process = site.source(script)
    for settings in (
        {"kept": setting("one"), "dropped": setting("one")},
        {"kept": setting("two")},
        {"kept": setting("three")},
    ):
        process.settings = settings
        site.sync()
        assert json.loads(site.install(process.default_menu_path)["settings"]) == settings
        process.description += " again"
        assert site.sync() == [("update_process", script)]
        assert site.sync() == []


def test_a_value_set_by_the_site_is_kept_when_the_default_changes(site, monkeypatch):
    script = "Stock/stock_enquiry.py"
    process = site.source(script)
    process.settings = {"limit": {"type": "Integer", "default": 1, "value": 1}}
    site.sync()
    site.run(
        "UPDATE engine.handset_process_installs SET settings = "
        "jsonb_set(settings::jsonb, '{limit,value}', '7')::json WHERE menu_path = :path",
        path=process.default_menu_path,
    )
    installs = site.installs()
    process.settings = {"limit": {"type": "Integer", "default": 2, "value": 2}}
    with pytest.raises(process_catalog.CatalogConflictError):
        site.sync()
    monkeypatch.setenv("WT_KEEP_LOCAL_CHANGES", "1")
    site.sync()
    assert site.installs() == installs


NEW_SCRIPT = "Picking/Container_Picking.py"
NEW_PATH = "3. Pick/1. Container Picking"


@pytest.fixture
def site_before_new_process(empty_site):
    """An earlier release, without a process that is later supplied at its own default menu path."""
    site = empty_site
    later = SimpleNamespace(source=site.source(NEW_SCRIPT), manifest=site.manifest)
    assert later.source.default_menu_path == NEW_PATH
    site.sources.remove(later.source)
    site.manifest = {
        **MANIFEST,
        "handset_process_installs": [
            install for install in MANIFEST["handset_process_installs"] if install["script_location"] != NEW_SCRIPT
        ],
    }
    site.first_install()
    return site, later


@pytest.mark.parametrize("entry_comes_later", [False, True], ids=["same release", "a later release"])
def test_a_new_process_can_be_supplied_at_its_own_menu_path(site_before_new_process, entry_comes_later):
    site, later = site_before_new_process
    site.sources.append(later.source)
    if entry_comes_later:
        site.sync()
    site.manifest = later.manifest
    site.sync()

    supplied = next(i for i in MANIFEST["handset_process_installs"] if i["menu_path"] == NEW_PATH)
    install = site.install(NEW_PATH)
    assert install["display_name"] == supplied["display_name"]
    assert json.loads(install["settings"]) == supplied["settings"]
    assert site.sync() == []
    for description in ("Next release", "The release after"):
        later.source.description = description
        assert site.sync() == [("update_process", NEW_SCRIPT)]


def test_an_edited_entry_is_not_taken_over(site_before_new_process, monkeypatch):
    site, later = site_before_new_process
    site.sources.append(later.source)
    site.sync()
    site.run("UPDATE engine.handset_process_installs SET display_name = 'Ours' WHERE menu_path = :path", path=NEW_PATH)
    installs = site.installs()
    site.manifest = later.manifest
    site.sync(conflicts=[f"picking.container_picking::{NEW_PATH}"])
    assert site.installs() == installs
    monkeypatch.setenv("WT_KEEP_LOCAL_CHANGES", "1")
    site.sync()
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
