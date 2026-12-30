"""Upgrading the Location Count app that release 1.1.0 supplied."""

import copy
import json
from types import SimpleNamespace

import pytest

from deployment.engine_setup import core as engine_catalog

# Recorded by a new 1.1.0 installation.
HASH_1_1_0 = "sha256:49c942947debe2e15060188eeecb1977a1d53b5d7825630d824dbc848062cf92"


def supplied_install():
    installs = engine_catalog._load_manifest()["handset_process_installs"]
    (install,) = [row for row in installs if row["script_location"] == "Stock/location_count.py"]
    return install


def install_1_1_0():
    install = copy.deepcopy(supplied_install())
    settings = install["settings"]
    for key in ("count_mode", "work_mode", "task_subtype"):
        del settings[key]
    settings["reason_code"]["description"] = "Reason code to use when posting count variances."
    settings["post_adjustments"] = {
        "category": "Posting",
        "default": False,
        "description": "Post all non-zero variances when the location count is submitted.",
        "sort_order": 30,
        "type": "Boolean",
        "value": True,
    }
    settings["reconciliation_mode"] = {
        "category": "Posting",
        "default": "SUSPEND",
        "description": "Reconciliation mode to use when posting count variances.",
        "options": ["DIRECT", "SUSPEND"],
        "sort_order": 50,
        "type": "String",
        "value": "SUSPEND",
    }
    return install


@pytest.fixture
def upgrade(monkeypatch):
    """Sync the supplied app over a live one, and return the result with the settings it wrote."""
    monkeypatch.delenv("WT_CATALOG_BOOTSTRAP", raising=False)
    monkeypatch.delenv("WT_KEEP_LOCAL_CHANGES", raising=False)

    def run(live):
        written = []

        def execute(statement, params=None):
            sql = str(statement)
            if "UPDATE" in sql and "handset_process_installs" in sql:
                written.append(json.loads(params["settings"]))
            return SimpleNamespace(fetchall=lambda: [(role,) for role in live["roles"]])

        monkeypatch.setattr(engine_catalog, "_table_exists", lambda *args: True)
        monkeypatch.setattr(engine_catalog, "_column_exists", lambda *args: True)
        monkeypatch.setattr(engine_catalog, "_find_process_id", lambda *args: 20)
        monkeypatch.setattr(engine_catalog, "_find_handset_install", lambda *args: {"id": 10, "process_id": 20, **live})
        monkeypatch.setattr(engine_catalog, "_catalog_state_hash", lambda *args: HASH_1_1_0)
        monkeypatch.setattr(engine_catalog, "_upsert_catalog_state", lambda *args: None)
        monkeypatch.setattr(engine_catalog, "_deactivate_file_catalog_installs_not_in_manifest", lambda *args: None)
        result = engine_catalog.EngineSetupResult(apply=True)
        manifest = {"catalog_version": "next", "handset_process_installs": [supplied_install()]}
        engine_catalog._sync_handset_installs(SimpleNamespace(session=SimpleNamespace(execute=execute)), manifest, result, True)
        return result, written

    return run


def test_untouched_app_gets_the_new_settings_without_a_conflict(upgrade):
    result, written = upgrade(install_1_1_0())

    assert not result.conflicts
    assert [action.action for action in result.actions] == ["update_handset_install"]
    assert written == [supplied_install()["settings"]]


@pytest.mark.parametrize("keep", [False, True])
def test_changed_app_is_never_overwritten(upgrade, monkeypatch, keep):
    if keep:
        monkeypatch.setenv("WT_KEEP_LOCAL_CHANGES", "1")
    live = install_1_1_0()
    live["settings"]["count_mode"] = {**supplied_install()["settings"]["count_mode"], "value": "COUNT"}

    result, written = upgrade(live)

    assert len(result.conflicts) == (0 if keep else 1)
    assert not [settings for settings in written if settings["count_mode"]["value"] != "COUNT"]
