"""Allocation template admin pages: template list, editor workbench and ordered steps."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from flask import Flask

from Web.models import AllocationTemplates, AllocationTemplateSequences
from Web.page_system.admin_operations import admin_operations
from Web.page_system.admin_operations import allocation_templates as ops
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.button_actions import (
    build_action_parameters,
    resolve_button_action,
    resolve_input_mapping_values,
)
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor

ROOT = Path(__file__).resolve().parents[4]
PAGES_DIR = ROOT / "Web/page_system/catalog/pages/admin"
PAGES = {
    "admin_allocation_templates": "Table",
    "admin_allocation_template_create": "Form",
    "admin_allocation_template": "workbench",
    "admin_allocation_template_edit": "Form",
    "admin_allocation_template_steps": "Table",
    "admin_allocation_template_step_add": "Form",
    "admin_allocation_template_step_edit": "Form",
}


def _page(name):
    return json.loads((PAGES_DIR / f"{name}.json").read_text())


@pytest.mark.parametrize("name,page_type", sorted(PAGES.items()))
def test_page_config_validates(name, page_type):
    config = _page(name)
    valid, errors = ConfigValidator.validate_config(config, page_type)
    assert valid, errors
    assert config["type"] == page_type


def test_every_linked_page_is_an_allocation_template_page():
    targets = set()
    for name in PAGES:
        targets |= set(re.findall(r'"(?:link_page|page)": "([a-z_]+)"', json.dumps(_page(name))))
    # The rule code opens the rule it names.
    assert targets - {"admin_allocation_search_rule_edit"} == set(PAGES) - {"admin_allocation_templates"}


def test_every_operation_named_by_the_pages_is_registered():
    names = set()
    for name in PAGES:
        names |= set(re.findall(r'"operation": "([a-z_.]+)"', json.dumps(_page(name))))
    assert names == set(ops.OPERATIONS)
    assert set(ops.OPERATIONS) <= set(admin_operations())


def test_loaded_fields_name_a_column_of_their_load_sql():
    for name in PAGES:
        config = _page(name)
        sql = config.get("load_sql") or ""
        for field in config.get("form_structure", []):
            column = field.get("autoPopulateColumn")
            if column:
                assert re.search(rf"(\bAS {column}\b|\b[st]\.{column}\b)", sql), (name, column)


def test_workbench_edits_the_template_above_its_steps():
    workbench = _page("admin_allocation_template")["workbench"]
    assert workbench["form"]["page"] == "admin_allocation_template_edit"
    assert workbench["table"]["page"] == "admin_allocation_template_steps"
    assert workbench["validation"]["field"] == "template_id"
    edit_fields = {f["name"] for f in _page("admin_allocation_template_edit")["form_structure"] if f.get("name")}
    assert workbench["validation"]["field"] in edit_fields


def test_step_search_rule_uses_a_shipped_lookup_source():
    sources = {row["code"]: row for row in json.loads(
        (ROOT / "deployment/engine_setup/manifest.json").read_text())["lookup_sources"]}
    for name in ("admin_allocation_template_step_add", "admin_allocation_template_step_edit"):
        field = next(f for f in _page(name)["form_structure"] if f.get("name") == "allocation_search_rule_id")
        assert field["type"] == "model_select" and field["required"]
        assert field["lookup_source"] in sources
    sql = sources["allocation_search_rules"]["sql_query"]
    assert ":value IS NOT NULL" in sql and "(inactive)" in sql  # inactive rules stay selectable and marked


def _rest_call(monkeypatch, name, button_id, params, response=None):
    config = _page(name)
    resolved = resolve_button_action(config, config["type"], button_id)
    session = MagicMock()
    session.__enter__.return_value = session
    session.request.return_value.status_code = 200
    session.request.return_value.json.return_value = response or {"data": {"id": 41}}
    monkeypatch.setattr("requests.Session", lambda: session)
    app = Flask(__name__)
    app.config["INTERNAL_APPLICATION_URL"] = "http://127.0.0.1:5002"
    executor = ActionExecutor({"id": button_id, "action_rest": resolved.action["request"]},
                              config.get("form_structure", []), logger=app.logger)
    with app.test_request_context("/gui/page/x/actions/y/execute"):
        result = executor._execute_rest(params, None)
    call = session.request.call_args
    return resolved, (call.args[0], call.args[1], call.kwargs["json"]), result


def test_create_posts_to_the_templates_endpoint_and_opens_the_editor(monkeypatch):
    form = {"code": "PICK_FULL", "usage_type": "PICK", "description": "Full pallets", "is_active": True}
    resolved, call, result = _rest_call(monkeypatch, "admin_allocation_template_create", "btn_create", form)
    assert call == ("POST", "http://127.0.0.1:5002/api/engine/allocation-templates", form)
    navigate = resolved.action["on_success"]["navigate"]
    assert navigate["page"] == "admin_allocation_template"
    params = resolve_input_mapping_values(navigate["params"], url_params={}, form_data=form, selected_row={},
                                          selected_rows=[], action_result=result)
    assert params == {"template_id": 41}


def test_edit_patches_template_fields_without_touching_steps(monkeypatch):
    form = {"template_id": 7, "code": "X", "usage_type": "PICK", "description": None, "is_active": False}
    _, call, _ = _rest_call(monkeypatch, "admin_allocation_template_edit", "btn_save", form)
    assert call == ("PATCH", "http://127.0.0.1:5002/api/engine/allocation-templates/7",
                    {"description": None, "usage_type": "PICK", "is_active": False})


def test_deactivate_deletes_the_selected_template(monkeypatch):
    config = _page("admin_allocation_templates")
    button = config["elements"]["table"]["buttons"]["btn_deactivate_template"]
    assert button["action"]["confirm"] and button["disabled_when"]["field"] == "is_active"
    _, call, _ = _rest_call(monkeypatch, "admin_allocation_templates", "btn_deactivate_template", {"id": 7})
    assert call[:2] == ("DELETE", "http://127.0.0.1:5002/api/engine/allocation-templates/7")


def test_move_buttons_send_the_selected_step_and_direction():
    config = _page("admin_allocation_template_steps")
    for button_id, direction, flag in (("btn_move_step_up", -1, "is_first"), ("btn_move_step_down", 1, "is_last")):
        resolved = resolve_button_action(config, "Table", button_id)
        assert resolved.button["disabled_when"]["field"] == flag
        with Flask(__name__).app_context():
            params = build_action_parameters(resolved, {"template_id": 3}, None, {"id": 12, "sequence": 2}, [])
        assert (params["step_id"], params["direction"]) == (12, direction)
    remove = resolve_button_action(config, "Table", "btn_remove_step")
    assert remove.action["operation"] == "allocation_templates.remove_step" and remove.action["confirm"]


# --- Operations ------------------------------------------------------------------------------------

def _template(*steps):
    template = AllocationTemplates(id=3, code="T")
    for step_id, sequence, name, rule in steps:
        template.sequences.append(AllocationTemplateSequences(
            id=step_id, allocation_template_id=3, sequence=sequence, step_name=name, allocation_search_rule_id=rule,
            progression_mode="CONTINUE_IF_REMAINING", must_fully_allocate=False))
    return template


@pytest.fixture
def saved(monkeypatch):
    """Patch the DB and the shared PATCH helper; collect what each operation saves."""
    template = _template((10, 1, "A", 1), (11, 2, "B", 2), (12, 3, "C", 1))
    rows = {(AllocationTemplates, 3): template, **{(AllocationTemplateSequences, s.id): s for s in template.sequences}}
    session = SimpleNamespace(get=lambda model, key: rows.get((model, int(key))), commit=MagicMock(), flush=MagicMock())
    monkeypatch.setattr(ops, "db", SimpleNamespace(session=session))
    calls = []
    monkeypatch.setattr("Web.api.allocation_templates_engine.apply_allocation_template_update",
                        lambda tpl, payload: calls.append((tpl, payload)))
    return SimpleNamespace(template=template, calls=calls, session=session)


def _order(saved):
    template, payload = saved.calls[-1]
    assert template is saved.template
    assert [s["sequence"] for s in payload["sequences"]] == list(range(1, len(payload["sequences"]) + 1))
    assert all("id" not in s for s in payload["sequences"])
    return [(s["step_name"], s["allocation_search_rule_id"]) for s in payload["sequences"]]


def test_add_step_appends_after_the_saved_steps(saved):
    result = ops.add_step({"template_id": "3", "step_name": "D", "allocation_search_rule_id": "2",
                           "progression_mode": "STOP_ON_MATCH", "must_fully_allocate": True}, "page.x")
    assert _order(saved) == [("A", 1), ("B", 2), ("C", 1), ("D", 2)]
    added = saved.calls[-1][1]["sequences"][-1]
    assert (added["progression_mode"], added["must_fully_allocate"]) == ("STOP_ON_MATCH", True)
    assert result == {"template_id": 3, "steps": 4}
    saved.session.commit.assert_called_once()


def test_update_step_changes_only_that_step_and_keeps_order(saved):
    ops.update_step({"step_id": 11, "step_name": "B2", "allocation_search_rule_id": 1,
                     "progression_mode": "CONTINUE_IF_NO_MATCH", "must_fully_allocate": False}, "page.x")
    assert _order(saved) == [("A", 1), ("B2", 1), ("C", 1)]
    assert saved.calls[-1][1]["sequences"][1]["progression_mode"] == "CONTINUE_IF_NO_MATCH"


def test_remove_step_renumbers_the_rest(saved):
    ops.remove_step({"step_id": 10}, "page.x")
    assert _order(saved) == [("B", 2), ("C", 1)]


@pytest.mark.parametrize("step_id,direction,expected", [
    (12, -1, [("A", 1), ("C", 1), ("B", 2)]),
    (10, 1, [("B", 2), ("A", 1), ("C", 1)]),
])
def test_move_step_swaps_with_its_neighbour(saved, step_id, direction, expected):
    ops.move_step({"step_id": step_id, "direction": direction}, "page.x")
    steps = sorted(saved.template.sequences, key=lambda s: s.sequence)
    assert [(s.step_name, s.allocation_search_rule_id) for s in steps] == expected
    assert {(s.id, s.step_name) for s in steps} == {(10, "A"), (11, "B"), (12, "C")}  # ids stay with their steps
    assert saved.calls == [(saved.template, {})]  # still reopens failed requests
    saved.session.commit.assert_called_once()


@pytest.mark.parametrize("params,message", [
    ({"step_id": 10, "direction": -1}, "already first"),
    ({"step_id": 12, "direction": 1}, "already last"),
    ({"step_id": 10, "direction": 2}, "Direction must be"),
    ({"step_id": 999, "direction": 1}, "no longer exists"),
    ({"step_id": "", "direction": 1}, "Step is required"),
])
def test_move_step_explains_what_it_cannot_do(saved, params, message):
    with pytest.raises(ValueError, match=message):
        ops.move_step(params, "page.x")
    assert saved.calls == []


def test_add_step_requires_an_existing_template_and_a_rule(saved):
    with pytest.raises(ValueError, match="not found"):
        ops.add_step({"template_id": 99, "allocation_search_rule_id": 1}, "page.x")
    with pytest.raises(ValueError, match="Allocation search rule is required"):
        ops.add_step({"template_id": 3, "allocation_search_rule_id": ""}, "page.x")


def test_shared_update_helper_validates_and_reopens_failed_requests(monkeypatch):
    from Web.api import allocation_templates_engine as engine

    registered = []
    monkeypatch.setattr("Web.engine.allocation.opportunities.register_allocation_opportunity",
                        lambda session, reason, **keys: registered.append((reason, keys)))
    replaced = []
    monkeypatch.setattr(engine, "_replace_template_sequences", lambda template, steps: replaced.append(steps))
    template = AllocationTemplates(id=5, code="T5", usage_type="ANY")
    engine.apply_allocation_template_update(template, {"usage_type": " PICK ", "sequences": [{"sequence": 1}]})
    assert template.usage_type == "PICK" and replaced == [[{"sequence": 1}]]
    assert registered == [("Allocation template T5 edited", {"template_id": 5})]
    with pytest.raises(ValueError, match="usage_type is required"):
        engine.apply_allocation_template_update(template, {"usage_type": "  "})
