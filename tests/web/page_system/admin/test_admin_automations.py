"""Data automation admin pages: trigger list, create/edit, workbench and ordered functions."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask

from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.button_actions import resolve_button_action
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor

ROOT = Path(__file__).resolve().parents[4]
PAGES_DIR = ROOT / "Web/page_system/catalog/pages/admin"
PAGES = {
    "admin_automations": "Table",
    "admin_automation_create": "Form",
    "admin_automation": "workbench",
    "admin_automation_edit": "Form",
    "admin_automation_functions": "Table",
    "admin_automation_function_add": "Form",
    "admin_automation_function_edit": "Form",
}


def _page(name):
    return json.loads((PAGES_DIR / f"{name}.json").read_text())


def _action(name, button_id):
    config = _page(name)
    resolved = resolve_button_action(config, config["type"], button_id)
    assert resolved is not None, (name, button_id)
    return config, resolved.action


def _rest_call(monkeypatch, name, button_id, params, sql_result=None):
    """Run a page's request action with a mocked HTTP session; return (method, url, json)."""
    config, action = _action(name, button_id)
    session = MagicMock()
    session.__enter__.return_value = session
    session.request.return_value.status_code = 200
    session.request.return_value.json.return_value = {"status": "ok"}
    monkeypatch.setattr("requests.Session", lambda: session)
    app = Flask(__name__)
    app.config["INTERNAL_APPLICATION_URL"] = "http://127.0.0.1:5002"
    executor = ActionExecutor({"id": button_id, "action_rest": action["request"]},
                              config.get("form_structure", []), logger=app.logger)
    with app.test_request_context("/gui/page/x/actions/y/execute"):
        executor._execute_rest(params, sql_result)
    call = session.request.call_args
    return call.args[0], call.args[1].replace("http://127.0.0.1:5002", ""), call.kwargs["json"]


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    config = _page(name)
    valid, errors = ConfigValidator.validate_config(config, page_type)
    assert valid, errors
    assert config["type"] == page_type


def test_linked_pages_are_automation_pages():
    targets = set()
    for name in PAGES:
        targets |= set(re.findall(r'"(?:link_page|page)": "([a-z_]+)"', json.dumps(_page(name))))
    assert targets and targets <= set(PAGES)


def test_loaded_fields_name_a_column_of_their_load_sql():
    for name in PAGES:
        config = _page(name)
        sql = config.get("load_sql") or ""
        for field in config.get("form_structure", []):
            column = field.get("autoPopulateColumn")
            if column:
                assert re.search(rf"\b{column}\b", sql), (name, column)


def test_create_and_edit_send_events_as_text_from_the_sql_step(monkeypatch):
    form = {"name": "N", "table_name": "wms.t", "timing": "AFTER", "description": "", "display_weight": "1",
            "trigger_name": "", "function_parameters": "", "events": ["INSERT"]}
    prepared = {"trigger_name": "data_auto_after_wms_t_insert", "events": "INSERT", "function_parameters": "NEW.id"}
    method, url, body = _rest_call(monkeypatch, "admin_automation_create", "btn_create", form, prepared)
    assert (method, url) == ("POST", "/gui/admin/automations/triggers")
    assert body["events"] == "INSERT" and body["trigger_name"] == prepared["trigger_name"]
    assert body["function_parameters"] == "NEW.id" and body["table_name"] == "wms.t"

    method, url, body = _rest_call(monkeypatch, "admin_automation_edit", "btn_save",
                                   {**form, "trigger_id": 7, "trigger_name": "x", "function_parameters": "OLD.id"},
                                   {"events": "INSERT,DELETE"})
    assert (method, url) == ("PATCH", "/gui/admin/automations/triggers/7")
    assert body["events"] == "INSERT,DELETE" and body["trigger_name"] == "x" and body["function_parameters"] == "OLD.id"


def test_create_sql_suggests_identifier_and_parameters_like_the_old_screen():
    _, action = _action("admin_automation_create", "btn_create")
    sql = action["sql"]
    assert "'data_auto'" in sql and "[^a-z0-9_]" in sql
    assert "'OLD.id'" in sql and "'NEW.id'" in sql


@pytest.mark.parametrize("name,button,params,expected", [
    ("admin_automations", "btn_apply_automation", {"id": 3}, ("POST", "/gui/admin/automations/triggers/3/apply")),
    ("admin_automations", "btn_disable_automation", {"id": 3}, ("POST", "/gui/admin/automations/triggers/3/disable")),
    ("admin_automations", "btn_delete_automation", {"id": 3}, ("DELETE", "/gui/admin/automations/triggers/3")),
    ("admin_automation_edit", "btn_apply", {"trigger_id": 3}, ("POST", "/gui/admin/automations/triggers/3/apply")),
    ("admin_automation_edit", "btn_disable", {"trigger_id": 3}, ("POST", "/gui/admin/automations/triggers/3/disable")),
    ("admin_automation_functions", "btn_activate_function", {"id": 5}, ("POST", "/gui/admin/automations/functions/5/toggle")),
    ("admin_automation_functions", "btn_deactivate_function", {"id": 5}, ("POST", "/gui/admin/automations/functions/5/toggle")),
    ("admin_automation_functions", "btn_delete_function", {"id": 5}, ("DELETE", "/gui/admin/automations/functions/5")),
])
def test_trigger_changes_go_through_the_existing_endpoints(monkeypatch, name, button, params, expected):
    method, url, _ = _rest_call(monkeypatch, name, button, params)
    assert (method, url) == expected


def test_function_forms_post_and_patch_all_fields(monkeypatch):
    form = {"name": "N", "function_name": "fn", "description": "d", "sql": "CREATE ...", "active": True, "library": False}
    method, url, body = _rest_call(monkeypatch, "admin_automation_function_add", "btn_add_function", {**form, "trigger_id": 2})
    assert (method, url) == ("POST", "/gui/admin/automations/triggers/2/functions") and body == form
    method, url, body = _rest_call(monkeypatch, "admin_automation_function_edit", "btn_save_function", {**form, "function_id": 9})
    assert (method, url) == ("PATCH", "/gui/admin/automations/functions/9") and body == form


def test_destructive_actions_confirm_and_state_buttons_are_guarded():
    assert _action("admin_automations", "btn_delete_automation")[1]["confirm"]
    assert _action("admin_automation_functions", "btn_delete_function")[1]["confirm"]
    buttons = _page("admin_automations")["elements"]["table"]["buttons"]
    assert buttons["btn_apply_automation"]["disabled_when"]["value"] is True
    assert buttons["btn_disable_automation"]["disabled_when"]["value"] is False


def test_operations_are_registered():
    from Web.page_system.admin_operations import admin_operations

    assert "automations.move_function" in admin_operations()


class _Functions:
    def __init__(self, rows):
        self.rows = rows

    def filter_by(self, **kwargs):
        return SimpleNamespace(all=lambda: [r for r in self.rows if r.trigger_id == kwargs["trigger_id"]])


@pytest.fixture
def functions(monkeypatch):
    from Web.page_system.admin_operations import automations as ops

    rows = [SimpleNamespace(id=i, trigger_id=1, display_sequence=seq) for i, seq in ((10, 0), (11, 0), (12, None), (13, 0))]
    rows.append(SimpleNamespace(id=99, trigger_id=2, display_sequence=0))
    fake_db = MagicMock()
    fake_db.session.get.side_effect = lambda model, fid: next((r for r in rows if r.id == fid), None)
    monkeypatch.setattr(ops, "db", fake_db)
    monkeypatch.setattr(ops, "AutomationFunctions", SimpleNamespace(query=_Functions(rows)))
    calls = []
    import Web.admin.automations.main as main
    monkeypatch.setattr(main, "reorder_trigger_functions", lambda tid, ids: calls.append((tid, list(ids))))
    return ops, calls, fake_db


def test_move_function_swaps_with_neighbour_in_table_order(functions):
    ops, calls, fake_db = functions
    # Table order: sequence, nulls last, then id -> 10, 11, 13, 12
    assert ops.move_function({"function_id": "13", "direction": "-1"}, "t")["ordered_ids"] == [10, 13, 11, 12]
    assert calls[-1] == (1, [10, 13, 11, 12])
    ops.move_function({"function_id": 10, "direction": 1}, "t")
    assert calls[-1] == (1, [11, 10, 13, 12])
    assert fake_db.session.commit.call_count == 2


@pytest.mark.parametrize("params,message", [
    ({"function_id": 10, "direction": -1}, "already first"),
    ({"function_id": 12, "direction": 1}, "already last"),
    ({"function_id": 10, "direction": 2}, "Direction must be"),
    ({"function_id": 404, "direction": 1}, "no longer exists"),
    ({"direction": 1}, "Function is required"),
])
def test_move_function_errors(functions, params, message):
    ops, calls, _ = functions
    with pytest.raises(ValueError, match=message):
        ops.move_function(params, "t")
    assert not calls


def test_reorder_helper_numbers_only_this_triggers_functions(monkeypatch):
    import Web.admin.automations.main as main

    rows = {1: SimpleNamespace(display_sequence=0), 2: SimpleNamespace(display_sequence=0)}
    query = MagicMock()
    query.filter_by.side_effect = lambda id, trigger_id: SimpleNamespace(first=lambda: rows.get(id) if trigger_id == 5 else None)
    monkeypatch.setattr(main, "AutomationFunctions", SimpleNamespace(query=query))
    assert main.reorder_trigger_functions(5, [2, "x", 3, 1]) == 2
    assert rows[2].display_sequence == 1 and rows[1].display_sequence == 2
