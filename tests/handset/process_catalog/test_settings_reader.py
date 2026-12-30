"""Every way a script can declare a setting is read the same way for installs and refreshes."""

import ast

import pytest

from process_catalog.core import PROCESSES_DIR, discover_processes
from process_catalog.settings_reader import read_settings
from Web.api.handset import _normalize_settings_blob, discover_scripts


def read(source):
    return read_settings(ast.parse(source))


EXPECTED = {"type": "String", "description": "What to do", "default": "HOLD", "value": "HOLD"}


@pytest.mark.parametrize(
    "call",
    [
        'config.get("action", default="HOLD", type="String", description="What to do")',
        'config.get(setting_key="action", default="HOLD", type="String", description="What to do")',
        'config.get("action", "HOLD", type="String", description="What to do")',
        'config.get("action", "HOLD", "String", "What to do")',
        # The order that SettingsManager.get itself takes.
        'config.get("action", "HOLD", "What to do", "String")',
        '_config_get(config, "action", "HOLD", "String", "What to do")',
        '_config_get(config, "action", default="HOLD", setting_type="String", description="What to do")',
        'config.get("action", default=HOLD, type=TEXT, description="What " + REST)',
        'config.get(ACTION, default=HOLD, type="String", description=("What " "to do"))',
    ],
)
def test_reads_each_way_of_writing_a_setting(call):
    constants = 'HOLD = "HOLD"\nTEXT: str = "String"\nREST = "to do"\nACTION = "action"\n'
    assert read(f"{constants}async def start(client, user, config):\n    x = str(await {call})\n") == {"action": EXPECTED}


@pytest.mark.parametrize(
    "extra",
    [
        '["HOLD", ASK], "Orders", 20',
        'options=["HOLD", ASK], category="Orders", sort_order=20',
        'options=("HOLD", ASK), category=GROUP, order=20',
        "options=CHOICES, category=GROUP, order=20",
        "options=[HOLD] + [ASK], category=GROUP, order=20",
    ],
)
@pytest.mark.parametrize("start", ["config.get(", "_config_get(config, "])
def test_reads_choices_group_and_order(start, extra):
    constants = 'HOLD = "HOLD"\nASK = "ASK"\nCHOICES = [HOLD, ASK]\nGROUP = "Orders"\n'
    found = read(f'{constants}{start}"action", "HOLD", "String", "What to do", {extra})')
    assert found == {"action": {**EXPECTED, "options": ["HOLD", "ASK"], "category": "Orders", "sort_order": 20}}


def test_text_can_start_without_a_value():
    found = read('config.get("From", default=None, type="String", description="Fixed location")')
    assert found["From"]["value"] is None


@pytest.mark.parametrize(
    "source",
    [
        # Storing a guess would replace the default that the script works out when it runs.
        'config.get("a", default=mode, type="String", description="Worked out when it runs")',
        'config.get("a", type="String", description="No default")',
        'config.get("a", default=None, type="Integer", description="Would be stored as 0")',
        'config.get("a", default=1, type="Integer")',
        "config.get(key, **kwargs)",
        "config.get(*values)",
        'config.get("options")',
        'other.get("a", default=1, type="Integer", description="Not a setting")',
        '_config_get(other, "a", 1, "Integer", "Not a setting")',
    ],
)
def test_leaves_out_what_it_cannot_know(source):
    assert read(source) == {}


def test_unknown_choices_do_not_hide_the_setting():
    found = read('config.get("action", default="HOLD", type="String", description="What to do", options=load())')
    assert found == {"action": EXPECTED}


def test_new_installs_start_with_the_settings_a_refresh_gives():
    refreshed = {script["script_location"]: script["settings_definition"] for script in discover_scripts()}
    processes = {process.script_location: process.settings for process in discover_processes()}
    assert processes == {location: refreshed[location] for location in processes}
    assert set(processes["Receive/receive_delivery.py"]) >= {"capture_lpn", "default_receiving_location"}
    assert processes["Picking/unpick_stock.py"]["order_line_action"]["options"] == [
        "HOLD", "REALLOCATE", "CANCEL", "ASK",
    ]
    override = processes["Move/move_lp.py"]["directed_override_behavior"]
    assert override["value"] == "allow_override_with_warning"
    assert len(override["options"]) == 3
    # Reading settings through the API stores them in its own form. That must not look like a local change.
    for location, settings in processes.items():
        assert _normalize_settings_blob(settings) == settings, location


def test_every_supplied_setting_is_found():
    # Its default is another setting, so it is only known when the script runs.
    worked_out = {("Stock/location_count.py", "task_subtype")}
    missed = set()
    for process in discover_processes():
        tree = ast.parse((PROCESSES_DIR / process.script_location).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", None))
            owner = getattr(getattr(node.func, "value", None), "id", None)
            args = node.args[1:] if name == "_config_get" else node.args
            if name != "_config_get" and (name, owner) != ("get", "config"):
                continue
            declares = len(args) + len(node.keywords) >= 4
            if declares and isinstance(args[0], ast.Constant) and args[0].value not in process.settings:
                missed.add((process.script_location, args[0].value))
    assert missed == worked_out
