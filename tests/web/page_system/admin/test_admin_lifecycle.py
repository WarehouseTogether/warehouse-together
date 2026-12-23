"""Lifecycle admin pages: JSON config editor, signals, diagnose and recalculate."""

import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.button_actions import resolve_button_action

ROOT = Path(__file__).resolve().parents[4]
PAGES_DIR = ROOT / "Web/page_system/catalog/pages/admin"
PAGES = {
    "admin_lifecycle": "Form",
    "admin_lifecycle_signals": "Table",
    "admin_lifecycle_diagnose": "Form",
    "admin_lifecycle_diagnosis": "Table",
}


def _page(name):
    return json.loads((PAGES_DIR / f"{name}.json").read_text())


def _action(name, button_id):
    config = _page(name)
    resolved = resolve_button_action(config, config["type"], button_id)
    assert resolved is not None, (name, button_id)
    return resolved.action


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    config = _page(name)
    valid, errors = ConfigValidator.validate_config(config, page_type)
    assert valid, errors


def test_linked_pages_and_operations_exist():
    from Web.page_system.admin_operations import admin_operations

    registry = admin_operations()
    for name in PAGES:
        text = json.dumps(_page(name))
        assert set(re.findall(r'"page": "([a-z_]+)"', text)) <= set(PAGES)
        for operation in re.findall(r'"operation": "([a-z_.]+)"', text):
            assert operation in registry, (name, operation)


def test_config_field_is_json_code_and_recomputes_confirm():
    field = next(f for f in _page("admin_lifecycle")["form_structure"] if f.get("name") == "config_json")
    assert field["type"] == "code" and field["language"] == "json"
    assert _action("admin_lifecycle", "btn_recompute_all")["confirm"]
    assert _action("admin_lifecycle", "btn_reset")["confirm"]
    assert _action("admin_lifecycle_diagnosis", "btn_recalculate")["confirm"]
    assert _action("admin_lifecycle", "btn_load_defaults")["on_success"]["message_mode"] == "dialog"


from Web.page_system.admin_operations import lifecycle as ops  # noqa: E402

CONFIG = {"wave": {"terminal_statuses": [], "rules": [{"status": "NEW", "when": {}}]},
          "order": {"terminal_statuses": [], "rules": [{"status": "NEW", "when": {}}]}}


@pytest.mark.parametrize("text,message", [
    ("", "Enter the lifecycle config"),
    ("{bad", "Invalid JSON"),
    ("[1]", "must be a JSON object"),
])
def test_config_text_errors(text, message):
    with pytest.raises(ValueError, match=message):
        ops.save_config({"config_json": text}, "t")


def test_validate_and_save_use_the_engine(monkeypatch):
    import Web.engine.lifecycle as engine

    saved = []
    monkeypatch.setattr(engine, "set_lifecycle_config", lambda cfg: saved.append(cfg) or cfg)
    assert json.loads(ops.validate_config({"config_json": json.dumps(CONFIG)}, "t")["config_json"]) == CONFIG
    ops.save_config({"config_json": json.dumps(CONFIG)}, "t")
    assert saved == [CONFIG]
    bad = {**CONFIG, "wave": {"rules": [{"status": "X", "when": {"nope": True}}]}}
    with pytest.raises(ValueError, match="unknown signal 'nope'"):
        ops.validate_config({"config_json": json.dumps(bad)}, "t")


def test_default_config_and_signals():
    from Web.engine.lifecycle import DEFAULT_LIFECYCLE_CONFIG
    from Web.engine.lifecycle.config import ORDER_SIGNAL_NAMES, WAVE_SIGNAL_NAMES

    assert json.loads(ops.default_config({}, "t")["config_json"]) == DEFAULT_LIFECYCLE_CONFIG
    rows = ops.signals({}, "t")
    assert [r["signal"] for r in rows] == list(WAVE_SIGNAL_NAMES) + list(ORDER_SIGNAL_NAMES)
    assert {r["kind"] for r in rows} == {"Wave", "Order"}


def test_recompute_all_commits(monkeypatch):
    import Web.engine.lifecycle as engine

    fake_db = MagicMock()
    monkeypatch.setattr(ops, "db", fake_db)
    monkeypatch.setattr(engine, "recompute_all", lambda: {"waves_processed": 2, "orders_processed": 3})
    assert ops.recompute_all({}, "t") == {"waves_processed": 2, "orders_processed": 3}
    fake_db.session.commit.assert_called_once()


DIAGNOSIS = {"wave_id": 5, "current_status": "READY", "computed_status": "RELEASED", "is_terminal": False,
             "released_at": "2026-12-01T10:00:00", "cancelled_at": None,
             "signals": {"released": True, "cancelled": False},
             "matched_rules": [{"status": "CREATED", "when": {}}, {"status": "RELEASED", "when": {"released": True}}]}


@pytest.fixture
def engine(monkeypatch):
    import Web.engine.lifecycle as engine

    state = {"wave": dict(DIAGNOSIS), "order": None, "recomputed": []}
    monkeypatch.setattr(engine, "diagnose_wave", lambda wid: state["wave"] if wid == 5 else None)
    monkeypatch.setattr(engine, "diagnose_order", lambda oid: state["order"])
    monkeypatch.setattr(engine, "recompute_wave_status", lambda wid: state["recomputed"].append(wid) or "RELEASED")
    monkeypatch.setattr(ops, "db", MagicMock())
    return state


@pytest.mark.parametrize("params,message", [
    ({"kind": "wave", "wave_id": ""}, "Enter an ID"),
    ({"kind": "wave", "wave_id": "x1"}, "Wave id must be numeric"),
    ({"kind": "wave", "wave_id": "6"}, "Wave not found"),
    ({"kind": "order", "order_id": "ORD-1"}, "Order not found"),
    ({"kind": "pallet", "record_id": "1"}, "Choose Wave or Order"),
])
def test_diagnose_errors(engine, params, message):
    with pytest.raises(ValueError, match=message):
        ops.diagnose(params, "t")


def test_diagnose_returns_navigation_params(engine):
    assert ops.diagnose({"kind": "wave", "wave_id": " 5 "}, "t") == {"kind": "wave", "record_id": "5", "is_terminal": "false"}


def test_diagnosis_rows_show_what_the_old_screen_showed(engine):
    rows = ops.diagnosis({"kind": "wave", "record_id": "5"}, "t")
    table = [(r["section"], r["item"], r["value"]) for r in rows]
    assert table[:4] == [("Summary", "Current status", "READY"), ("Summary", "Computed status", "RELEASED"),
                         ("Summary", "Terminal (sticky)", "No"), ("Summary", "Released at", "2026-12-01T10:00:00")]
    assert ("Signals", "released", "true") in table and ("Signals", "cancelled", "false") in table
    rules = [row for row in table if row[0].startswith("Matched rules")]
    assert rules == [(rules[0][0], "1. CREATED", "(always)"), (rules[0][0], "2. RELEASED", '{"released": true}')]
    assert [r["position"] for r in rows] == list(range(1, len(rows) + 1))
    engine["wave"]["matched_rules"] = []
    assert ops.diagnosis({"kind": "wave", "record_id": "5"}, "t")[-1]["item"] == "No rules matched"


def test_recalculate_runs_for_active_records_only(engine):
    assert ops.recalculate({"kind": "wave", "record_id": "5"}, "t") == {"id": 5, "status": "RELEASED"}
    assert engine["recomputed"] == [5]
    engine["wave"]["is_terminal"] = True
    with pytest.raises(ValueError, match="terminal"):
        ops.recalculate({"kind": "wave", "record_id": "5"}, "t")
    assert engine["recomputed"] == [5]
