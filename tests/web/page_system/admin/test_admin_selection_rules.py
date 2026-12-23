"""Selection rule admin pages: allocation search rules and directed move rules."""

import json
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from flask import Flask

from Web.page_system.admin_operations import admin_operations
from Web.page_system.admin_operations import selection_rules as ops
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.button_actions import (
    render_message_template,
    resolve_button_action,
    resolve_input_mapping_values,
)
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor

ROOT = Path(__file__).resolve().parents[4]
PAGES_DIR = ROOT / "Web/page_system/catalog/pages/admin"
PAGES = {
    "admin_allocation_search_rules": "Table",
    "admin_allocation_search_rule_create": "Form",
    "admin_allocation_search_rule_edit": "Form",
    "admin_allocation_search_rule_preview": "Table",
    "admin_directed_move_rules": "Table",
    "admin_directed_move_rule_create": "Form",
    "admin_directed_move_rule_edit": "Form",
}
ASR_URL = "http://127.0.0.1:5002/api/engine/allocation-search-rules"
DM_URL = "http://127.0.0.1:5002/api/engine/directed-move/rules"


def _page(name):
    return json.loads((PAGES_DIR / f"{name}.json").read_text())


def _field(name, field_name):
    return next(f for f in _page(name)["form_structure"] if f.get("name") == field_name)


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    config = _page(name)
    valid, errors = ConfigValidator.validate_config(config, page_type)
    assert valid, errors
    assert config["type"] == page_type


def test_links_stay_within_the_selection_rule_pages():
    targets = set()
    for name in PAGES:
        targets |= set(re.findall(r'"(?:link_page|page)": "([a-z_]+)"', json.dumps(_page(name))))
    assert targets == set(PAGES) - {"admin_allocation_search_rules", "admin_directed_move_rules"}


def test_every_operation_named_by_the_pages_is_registered():
    names = set()
    for name in PAGES:
        names |= set(re.findall(r'"operation": "([a-z_.]+)"', json.dumps(_page(name))))
    assert names == set(ops.OPERATIONS)
    assert set(ops.OPERATIONS) <= set(admin_operations())


def test_fragment_registers_every_page_for_admins():
    fragment = Path("/private/tmp/claude-501/s/591579872994/scratchpad/admin-migration/fragments/selection_rules.json")
    if not fragment.exists():
        pytest.skip("fragment merged into the manifest")
    pages = {p["name"]: p for p in json.loads(fragment.read_text())["pages"]}
    assert {n: p["type"] for n, p in pages.items()} == PAGES
    assert all(p["roles"] == ["admin"] and p["config"] == f"pages/admin/{n}.json" for n, p in pages.items())


def test_loaded_fields_name_a_column_of_their_load_sql():
    for name in ("admin_allocation_search_rule_edit", "admin_directed_move_rule_edit"):
        config = _page(name)
        for field in config["form_structure"]:
            column = field.get("autoPopulateColumn")
            if column:
                assert re.search(rf"(\bAS {column}\b|\br\.{column}\b)", config["load_sql"]), (name, column)


@pytest.mark.parametrize("name", ["admin_allocation_search_rule_create", "admin_allocation_search_rule_edit",
                                  "admin_directed_move_rule_create", "admin_directed_move_rule_edit"])
def test_sql_is_a_required_sql_code_field_and_timeout_is_bounded(name):
    sql = _field(name, "sql_query")
    assert (sql["type"], sql["language"], sql["required"]) == ("code", "sql", True)
    timeout = _field(name, "timeout_ms")
    assert (timeout["min"], timeout["max"], timeout["required"]) == (100, 10000, True)


def test_test_and_preview_inputs_never_block_saving():
    # Form validation covers every field on any button, so these stay optional;
    # the operation / endpoint reports missing values instead.
    for name, field in (("admin_allocation_search_rule_edit", "allocation_queue_id"),
                        ("admin_directed_move_rule_edit", "test_container_id"),
                        ("admin_directed_move_rule_edit", "test_inventory_id")):
        assert not _field(name, field).get("required") and "required_when" not in _field(name, field)


def _rest_call(monkeypatch, name, button_id, params, response=None, sql_result=None):
    config = _page(name)
    resolved = resolve_button_action(config, config["type"], button_id)
    session = MagicMock()
    session.__enter__.return_value = session
    session.request.return_value.status_code = 200
    session.request.return_value.json.return_value = response or {"data": {"code": "R1"}}
    monkeypatch.setattr("requests.Session", lambda: session)
    app = Flask(__name__)
    app.config["INTERNAL_APPLICATION_URL"] = "http://127.0.0.1:5002"
    executor = ActionExecutor({"id": button_id, "action_rest": resolved.action["request"]},
                              config.get("form_structure", []), logger=app.logger)
    with app.test_request_context("/gui/page/x/actions/y/execute"):
        result = executor._execute_rest(params, sql_result)
    call = session.request.call_args
    return resolved, (call.args[0], call.args[1], call.kwargs["json"]), result


@pytest.mark.parametrize("name,url,kind", [
    ("admin_allocation_search_rule_create", ASR_URL, "usage_type"),
    ("admin_directed_move_rule_create", DM_URL, "subject_type"),
])
def test_create_posts_to_the_endpoint_and_opens_the_editor(monkeypatch, name, url, kind):
    form = {"code": "R1", "description": "d", kind: "x", "sql_query": "SELECT 1", "is_active": True,
            "timeout_ms": 1500}
    resolved, call, result = _rest_call(monkeypatch, name, "btn_create", form)
    assert call == ("POST", url, form)
    navigate = resolved.action["on_success"]["navigate"]
    assert navigate["page"].endswith("_edit") and navigate["open_mode"] == "direct"
    params = resolve_input_mapping_values(navigate["params"], url_params={}, form_data=form, selected_row={},
                                          selected_rows=[], action_result=result)
    assert params == {"code": "R1"}


@pytest.mark.parametrize("name,url,kind", [
    ("admin_allocation_search_rule_edit", ASR_URL, "usage_type"),
    ("admin_directed_move_rule_edit", DM_URL, "subject_type"),
])
def test_edit_patches_the_rule_and_never_renames_it(monkeypatch, name, url, kind):
    form = {"code": "R 1", "description": "d", kind: "x", "sql_query": "SELECT 1", "is_active": False,
            "timeout_ms": 900, "saved_active": True}
    _, call, _ = _rest_call(monkeypatch, name, "btn_save", form)
    assert call == ("PATCH", f"{url}/R%201",
                    {"description": "d", kind: "x", "sql_query": "SELECT 1", "is_active": False, "timeout_ms": 900})
    assert _field(name, "code")["readOnly"] is True


@pytest.mark.parametrize("name,button_id,url", [
    ("admin_allocation_search_rule_edit", "btn_deactivate", ASR_URL),
    ("admin_directed_move_rule_edit", "btn_deactivate", DM_URL),
    ("admin_allocation_search_rules", "btn_deactivate_rule", ASR_URL),
    ("admin_directed_move_rules", "btn_deactivate_rule", DM_URL),
])
def test_deactivate_confirms_and_deletes(monkeypatch, name, button_id, url):
    resolved, call, _ = _rest_call(monkeypatch, name, button_id, {"code": "R1"})
    assert call[:2] == ("DELETE", f"{url}/R1")
    assert resolved.action["confirm"].startswith("Are you sure you want to deactivate")
    condition = resolved.button["disabled_when"]
    assert condition["field"] in ("is_active", "saved_active") and condition["value"] in (False, True)


def test_preview_button_runs_the_operation_then_opens_results_in_a_modal():
    resolved = resolve_button_action(_page("admin_allocation_search_rule_edit"), "Form", "btn_preview")
    assert resolved.action["operation"] == "selection_rules.allocation_search_preview"
    navigate = resolved.action["on_success"]["navigate"]
    assert (navigate["page"], navigate["open_mode"]) == ("admin_allocation_search_rule_preview", "modal")
    assert set(navigate["params"]) == set(_page("admin_allocation_search_rule_preview")["parameters"])
    assert _field("admin_allocation_search_rule_edit", "allocation_queue_id")["lookup_source"] == "allocation_queue"
    table = _page("admin_allocation_search_rule_preview")["elements"]["table"]
    assert table["source"] == {"type": "operation", "operation": "selection_rules.allocation_search_preview"}


def test_directed_move_test_sends_saved_rule_and_one_subject(monkeypatch):
    sql_result = {"search_rule": "R1", "container_id": "LPN-1", "inventory_id": None}
    response = {"data": {"searchRule": "R1", "status": "MATCHED", "location_id": "A1",
                         "location_ids": ["A1", "A2"], "subject_type": "container", "subject_id": "LPN-1",
                         "elapsed_ms": 3}}
    resolved, call, result = _rest_call(monkeypatch, "admin_directed_move_rule_edit", "btn_test", {},
                                        response=response, sql_result=sql_result)
    assert call == ("POST", "http://127.0.0.1:5002/api/directed-move/resolve",
                    {"searchRule": "R1", "container_id": "LPN-1", "inventory_id": None,
                     "allowMultiple": True, "maxResults": 5})
    on_success = resolved.action["on_success"]
    assert on_success["message_mode"] == "dialog"
    message = render_message_template(on_success["message"], {"result": result})
    assert "Status: MATCHED" in message and "Proposed location: A1" in message and "A1, A2" in message
    assert "container / LPN-1" in message and "3 ms" in message
    assert set(resolved.action["input"]) >= {"code", "saved_subject_type", "test_with", "test_container_id",
                                             "test_inventory_id"}


@pytest.fixture
def pg_session():
    """A real Postgres connection, rolled back; skips if the local DB is unavailable."""
    from sqlalchemy import create_engine, text
    try:
        from Web.config import SQLALCHEMY_DATABASE_URI
        engine = create_engine(SQLALCHEMY_DATABASE_URI)
        conn = engine.connect()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"database unavailable: {exc}")
    yield conn, text
    conn.close()
    engine.dispose()


@pytest.mark.parametrize("saved,test_with,container,inventory,expected", [
    ("container", "inventory", " LPN-1 ", "5", ("LPN-1", None)),
    ("inventory", "container", "LPN-1", "5", (None, 5)),
    ("either", "container", "LPN-1", "5", ("LPN-1", None)),
    ("either", "inventory", "LPN-1", 5, (None, 5)),
    ("either", None, "LPN-1", "", ("LPN-1", None)),
    ("either", "inventory", "", "", (None, None)),
])
def test_directed_move_test_sql_picks_the_subject(pg_session, saved, test_with, container, inventory, expected):
    conn, text = pg_session
    action = resolve_button_action(_page("admin_directed_move_rule_edit"), "Form", "btn_test").action
    row = conn.execute(text(action["sql"]), {"code": "R1", "saved_subject_type": saved, "test_with": test_with,
                                             "test_container_id": container, "test_inventory_id": inventory}).one()
    assert (row.search_rule, row.container_id, row.inventory_id) == ("R1",) + expected


# --- Operation --------------------------------------------------------------------------------------

def test_preview_operation_returns_rows_from_the_shared_preview(monkeypatch):
    calls = []

    def fake_preview(code, queue_id, max_results):
        calls.append((code, queue_id, max_results))
        return {"code": code, "allocation_queue_id": queue_id, "status": "MATCHED", "inventory_ids": [7, 3],
                "rows": [{"inventory_id": 7, "location_id": "A1"}, {"inventory_id": 3, "location_id": None}],
                "elapsed_ms": 4}

    monkeypatch.setattr("Web.api.allocation_search_engine.preview_allocation_search_rule", fake_preview)
    result = ops.allocation_search_preview({"code": " R1 ", "allocation_queue_id": "12"}, "page.x")
    assert calls == [("R1", 12, 50)]
    assert result["status"] == "MATCHED" and result["candidates"] == 2
    assert [(r["position"], r["inventory_id"]) for r in result["rows"]] == [(1, 7), (2, 3)]
    assert json.loads(result["rows"][0]["row_json"]) == {"inventory_id": 7, "location_id": "A1"}


def test_preview_operation_turns_endpoint_errors_into_messages(monkeypatch):
    from Web.api.allocation_search_engine import AllocationSearchRulePreviewError

    def fail(*_args):
        raise AllocationSearchRulePreviewError("Allocation search rule 'R1' is inactive", 409)

    monkeypatch.setattr("Web.api.allocation_search_engine.preview_allocation_search_rule", fail)
    with pytest.raises(ValueError, match="is inactive"):
        ops.allocation_search_preview({"code": "R1", "allocation_queue_id": 1}, "page.x")


@pytest.mark.parametrize("params,message", [
    ({"code": "", "allocation_queue_id": 1}, "Rule code is required"),
    ({"code": "R1", "allocation_queue_id": ""}, "valid allocation queue ID"),
    ({"code": "R1", "allocation_queue_id": "0"}, "valid allocation queue ID"),
    ({"code": "R1"}, "valid allocation queue ID"),
])
def test_preview_operation_checks_its_inputs(params, message):
    with pytest.raises(ValueError, match=message):
        ops.allocation_search_preview(params, "page.x")


def test_no_match_gives_no_rows(monkeypatch):
    monkeypatch.setattr("Web.api.allocation_search_engine.preview_allocation_search_rule",
                        lambda *a: {"status": "NO_MATCH", "rows": None, "inventory_ids": None, "elapsed_ms": 1})
    result = ops.allocation_search_preview({"code": "R1", "allocation_queue_id": 1}, "page.x")
    assert result["rows"] == [] and result["status"] == "NO_MATCH"
