"""Record pages: their settings, and actions that depend on the record they are shown in."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask, jsonify

from Web.page_system import access, records
from Web.page_system.conditions import behavior_state, uses_record
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.operations import build_initial_page_config
from Web.page_system.rendering.helpers import page_operations
from Web.page_system.rendering.helpers.button_actions import build_action_executor_config, resolve_button_action
from Web.page_system.routes.forms import routes
from Web.page_system.routes.tables import renderer

ROOT = Path(__file__).resolve().parents[3]
WAVES = ROOT / "Web/page_system/catalog/pages/waves"
BLOCKED = {"source": "record", "field": "blocked", "op": "not_empty"}
RECORD = {
    "type": "record",
    "header": {"title": "Manage Order"},
    "parameters": {"order_id": {"type": "string", "required": True}},
    "record": {
        "sql": "SELECT id, status, blocked FROM wms.orders WHERE id = :order_id",
        "title": "Order {record.id}",
        "fields": {"status": {"title": "Status"}},
        "buttons": {
            "ship": {
                "title": "Ship",
                "disabled_when": BLOCKED,
                "disabled_reason": "{record.blocked}",
                "action": {
                    "type": "operation", "operation": "orders.ship", "selection": "none",
                    "input": {"order_id": {"type": "record_field", "value": "id"}},
                    "on_success": {"message": "{record.id} shipped."},
                },
            }
        },
        "sections": [{"title": "Lines", "page": "order_lines", "parameters": {"order": {"type": "url_param", "value": "order_id"}}}],
    },
}  # fmt: skip
LINES = {
    "type": "Table",
    "parameters": {"order": {"type": "string"}},
    "elements": {
        "table": {
            "sql": "SELECT id FROM wms.orderlines",
            "select_all": True,
            "columns": {"id": {"title": "Line", "type": "varchar"}},
            "buttons": {
                "remove": {
                    "title": "Remove",
                    "disabled_when": BLOCKED,
                    "disabled_reason": "{record.blocked}",
                    "action": {
                        "type": "operation", "operation": "orders.remove", "selection": "multiple",
                        "input": {"ids": {"type": "selected_rows", "value": "id"}, "status": {"type": "record_field", "value": "status"}},
                    },
                },
                "print": {"title": "Print", "action": {"type": "operation", "operation": "orders.print", "selection": "none"}},
            },
        }
    },
}  # fmt: skip


def errors(**settings):
    config = copy.deepcopy(RECORD)
    config["record"].update(settings)
    config["record"] = {key: value for key, value in config["record"].items() if value is not None}
    return ConfigValidator.validate_config(config, "record")[1]


def test_new_and_supplied_record_pages_can_be_published():
    assert ConfigValidator.validate_config(build_initial_page_config("record", "New"), "record") == (True, [])
    assert errors() == []
    assert ConfigValidator.validate_config(json.loads((WAVES / "wave_order_selection.json").read_text()), "record") == (True, [])


@pytest.mark.parametrize(
    "settings, message",
    [
        ({"sql": None}, "record needs sql or source"),
        ({"sql": "DELETE FROM wms.orders"}, "record.sql"),
        ({"source": {"type": "operation", "operation": "waves.record"}}, "sql"),
        ({"colour": "red"}, "record.colour is not a record setting"),
        ({"title": "Order {order.id}"}, "record.title"),
        ({"refresh": 2}, "record.refresh must be 0"),
        ({"refresh_when": BLOCKED}, "record.refresh_when needs record.refresh"),
        ({"fields": {"status": {"display_type": "status", "status_values": {"NEW": {"label": "New", "severity": "blue"}}}}}, "severity"),
        ({"steps": {"field": "status", "items": []}}, "record.steps must be"),
        ({"steps": {"field": "status", "items": [{"title": "A", "values": ["X"]}, {"title": "B", "values": ["X"]}]}}, "already in A"),
        ({"buttons": {"go": {"title": "Go"}}}, "needs a link or an action"),
        ({"buttons": {"go": {"title": "Go", "action": {"type": "sql", "sql": "SELECT 1", "selection": "single"}}}}, "no rows to select"),
        ({"buttons": {"go": {"title": "Go", "link": {"link_page": "x"}, "disabled_when": {"source": "row", "field": "id", "op": "empty"}}}}, "unknown condition reference"),
        ({"sections": [{"title": "Lines"}]}, "sections[0].page is required"),
        ({"sections": [{"title": "A", "page": "x"}, {"title": "B", "page": "x"}]}, "already in a section"),
        ({"sections": [{"title": "A", "page": "x", "parameters": {"p": {"type": "url_param", "value": "nope"}}}]}, "unknown URL parameter"),
        ({"sections": [{"title": "A", "page": "x", "parameters": {"p": {"type": "table_column", "value": "id"}}}]}, "must be {type, value}"),
    ],
)  # fmt: skip
def test_invalid_settings_are_rejected(settings, message):
    found = errors(**settings)
    assert any(message in error for error in found), found


CASES = json.loads((ROOT / "tests/fixtures/record_sections.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_section_parameters_follow_the_shared_contract(case):
    params, record = case["params"], case["record"]
    assert records.section_parameters({"parameters": case["parameters"]}, params, record) == case["result"]


def test_what_needs_a_record_is_hidden_without_one():
    button = LINES["elements"]["table"]["buttons"]["remove"]
    assert uses_record(button) and not uses_record(LINES["elements"]["table"]["buttons"]["print"])
    assert not behavior_state(button, {"row": {}})["visible"]
    assert behavior_state(button, {"row": {}, "record": {"blocked": ""}}) == {"visible": True, "required": False, "disabled": False}
    assert not behavior_state({"action": {"input": {"id": {"type": "record_field", "value": "id"}}}}, {})["visible"]


@pytest.fixture
def pages(monkeypatch):
    """An order with one section, behind the real action route."""
    app = Flask(__name__)
    state = SimpleNamespace(row={"id": "SO-1", "status": "NEW", "blocked": ""}, ran=[], loaded=[], denied=set())
    kinds = {"order": ("record", RECORD), "order_lines": ("Table", LINES)}

    def context(name):
        kind, config = kinds[name]
        return {
            "page_name": name, "page_obj": SimpleNamespace(type=kind), "page_version": SimpleNamespace(id=1),
            "cfg": config, "page_type": kind, "form_structure": [],
        }, None, None  # fmt: skip

    def check(name):
        if name in state.denied or name not in kinds:
            return None, (jsonify(error="No access"), 403)
        return {"page": SimpleNamespace(type=kinds[name][0]), "config": kinds[name][1]}, None

    def load(config, args, page_name):
        state.loaded.append((page_name, dict(args)))
        return state.row if args.get("order_id") == "SO-1" else None

    def run(operation, params, **options):
        state.ran.append((operation, params))
        return {"done": True}

    monkeypatch.setattr(routes, "_load_page_action_context", context)
    monkeypatch.setattr(access, "check_page_access", check)
    monkeypatch.setattr(records, "load", load)
    monkeypatch.setattr(page_operations, "execute_page_operation", run)

    def press(page, button, query="", **payload):
        with app.test_request_context(f"/gui/page/{page}/actions/{button}/execute?{query}", method="POST", json=payload):
            answer = app.make_response(routes._execute_page_button_action(page, button))
            return answer.status_code, answer.get_json()

    state.press = press
    return state


def test_a_record_pages_button_uses_the_record_the_server_loads(pages):
    status, answer = pages.press("order", "ship", "order_id=SO-1", record={"id": "SO-9"})
    assert (status, answer["message"]) == (200, "SO-1 shipped.")
    assert pages.ran[0][1]["order_id"] == "SO-1"

    pages.row = {**pages.row, "blocked": "The order is on hold"}
    assert pages.press("order", "ship", "order_id=SO-1") == (400, {"error": "The order is on hold"})
    assert pages.press("order", "ship", "order_id=SO-2")[0] == 404
    assert len(pages.ran) == 1


def test_a_sections_button_uses_the_record_it_is_shown_in(pages):
    around = {"page": "order", "params": {"order_id": "SO-1"}, "row": {"blocked": "", "status": "FAKE"}}
    rows = {"selected_rows": [{"id": "L1"}, {"id": "L2"}]}
    assert pages.press("order_lines", "remove", "order=SO-1", record=around, **rows)[0] == 200
    operation, sent = pages.ran[0]
    assert operation == "orders.remove" and (sent["ids"], sent["status"]) == (["L1", "L2"], "NEW")

    pages.row = {**pages.row, "blocked": "The order is on hold"}
    assert pages.press("order_lines", "remove", "order=SO-1", record=around, **rows) == (400, {"error": "The order is on hold"})


@pytest.mark.parametrize(
    "around, status",
    [
        (None, 400),
        ("order", 400),
        ({"page": "order"}, 400),
        ({"page": "order", "params": {"order_id": "SO-2"}}, 404),
        ({"page": "order_lines", "params": {"order_id": "SO-1"}}, 400),
        ({"page": "nowhere", "params": {"order_id": "SO-1"}}, 403),
    ],
)
def test_a_section_button_needs_its_own_record(pages, around, status):
    payload = {"selected_rows": [{"id": "L1"}], **({"record": around} if around else {})}
    assert pages.press("order_lines", "remove", "order=SO-1", **payload)[0] == status
    assert pages.ran == []


def test_a_section_opened_for_one_record_cannot_borrow_another(pages):
    around = {"page": "order", "params": {"order_id": "SO-1"}}
    assert pages.press("order_lines", "remove", "order=SO-5", record=around, selected_rows=[{"id": "L1"}])[0] == 400
    pages.denied.add("order")
    assert pages.press("order_lines", "remove", "order=SO-1", record=around, selected_rows=[{"id": "L1"}])[0] == 403
    assert pages.ran == []


def matching(monkeypatch, total):
    """The list as the server finds it when every matching row was chosen."""
    asked = []

    class Renderer:
        def __init__(self, *_args):
            pass

        def handle_json(self, request):
            asked.append({key: request.args.get(key) for key in ("start", "length", "search", "filters", "order")})
            return {"recordsTotal": total, "data": [{"id": f"L{n}"} for n in range(min(total, int(request.args["length"])))]}

    monkeypatch.setattr(renderer, "TableRenderer", Renderer)
    return asked


def test_every_matching_row_is_found_again_on_the_server(pages, monkeypatch):
    asked = matching(monkeypatch, 1200)
    choice = {"search": "acme", "filters": '{"id":{}}', "count": 1200}
    around = {"page": "order", "params": {"order_id": "SO-1"}}
    status, _ = pages.press("order_lines", "remove", "order=SO-1&start=40&length=20", record=around, select_all=choice)
    assert status == 200 and len(pages.ran[0][1]["ids"]) == 1200
    assert asked == [{"start": "0", "length": "5000", "search": "acme", "filters": '{"id":{}}', "order": "SO-1"}]


@pytest.mark.parametrize(
    "button, total, count, message",
    [
        ("remove", 1201, 1200, "The list has changed and now has 1,201 rows"),
        ("remove", 5001, 5001, "Filter the list to 5,000 or fewer"),
        ("print", 10, 10, "This action does not take every row"),
    ],
)
def test_select_all_refuses_what_the_user_was_not_shown(pages, monkeypatch, button, total, count, message):
    matching(monkeypatch, total)
    around = {"page": "order", "params": {"order_id": "SO-1"}}
    status, answer = pages.press("order_lines", button, "order=SO-1", record=around, select_all={"count": count})
    assert status == 400 and message in answer["error"]
    assert pages.ran == []


def test_select_all_must_be_turned_on_for_the_page(pages, monkeypatch):
    matching(monkeypatch, 3)
    monkeypatch.setitem(LINES["elements"]["table"], "select_all", False)
    around = {"page": "order", "params": {"order_id": "SO-1"}}
    assert pages.press("order_lines", "remove", "order=SO-1", record=around, select_all={"count": 3})[0] == 400
    assert pages.ran == []


def test_a_request_button_can_send_values_from_the_row_and_the_record():
    config = {
        "elements": {
            "table": {
                "buttons": {
                    "retry": {
                        "title": "Retry",
                        "action": {
                            "type": "request", "selection": "single",
                            "request": {
                                "method": "POST", "url": "/api/queue/{id}/retry",
                                "path_mapping": {"id": {"type": "table_column", "value": "queue_id"}},
                                "json_mapping": {"order": {"type": "record_field", "value": "id"}, "note": {"type": "literal", "value": "again"}},
                            },
                        },
                    }
                }
            }
        }
    }  # fmt: skip
    resolved = resolve_button_action(config, "table", "retry")
    sent = json.dumps(build_action_executor_config(resolved, selected_row={"queue_id": 12}, selected_rows=[], record={"id": "SO-1"}))
    assert '"table_column"' not in sent and '"record_field"' not in sent
    assert "12" in sent and "SO-1" in sent and "again" in sent


def test_read_sql_is_not_sent_to_people_who_cannot_edit():
    public = records.public_config(RECORD)
    assert "sql" not in public["record"] and public["record"]["sections"] == RECORD["record"]["sections"]
    assert "sql" in RECORD["record"]


def test_the_browser_file_names_the_same_limit():
    source = (ROOT / "gui/src/modules/DynamicTable.tsx").read_text()
    from Web.page_system.rendering.helpers.button_actions import SELECT_ALL_LIMIT

    assert f"const SELECT_ALL_LIMIT = {SELECT_ALL_LIMIT}\n" in source
