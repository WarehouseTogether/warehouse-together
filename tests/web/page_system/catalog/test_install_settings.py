"""Supplied handset installs list every setting their script reads, without that counting as a local change."""

from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from deployment.engine_setup import core

SCRIPT = "Receive/receive_delivery.py"


def setting(value, default="A"):
    return {"type": "String", "default": default, "value": value, "description": "Example"}


SCRIPT_SETTINGS = {SCRIPT: {"location": setting("A"), "added": setting("A"), "other": setting("A")}}


@pytest.fixture
def site(monkeypatch):
    """One install as an earlier release left it: only the supplied settings, and a hash of them."""
    row = {"script_location": SCRIPT, "process_key": "receive", "menu_path": "Receive", "display_name": "Receive",
           "sort_order": 1, "active": True, "category": "Inbound", "roles": [], "settings": {"location": setting("INB")}}
    install = {key: deepcopy(row[key]) for key in ("menu_path", "display_name", "sort_order", "active", "category", "settings")}
    install.update(id=1, process_id=2)
    recorded = {}

    def execute(statement, params=None):
        sql = str(statement)
        if sql.lstrip().startswith("UPDATE"):
            install.update({key: value for key, value in params.items() if key in install and key != "settings"})
            install["settings"] = json.loads(params["settings"])
        return SimpleNamespace(fetchall=lambda: [])

    monkeypatch.setattr(core, "_table_exists", lambda *args: True)
    monkeypatch.setattr(core, "_column_exists", lambda *args: True)
    monkeypatch.setattr(core, "_find_process_id", lambda *args: 2)
    monkeypatch.setattr(core, "_find_handset_install", lambda *args: deepcopy(install))
    monkeypatch.setattr(core, "_catalog_state_hash", lambda db, kind, key: recorded.get(key))
    monkeypatch.setattr(core, "_upsert_catalog_state", lambda db, kind, key, version, value: recorded.update({key: value}))
    monkeypatch.setattr(core, "_deactivate_file_catalog_installs_not_in_manifest", lambda *args: None)

    def sync(script_settings=SCRIPT_SETTINGS, apply=True):
        result = core.EngineSetupResult(apply=apply)
        db = SimpleNamespace(session=SimpleNamespace(execute=execute))
        core._sync_handset_installs(db, {"handset_process_installs": [row]}, result, apply, script_settings)
        return [action.action for action in result.actions], len(result.conflicts)

    monkeypatch.setenv("WT_CATALOG_BOOTSTRAP", "1")
    assert sync({}) == ([], 0)
    monkeypatch.delenv("WT_CATALOG_BOOTSTRAP")
    return SimpleNamespace(row=row, install=install, sync=sync)


def values(site):
    return {key: entry["value"] for key, entry in site.install["settings"].items()}


def test_missing_settings_are_added_once(site):
    assert site.sync(apply=False) == (["update_handset_install"], 0)
    assert values(site) == {"location": "INB"}
    assert site.sync() == (["update_handset_install"], 0)
    assert values(site) == {"location": "INB", "added": "A", "other": "A"}
    assert site.sync() == ([], 0)


def test_saved_values_are_kept(site):
    site.install["settings"]["location"]["value"] = "DOCK"
    assert site.sync() == (["preserve_local_handset_install", "add_handset_install_settings"], 0)
    site.install["settings"]["added"]["value"] = "MINE"
    assert site.sync() == (["preserve_local_handset_install"], 0)
    assert values(site) == {"location": "DOCK", "added": "MINE", "other": "A"}


def test_a_value_saved_in_an_added_setting_does_not_hold_back_the_supplied_setup(site):
    site.sync()
    site.install["settings"]["added"]["value"] = "MINE"
    site.row["display_name"] = "Receive a delivery"
    assert site.sync() == (["update_handset_install"], 0)
    assert site.install["display_name"] == "Receive a delivery"
    assert values(site) == {"location": "INB", "added": "MINE", "other": "A"}


def change_supplied(row):
    row["settings"]["location"] = setting("DOCK")


def supply_one_more(row):
    row["settings"]["added"] = setting("B")


def supply_one_less(row):
    del row["settings"]["location"]


@pytest.mark.parametrize("change", [change_supplied, supply_one_more, supply_one_less])
def test_an_unchanged_site_takes_later_changes_without_a_conflict(site, change):
    site.sync()
    change(site.row)
    assert site.sync()[1] == 0
    assert site.install["settings"].items() >= site.row["settings"].items()


def test_changes_on_both_sides_still_conflict(site, monkeypatch):
    site.install["settings"]["location"]["value"] = "MINE"
    site.sync()
    change_supplied(site.row)
    assert site.sync()[1] == 1
    monkeypatch.setenv("WT_KEEP_LOCAL_CHANGES", "1")
    assert site.sync() == (["keep_local_handset_install"], 0)
    assert values(site)["location"] == "MINE"


def test_a_saved_value_is_kept_when_the_setting_is_no_longer_supplied(site):
    site.install["settings"]["location"]["value"] = "MINE"
    site.sync()
    supply_one_less(site.row)
    assert site.sync()[1] == 0
    assert values(site)["location"] == "MINE"


def test_a_saved_value_is_not_replaced_when_the_setting_becomes_supplied(site):
    site.sync()
    site.install["settings"]["added"]["value"] = "MINE"
    supply_one_more(site.row)
    assert site.sync()[1] == 1
    assert values(site)["added"] == "MINE"


def test_an_unchanged_site_loses_a_setting_that_nothing_uses(site):
    site.row["settings"]["old"] = setting("X")
    site.sync()
    assert "old" in values(site)
    del site.row["settings"]["old"]
    assert site.sync()[1] == 0
    assert values(site) == {"location": "INB", "added": "A", "other": "A"}
    assert site.sync() == ([], 0)


def test_a_value_saved_in_an_added_setting_does_not_keep_an_unused_one(site):
    site.row["settings"]["old"] = setting("X")
    site.sync()
    site.install["settings"]["added"]["value"] = "MINE"
    del site.row["settings"]["old"]
    assert site.sync()[1] == 0
    assert values(site) == {"location": "INB", "added": "MINE", "other": "A"}
    assert site.sync() == ([], 0)


def test_an_unused_setting_that_the_site_changed_is_kept(site):
    site.row["settings"]["old"] = setting("X")
    site.sync()
    site.install["settings"]["old"]["value"] = "MINE"
    del site.row["settings"]["old"]
    site.sync()
    assert values(site)["old"] == "MINE"
