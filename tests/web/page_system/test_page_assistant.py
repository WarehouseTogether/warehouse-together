import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from flask import Flask

from Web.page_system import page_assistant as ai
from Web.page_system.routes.configuration import config as routes


def suggest(monkeypatch, config, kind, edits, **options):
    result = {"summary": "Edited", "edits": [{"path": k, "value": json.dumps(v)} for k, v in edits.items()]}
    model = Mock(return_value=(result, "test-model"))
    monkeypatch.setattr(ai, "generate", model)
    proposal = ai.propose(config, kind, dict(prompt="Update", **options))
    return proposal, model.call_args.args[0]


def test_layout_edits_are_allowlisted_and_preserve_form_actions(monkeypatch):
    button = {
        "type": "button",
        "id": "save",
        "button_label": "Submit",
        "action": {"type": "sql", "sql": "SELECT 'private'"},
    }
    config = {
        "form_layout": {"mode": "grid"},
        "form_structure": [{"type": "text", "name": "ref", "layout": {}, "defaultValue": "private"}, button],
    }
    draft, context = suggest(monkeypatch, config, "form", {"fields.0.label": "Reference", "order": [1, 0]})
    assert "private" not in json.dumps(context)
    assert draft["config"]["form_structure"] == [button, dict(config["form_structure"][0], label="Reference")]
    assert "label" not in config["form_structure"][0]
    for edits in [{"fields.1.action.sql": "SELECT 2"}, {"order": [0, 0]}, {"fields.0.md.span": 10}]:
        with pytest.raises(ValueError):
            suggest(monkeypatch, config, "form", edits)


def test_dashboard_sizes_validated(monkeypatch):
    page = {"type": "dashboard", "dashboard": {"widgets": [{"page": "metric_orders"}]}}
    draft, _ = suggest(monkeypatch, page, "dashboard", {"widgets.0.width": 12})
    assert draft["config"]["dashboard"]["widgets"][0]["width"] == 12
    with pytest.raises(ValueError):
        suggest(monkeypatch, page, "dashboard", {"widgets.0.width": 13})


def test_sql_and_schema_are_opt_in(monkeypatch):
    page = {
        "elements": {"table": {"sql": "SELECT id FROM wms.orders", "columns": {"id": {"title": "ID"}}}},
        "parameters": {"sku": {"type": "string", "default": "private"}},
    }
    draft, context = suggest(monkeypatch, page, "table", {"columns.id.title": "Order"})
    assert "private" not in json.dumps(context) and "sql" not in context["editable"]
    assert draft["config"]["elements"]["table"]["columns"]["id"]["title"] == "Order"
    with pytest.raises(ValueError):
        suggest(monkeypatch, page, "table", {"sql": "SELECT 2 AS id"})
    _, context = suggest(monkeypatch, page, "table", {"sql": "SELECT 2 AS id"}, includeSql=True)
    assert "private" not in json.dumps(context)
    assert set(context["schema"]) == {"wms.orders"}
    with pytest.raises(ValueError):
        suggest(monkeypatch, page, "table", {"sql": "DELETE FROM wms.orders"}, includeSql=True)


def test_provider_disabled_or_structured(monkeypatch):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    connection = database.engine.connect.return_value.__enter__.return_value
    connection.scalar.side_effect = [None, "   ", " test ", "rotated"]
    post = Mock()
    monkeypatch.setattr(ai.requests, "post", post)
    for _ in range(2):
        with pytest.raises(ai.ProviderError, match="Global Settings"):
            ai.generate({})
    assert "openai_api_key" in connection.scalar.call_args.args[0].compile().params.values()
    post.assert_not_called()
    post.return_value.status_code = 200
    post.return_value.json.return_value = {
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": '{"edits":[],"summary":"OK"}'}]}],
    }
    assert ai.generate({})[0]["summary"] == "OK"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer test"
    payload = post.call_args.kwargs["json"]
    assert payload["store"] is False and payload["text"]["format"]["strict"] is True
    post.return_value.status_code = 429
    with pytest.raises(ai.ProviderError, match="429"):
        ai.generate({})
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer rotated"


def test_read_only_sql_check(monkeypatch):
    engine = Mock()
    conn = engine.connect.return_value = Mock()
    conn.__enter__ = Mock(return_value=conn)
    conn.__exit__ = Mock(return_value=False)
    txn = Mock()
    txn.__enter__ = Mock(return_value=txn)
    txn.__exit__ = Mock(return_value=False)
    conn.begin.return_value = txn
    monkeypatch.setattr(ai, "db", SimpleNamespace(engine=engine))
    conn.execute.return_value.keys.return_value = ["value"]
    config = {"widget": {"sql": "SELECT 1 AS value", "value": "value"}}
    assert ai.sql_check(config, "widget") == ["value"]
    assert conn.exec_driver_sql.call_args_list[0].args[0] == "SET TRANSACTION READ ONLY"
    assert "statement_timeout" in conn.exec_driver_sql.call_args_list[1].args[0]
    assert str(conn.execute.call_args.args[0]).endswith("LIMIT 0")
    txn.rollback.assert_called_once()
    config["widget"]["value"] = "other"
    with pytest.raises(ValueError, match="Missing"):
        ai.sql_check(config, "widget")


def test_access_and_version_before_provider(monkeypatch):
    app = Flask(__name__)
    monkeypatch.setattr(routes, "get_page_by_name", lambda name: SimpleNamespace(active=True, id=1, type="Table"))
    monkeypatch.setattr(routes, "_require_admin_for_page_edit", lambda page: ("denied", 403))
    provider = Mock()
    monkeypatch.setattr(ai, "generate", provider)
    with app.test_request_context("/", method="POST", json={"version": 1, "action": "suggest", "config": {}}):
        assert routes.gui_page_assistant.__wrapped__("orders")[1] == 403
        monkeypatch.setattr(routes, "_require_admin_for_page_edit", lambda page: None)
        monkeypatch.setattr(routes, "user_has_access_to_page", lambda page: True)
        monkeypatch.setattr(routes, "get_live_version", lambda page: SimpleNamespace(id=2))
        assert routes.gui_page_assistant.__wrapped__("orders")[1] == 409
        provider.assert_not_called()


@pytest.mark.parametrize("model", ai.GEMINI_MODELS[:2])
def test_google_setting_and_structured_edits(monkeypatch, model):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    connection = database.engine.connect.return_value.__enter__.return_value
    connection.scalar.return_value = " gemini-test "
    post = Mock()
    monkeypatch.setattr(ai.requests, "post", post)
    post.return_value.status_code = 200
    edit = {
        "summary": "Wider",
        "edits": [{"path": "widgets.0.width", "value": "12"}, {"path": "header.title", "value": "Overview"}],
    }
    post.return_value.json.return_value = {
        "candidates": [
            {
                "finishReason": "STOP",
                "content": {"parts": [{"thought": True, "text": "ignored"}, {"text": json.dumps(edit)}]},
            }
        ]
    }
    page = {"type": "dashboard", "dashboard": {"widgets": [{"page": "example", "width": 6}]}}
    result = ai.propose(page, "dashboard", {"prompt": "Wider", "model": model})
    assert result["config"]["dashboard"]["widgets"][0]["width"] == 12
    assert result["config"]["header"]["title"] == "Overview"
    assert result["model"] == model
    assert "google_api_key" in connection.scalar.call_args.args[0].compile().params.values()
    assert post.call_args.args[0] == f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    assert post.call_args.kwargs["headers"] == {"x-goog-api-key": "gemini-test"}
    assert post.call_args.kwargs["json"]["generationConfig"]["responseJsonSchema"] == ai.SCHEMA
    post.return_value.status_code = 403
    with pytest.raises(ai.ProviderError, match="403"):
        ai.generate({}, model)
    assert post.call_count == 2
    post.side_effect = ai.requests.Timeout()
    with pytest.raises(ai.ProviderError, match="timed out"):
        ai.generate({}, model)
    connection.scalar.return_value = None
    with pytest.raises(ai.ProviderError, match="google_api_key"):
        ai.generate({}, model)
    with pytest.raises(ValueError, match="not available"):
        ai.generate({}, "unsupported")
    assert post.call_count == 3


def test_visual_lock_formatting(monkeypatch):
    from pathlib import Path

    page = json.loads((Path(ai.__file__).parent / "catalog/pages/location-locks/location_locks.json").read_text())
    mapping = {"true": {"label": "Locked", "severity": "danger"}, "false": {"label": "Unlocked", "severity": "success"}}
    cols = ("in_lock", "out_lock")
    model = Mock(
        return_value=(
            {
                "summary": "Format lock columns",
                "edits": [{"path": f"columns.{key}.status_values", "value": json.dumps(mapping)} for key in cols],
            },
            "test",
        )
    )
    monkeypatch.setattr(ai, "generate", model)
    result = ai.propose(
        page, "table", {"prompt": "Add conditional formatting to the In & Out lock columns to make this more visual"}
    )
    context = model.call_args.args[0]
    assert "config" not in context and "sql" not in context["editable"]
    for key in cols:
        assert context["columnTypes"][key] == "bool"
        column = result["config"]["elements"]["table"]["columns"][key]
        assert column["display_type"] == "status" and column["status_values"] == mapping
    assert result["config"]["elements"]["table"]["sql"] == page["elements"]["table"]["sql"]


def test_json_pointer_patch_is_atomic_and_preserves_other_values():
    page = {"type": "dashboard", "dashboard": {"widgets": [{"page": "one"}, {"page": "two"}]}, "a/b": {"~test": 1}}
    edits = [
        {"op": "replace", "path": "/a~1b/~0test", "value": 42},
        {"op": "add", "path": "/dashboard/widgets/-", "value": {"page": "three"}},
        {"op": "remove", "path": "/dashboard/widgets/0"},
    ]
    result = ai.patch_page(page, edits, "dashboard")
    assert result["config"]["a/b"]["~test"] == 42
    assert result["config"]["dashboard"]["widgets"] == [{"page": "two"}, {"page": "three"}]
    for op in [
        {"op": "remove", "path": "/dashboard/widgets/99"},
        {"op": "replace", "path": "/missing", "value": 0},
        {"op": "add", "path": "/dashboard/widgets/0/width", "value": 77},
    ]:
        with pytest.raises(ValueError):
            ai.patch_page(page, edits + [op], "dashboard")
        assert page["a/b"]["~test"] == 1 and page["dashboard"]["widgets"][0]["page"] == "one"


def test_full_json_draft_can_patch_nonvisual_settings(monkeypatch):
    page = {"elements": {"table": {"columns": {"quantity": {"title": "Qty"}}, "sql": "SELECT 1 AS quantity"}}}
    model = Mock(
        return_value=(
            {
                "summary": "precision",
                "edits": [{"op": "add", "path": "/elements/table/columns/quantity/decimal_places", "value": "2"}],
            },
            "test",
        )
    )
    monkeypatch.setattr(ai, "generate", model)
    result = ai.propose(page, "table", {"prompt": "Use 2 decimals", "fullJson": True})
    assert model.call_args.args[0]["config"] == page
    assert result["config"]["elements"]["table"]["columns"]["quantity"] == {"title": "Qty", "decimal_places": 2}
    with pytest.raises(ValueError, match="credential"):
        ai.propose(dict(page, password="private"), "table", {"prompt": "Change", "fullJson": True})
    model.assert_called_once()


@pytest.mark.parametrize("choice, sent, effort", [("gpt-6-luna", "gpt-6-luna", "low"), ("openai", "from-server", "none")])
def test_openai_models_use_the_chosen_name_and_strict_schema(monkeypatch, choice, sent, effort):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    monkeypatch.setenv("WT_PAGE_AI_MODEL", "from-server")
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "test"
    text = {"type": "output_text", "text": '{"summary":"Done","edits":[]}'}
    reply = {"status": "completed", "output": [{"type": "reasoning"}, {"type": "message", "content": [text]}]}
    post = Mock(return_value=Mock(status_code=200, json=lambda: reply))
    monkeypatch.setattr(ai.requests, "post", post)
    result, model = ai.generate({"config": {}}, choice)
    body = post.call_args.kwargs["json"]
    assert result["summary"] == "Done" and model == body["model"] == sent
    assert post.call_args.args[0] == "https://api.openai.com/v1/responses"
    assert body["store"] is False and body["reasoning"] == {"effort": effort}
    assert body["text"]["format"]["strict"] and body["text"]["format"]["schema"] == ai.PATCH_SCHEMA


def test_a_model_that_was_removed_is_refused():
    with pytest.raises(ValueError, match="not available"):
        ai.provider_key("gemini-3.8-flash")


def test_unavailable_diagnostic_excludes_secrets_and_page_content(monkeypatch, caplog):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "private-key"
    post = Mock()
    monkeypatch.setattr(ai.requests, "post", post)
    post.return_value.status_code = 503
    post.return_value.text = "private-response"
    with pytest.raises(ai.ProviderError, match=r"gpt-6-luna.*HTTP 503") as failure:
        ai.generate({"prompt": "private-prompt"}, "gpt-6-luna")
    assert "endpoint=responses" in caplog.text and "failure=503" in caplog.text
    assert "private-" not in caplog.text + str(failure.value)
    post.assert_called_once()


def test_sql_mode_adds_derived_column(monkeypatch):
    page = {
        "elements": {
            "table": {
                "columns": {"in_lock": {"title": "IN"}, "out_lock": {"title": "OUT"}},
                "sql": "SELECT in_lock, out_lock FROM location_locks",
            }
        }
    }
    result, context = suggest(
        monkeypatch,
        page,
        "table",
        {
            "sql": "SELECT in_lock, out_lock, (in_lock AND out_lock) AS both_locked FROM location_locks",
            "add_columns": {"both_locked": {"title": "Both locked", "type": "bool"}},
        },
        includeSql=True,
    )
    assert "add_columns" in context["editable"]
    assert result["config"]["elements"]["table"]["columns"]["both_locked"]["visible"]
    assert "both_locked" not in page["elements"]["table"]["columns"]


def test_unpublished_version_reopens_and_promotes_same_record():
    from Web.models import PageVersions
    from sqlalchemy import text

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
    ai.db.init_app(app)
    with app.app_context():
        with ai.db.engine.begin() as conn:
            conn.connection.driver_connection.create_function("set_config", 3, lambda *args: None)
            conn.execute(text("ATTACH DATABASE ':memory:' AS engine"))
            conn.execute(
                text(
                    "CREATE TABLE engine.page_versions (id INTEGER PRIMARY KEY, page_id INTEGER, version TEXT, data JSON, live_version BOOLEAN)"
                )
            )
        page = SimpleNamespace(id=1, type="Dashboard")
        config = {"type": "dashboard", "dashboard": {"widgets": []}}
        live = PageVersions(page_id=1, version="v1", data=config, live_version=True)
        ai.db.session.add(live)
        ai.db.session.commit()
        base_id = live.id
        body = {"action": "save_draft", "config": dict(config, header={"title": "Preview"})}
        first = routes._assistant_version(page, live, body).json["draftId"]
        second = routes._assistant_version(page, live, body).json["draftId"]
        assert routes.get_live_version(page).id == base_id
        body.update(action="load_draft", draftId=first)
        assert routes._assistant_version(page, live, body).json["config"] == body["config"]
        body["action"] = "publish_draft"
        routes._assistant_version(page, live, body)
        current = routes.get_live_version(page)
        assert current.id == first
        body["draftId"] = second
        assert routes._assistant_version(page, current, body)[1] == 409
        assert routes.get_live_version(page).id == first


def test_designer_uses_reference_and_checks_new_links(monkeypatch):
    pages = {
        "lock_detail": ("Lock detail", "form", {"id": ["integer", True]}, {"form_structure": [{"name": "lock_id"}]})
    }
    monkeypatch.setattr(ai.assistant_library, "read_library", lambda: pages)
    link = {"link_page": "lock_detail", "parameters": {"id": {"type": "table_column", "value": "lock_id"}}}
    edit = {"op": "add", "path": "/elements/table/columns/lock_id/link", "value": json.dumps(link)}
    model = Mock(return_value=({"summary": "linked", "edits": [edit]}, "test"))
    monkeypatch.setattr(ai, "generate", model)
    page = {"elements": {"table": {"columns": {"lock_id": {"title": "Lock"}}, "sql": "SELECT 1 AS lock_id"}}}
    body = {"fullJson": True, "includeLibrary": True, "referencePage": "lock_detail", "prompt": "open lock detail"}
    proposal = ai.propose(page, "table", body, page_name="locks")
    assert proposal["references"] == ["lock_detail"]
    context = model.call_args.args[0]
    assert context["referencePage"]["lock_detail"] == pages["lock_detail"][3]
    assert context["library"]["pages"]["lock_detail"][2]["id"] == ["integer", True]
    for invalid, msg in [
        ({"link_page": "missing"}, "Unknown or inactive"),
        ({"link_page": "lock_detail"}, "requires parameters"),
    ]:
        edit["value"] = json.dumps(invalid)
        with pytest.raises(ValueError, match=msg):
            ai.propose(page, "table", body, page_name="locks")
    pages["lock_detail"][3]["secret"] = "redacted"
    with pytest.raises(ValueError, match="credential"):
        ai.propose(page, "table", body, page_name="locks")


def _lookup_steps(context, body, pages, model):
    trace = []
    for _ in range(20):
        result, used, steps = ai.assistant_library.run_with_tools(context, dict(body, stepLookups=True), pages, model)
        trace.extend(steps)
        if "lookupResults" not in result:
            return result, used, trace
        body = {**body, **result}
    pytest.fail("Runaway lookups")


def test_context_budget_and_matching_api_docs(monkeypatch):
    app = Flask(__name__)
    app.extensions["designer_openapi"] = lambda: {
        "paths": {
            "/api/locks": {"post": {"requestBody": {"$ref": "#/components/schemas/Lock"}}},
            "/api/tasks": {"get": {}},
        },
        "components": {"schemas": {"Lock": {"properties": {"id": {"type": "integer", "example": "private"}}}}},
    }
    context = {"config": {"title": "x" * 42000}, "prompt": "Change lock status via /api/locks", "type": "form"}
    source = "let foo = 1;\n" * 10000 + "const lockStatus = true;"
    monkeypatch.setattr(ai.assistant_library, "renderer_lines", lambda kind: source.splitlines())
    model = Mock(
        side_effect=[
            (
                {
                    "calls": [
                        {"name": "search_code", "query": "lockStatus"},
                        {"name": "lookup_api", "query": "/api/locks"},
                    ]
                },
                "test",
            ),
            ({"calls": [{"name": "read_code", "query": "10001"}]}, "test"),
            ({"summary": "ok", "edits": []}, "test"),
        ]
    )
    with app.app_context():
        _, _, trace = _lookup_steps(context, {"includeApi": True, "includeRenderer": True}, None, model)
    assert len(trace) == 3
    initial, second, final = [call.args[0] for call in model.call_args_list]
    assert "toolResults" not in initial and "tools" in final
    assert set(second["toolResults"][1]["result"]) == {"POST /api/locks", "#/components/schemas/Lock"}
    assert "lockStatus" in final["toolResults"][2]["result"][10001]
    for request in (initial, second, final):
        assert ai.assistant_library._size(request) < 64000
        assert "private" not in json.dumps(request)
        assert len(request["config"]["title"]) == 42000


def test_disabled_and_repeated_lookups(monkeypatch):
    monkeypatch.setattr(ai.assistant_library, "renderer_lines", lambda kind: ["foo"])
    call = {"calls": [{"name": "search_code", "query": "foo"}]}
    model = Mock(side_effect=[(call, "test"), (call, "test"), ({"edits": []}, "test")])
    _, _, trace = _lookup_steps({"type": "table"}, {"includeRenderer": True}, None, model)
    assert trace == ["search_code · foo"]
    assert "tools" not in model.call_args.args[0]
    # Lookups requested when none are offered are answered with a notice, then the turn ends without edits.
    model = Mock(return_value=(call, "test"))
    answer, _, _ = ai.assistant_library.run_with_tools({"type": "table"}, {}, None, model)
    assert answer["edits"] == [] and answer["calls"] == []
    assert model.call_count == 3
    assert model.call_args.args[0]["toolResults"][-1]["name"] == "designer_notice"


def test_provider_loop_uses_only_enabled_tools(monkeypatch):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "test"
    monkeypatch.setattr(ai.assistant_library, "renderer_lines", lambda kind: ["display_type"])

    def response(answer):
        return Mock(
            status_code=200,
            json=lambda: {
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(answer)}]}],
            },
        )

    post = Mock(
        side_effect=[
            response({"calls": [{"name": "search_code", "query": "display_type"}], "edits": [], "summary": "looking"}),
            response({"calls": [], "edits": [], "summary": "ok"}),
        ]
    )
    monkeypatch.setattr(ai.requests, "post", post)
    _, _, trace = _lookup_steps({"type": "table", "config": {}}, {"includeRenderer": True}, None, ai.generate)
    payload = post.call_args_list[0].kwargs["json"]
    assert payload["text"]["format"]["schema"]["properties"]["calls"]["items"]["properties"]["name"]["enum"] == [
        "search_code",
        "read_code",
    ]
    assert json.loads(post.call_args.kwargs["json"]["input"])["toolResults"][0]["result"] == {"1": "display_type"}
    assert len(trace) == 1
    assert "calls" not in ai.PATCH_SCHEMA["properties"]


@pytest.mark.parametrize(
    "kind",
    [
        "report",
        "label",
        "wave_order_selection",
        "process_flow",
        "packing_bench",
        "inbound_schedule",
        "workbench",
        "inspection",
        "warehouse_3d",
    ],
)
def test_specialised_page_patch_after_many_lookups(kind, monkeypatch):
    monkeypatch.setattr(ai.assistant_library, "renderer_lines", lambda kind: ["a"] * 100)
    page = {"header": {"title": "Old"}}
    body = {"prompt": "Update title", "fullJson": True, "includeRenderer": True, "stepLookups": True}
    lookups = [({"calls": [{"name": "read_code", "query": str(i)}]}, "test") for i in range(1, 8)]
    patch = {"op": "replace", "path": "/header/title", "value": json.dumps("New")}
    model = Mock(side_effect=[*lookups, ({"edits": [patch], "summary": "Updated"}, "test")])
    monkeypatch.setattr(ai, "generate", model)
    for _ in lookups:
        step = ai.propose(page, kind, body)
        assert not step["finishLookups"]
        assert "config" not in step
        body.update(step)
    assert ai.propose(page, kind, body)["config"]["header"]["title"] == "New"
    assert page["header"]["title"] == "Old"


@pytest.mark.parametrize("page", [{"type": "Widget"}, {"elements": {}}])
def test_repair_incomplete_widget(monkeypatch, page):
    edits = [
        {"op": "add", "path": "/type", "value": json.dumps("widget")},
        {"op": "add", "path": "/widget", "value": json.dumps({"kind": "kpi", "sql": "SELECT 1 AS value"})},
    ]
    monkeypatch.setattr(ai, "generate", Mock(return_value=({"summary": "Initialised", "edits": edits}, "test")))
    result = ai.propose(page, "widget", {"prompt": "Initialise KPI", "fullJson": True})
    assert result["config"]["widget"]["kind"] == "kpi"
    with pytest.raises(ValueError, match="original page type"):
        ai.patch_page(page, [{"op": "add", "path": "/type", "value": "form"}], "widget")


def test_workbench_review_includes_only_bounded_diagnostics(monkeypatch):
    model = Mock(return_value=({"edits": [], "summary": "Check parent eligibility"}, "test"))
    monkeypatch.setattr(ai, "generate", model)
    errors = ["Parent unavailable", "x" * 600, "third", "private"]
    ai.propose(
        {"type": "workbench"},
        "workbench",
        {"prompt": "Fix", "fullJson": True, "renderCheck": {"errors": errors, "hasAlert": True, "rows": ["private"]}},
    )
    check = model.call_args.args[0]["renderCheck"]
    assert check["errors"] == ["Parent unavailable", "x" * 400, "third"]
    assert "private" not in json.dumps(check)
    layout = ai.assistant_library._layout(
        {"load_sql": "private", "form_structure": [{"name": "bom_id", "autoPopulateColumn": "bom_id"}]}
    )
    assert layout["loadedFields"] == {"bom_id": "bom_id"}
    assert "private" not in json.dumps(layout)


@pytest.mark.parametrize("model", ["gemini-3.1-flash-lite", "gpt-6-luna", "openai"])
def test_incomplete_turn_retries_with_same_draft_and_lookups(monkeypatch, model):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "test"
    answer = json.dumps({"summary": "Recovered", "edits": []})
    if not model.startswith("gemini"):
        first = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}}
        second = {
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": answer}]}],
        }
    else:
        first = {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "partial"}]}}]}
        second = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": answer}]}}]}
    post = Mock(return_value=Mock(status_code=200, json=Mock(side_effect=[first, second])))
    monkeypatch.setattr(ai.requests, "post", post)
    context = {"config": {"type": "workbench"}, "toolResults": [{"query": "bom_id"}]}
    result, _ = ai.generate(context, model)
    assert result["summary"] == "Recovered"
    assert post.call_count == 2
    for call, limit in zip(post.call_args_list, [8192, 16384]):
        data = call.kwargs["json"]
        assert str(limit) in json.dumps(data)
        assert json.loads(data.get("input") or data["contents"][0]["parts"][0]["text"]) == context


@pytest.mark.parametrize("reason,count", [("SAFETY", 1), ("MAX_TOKENS", 2), ("STOP", 2)])
def test_incomplete_diagnostic_and_retry_limits(monkeypatch, reason, count, caplog):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "private-key"
    result = {"candidates": [{"finishReason": reason, "content": {"parts": [{"text": "private-partial"}]}}]}
    post = Mock(return_value=Mock(status_code=200, json=lambda: result))
    monkeypatch.setattr(ai.requests, "post", post)
    with pytest.raises(ai.ProviderError, match="INVALID_JSON" if reason == "STOP" else reason) as exc:
        ai.generate({"prompt": "private-request"}, "gemini-3.1-flash-lite")
    assert post.call_count == count
    assert "private-" not in str(exc.value) + caplog.text


def test_workbench_validation_array_can_be_repaired():
    page = {"type": "workbench", "workbench": {"validation": [{"field": "bom_id"}]}}
    with pytest.raises(ValueError, match="one object"):
        ai.patch_page(page, [{"op": "add", "path": "/header", "value": {}}], "workbench")
    fixed = ai.patch_page(
        page,
        [{"op": "replace", "path": "/workbench/validation", "value": page["workbench"]["validation"][0]}],
        "workbench",
    )
    assert fixed["config"]["workbench"]["validation"]["field"] == "bom_id"


def test_compaction_preserves_draft_and_recent_code_and_can_refetch(monkeypatch):
    lib = ai.assistant_library
    context = {"type": "table", "config": {"title": "x" * 31000}, "prompt": "Fix validation"}
    entries = [
        {
            "name": "read_code",
            "query": str(i),
            "result": {str(i): "throw new Error('validation')", str(i + 1): "y" * 6100},
        }
        for i in range(1, 10)
    ]
    compact = lib.compact_history(context, entries)
    assert lib._size({**context, "toolResults": compact}) < 64000
    assert compact[-2:] == entries[-2:]
    assert compact[0]["compacted"] and "validation" in str(compact[0])
    assert not entries[0].get("compacted")
    assert lib.compact_history(context, compact) == compact
    monkeypatch.setattr(lib, "renderer_lines", lambda kind: ["complete source"])
    model = Mock(return_value=({"calls": [{"name": "read_code", "query": "1"}]}, "test"))
    response, _, _ = lib.run_with_tools(
        context, {"lookupResults": compact, "stepLookups": True, "includeRenderer": True}, None, model
    )
    assert response["lookupResults"][-1]["result"] == {1: "complete source"}
    assert sum(x["query"] == "1" for x in response["lookupResults"]) == 1
    assert model.call_args.args[0]["config"] == {"title": "x" * 31000}


def test_review_compaction_retains_api_and_form_contracts(monkeypatch):
    history = [
        {
            "name": "lookup_api",
            "query": "boms",
            "result": {"GET /api/boms": {"description": "x" * 3000}, "#/components/schemas/Bom": {}},
        },
        {
            "name": "inspect_page",
            "query": "bom_line_add",
            "result": {
                "type": "form",
                "parameters": {"bom_id": ["integer", True]},
                "layout": {"loadedFields": {"bom_id": "bom_id"}, "controls": ["x" * 3500]},
            },
        },
        {"name": "search_pages", "query": "bom", "result": {"pages": {"bom_lines": ["x" * 3000]}}},
    ]
    model = Mock(return_value=({"edits": [], "summary": "Reviewed"}, "test"))
    monkeypatch.setattr(ai, "generate", model)
    ai.propose(
        {"type": "workbench"},
        "workbench",
        {
            "prompt": "Review",
            "fullJson": True,
            "lookupResults": history,
            "compactLookups": True,
            "repairHistory": ["old", "mapping", "validation", "eligibility"],
        },
    )
    ctx = model.call_args.args[0]
    assert ctx["repairHistory"] == ["mapping", "validation", "eligibility"]
    assert ai.assistant_library._size(ctx["toolResults"]) < 1000
    api, form, pages = ctx["toolResults"]
    assert api["result"] == ["GET /api/boms"]
    assert form["result"]["loadedFields"] == {"bom_id": "bom_id"}
    assert pages["result"] == ["bom_lines"]


LINE_SPEC = {
    "paths": {"/api/inbound-orders/{inbound_order_id}/lines": {"post": {"requestBody": {"content": {
        "application/json": {"schema": {"$ref": "#/components/schemas/Line"}}}}}}},
    "components": {"schemas": {"Line": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "product_id": {"type": "string"},
                       "expected_quantity": {"type": "integer"}, "inbound_order_id": {"readOnly": True}},
        "required": ["expected_quantity", "id", "product_id"],
        "additionalProperties": False,
    }}},
}


def _line_form(mapping):
    return {
        "type": "Form",
        "form_layout": {"mode": "grid"},
        "parameters": {"po_number": {"type": "string", "default": ""}},
        "form_structure": [
            {"name": "txt_poid", "type": "text"},
            {"name": "txt_line", "type": "text"},
            {"name": "txt_product", "type": "text"},
            {"name": "txt_qty", "type": "number"},
            {"name": "add", "id": "add", "type": "button", "action": {"type": "request", "request": {
                "method": "POST", "url": "/api/inbound-orders/{order_id}/lines",
                "path_mapping": {"order_id": {"type": "form_field", "value": "txt_poid"}},
                "json_mapping": {k: {"type": "form_field", "value": v} for k, v in mapping.items()},
            }}},
        ],
    }


def test_check_actions_reports_missing_and_rejected_api_fields():
    lib = ai.assistant_library
    broken = _line_form({"sequence": "txt_line", "product_id": "txt_product", "expected_quantity": "txt_qty"})
    issues = lib.action_issues(lib.check_actions(broken, LINE_SPEC))
    assert any("missing required API fields: id" in i for i in issues)
    assert any("does not accept: sequence" in i for i in issues)
    fixed = _line_form({"id": "txt_line", "product_id": "txt_product", "expected_quantity": "txt_qty"})
    assert lib.action_issues(lib.check_actions(fixed, LINE_SPEC)) == []
    unknown = _line_form({"id": "txt_missing", "product_id": "txt_product", "expected_quantity": "txt_qty"})
    assert any("unknown form field 'txt_missing'" in i for i in lib.action_issues(lib.check_actions(unknown, LINE_SPEC)))


def test_preview_sql_reads_next_sequence_value_without_consuming():
    sql = ai.assistant_library.preview_safe_sql(
        "select nextval(format('%I.%I', s, n)::regclass) as a, nextval('engine.seq_x') as b, 'nextval(' as c"
    )
    assert "nextval(format" not in sql and "nextval('engine" not in sql
    assert "(format('%I.%I', s, n)::regclass)::regclass" in sql
    assert "('engine.seq_x')::regclass" in sql
    assert sql.count("pg_sequences") == 2


def test_read_models_finds_table_definitions():
    found = ai.assistant_library.read_models("inbound_order_lines")
    assert any("inbound_orderlines" in body for body in found.values())
    assert any("sequence_registry" in body for body in ai.assistant_library.read_models("sequence_registry").values())


def test_budget_follows_model_window(monkeypatch):
    lib = ai.assistant_library
    monkeypatch.delenv("WT_PAGE_AI_CONTEXT_TOKENS", raising=False)
    assert lib.context_chars("gpt-6-luna") > 2_000_000
    monkeypatch.setenv("WT_PAGE_AI_CONTEXT_TOKENS", "20000")
    assert lib.context_chars("gpt-6-luna") == lib.DEFAULT_BUDGET
    seen = []
    monkeypatch.delenv("WT_PAGE_AI_CONTEXT_TOKENS")
    monkeypatch.setattr(ai, "generate", lambda ctx, model: (seen.append(lib.budget()) or ({"summary": "ok", "edits": []}, "m")))
    ai.propose(_line_form({"id": "txt_line"}), "form", {"prompt": "x", "fullJson": True, "model": "gemini-3.5-flash-lite"})
    assert seen == [lib.context_chars("gemini-3.5-flash-lite")]
    assert lib.budget() == lib.DEFAULT_BUDGET


def test_unlimited_lookups_per_turn(monkeypatch):
    monkeypatch.setattr(ai.assistant_library, "renderer_lines", lambda kind: [f"line {i}" for i in range(20)])
    calls = {"calls": [{"name": "search_code", "query": f"line {i}"} for i in range(10)]}
    model = Mock(side_effect=[(calls, "t"), ({"summary": "ok", "edits": []}, "t")])
    _, _, trace = _lookup_steps({"type": "table"}, {"includeRenderer": True}, None, model)
    assert len(trace) == 10


def test_guard_rejects_breaking_working_actions_and_inbound_parameters(monkeypatch):
    working = _line_form({"id": "txt_line", "product_id": "txt_product", "expected_quantity": "txt_qty"})
    broken = json.loads(json.dumps(working))
    broken["form_structure"][4]["action"]["request"]["json_mapping"]["sequence"] = {"type": "form_field", "value": "txt_line"}
    monkeypatch.setattr(ai, "_openapi_spec", lambda: LINE_SPEC)
    with pytest.raises(ValueError, match="breaks a working action"):
        ai._guard_existing_behaviour(working, {"config": broken}, "form", {}, None, None)
    pages = {"po_lines": ("Lines", "table", {}, {"elements": {"table": {"buttons": {"b": {"link": {
        "link_page": "add_po_line", "parameters": {"po_number": {"type": "table_column", "value": "id"}}}}}}}})}
    dropped = json.loads(json.dumps(working))
    dropped["parameters"] = {}
    with pytest.raises(ValueError, match="parameters other pages pass"):
        ai._guard_existing_behaviour(working, {"config": dropped}, "form", {}, "add_po_line", pages)
    proposal = {"config": working}
    ai._guard_existing_behaviour(working, proposal, "form", {}, "add_po_line", pages)
    assert proposal["checks"] == []


def test_mixed_edits_and_lookups_become_a_notice_not_an_error(monkeypatch):
    monkeypatch.setattr(ai.assistant_library, "renderer_lines", lambda kind: ["foo"])
    mixed = {"calls": [{"name": "search_code", "query": "foo"}, {"name": "nope", "query": "x"}],
             "edits": [{"op": "replace", "path": "/a", "value": "1"}]}
    model = Mock(side_effect=[(mixed, "t"), ({"summary": "ok", "edits": []}, "t")])
    result, _, trace = _lookup_steps({"type": "table"}, {"includeRenderer": True}, None, model)
    assert result["summary"] == "ok" and trace == ["search_code · foo"]
    notices = [e["result"] for e in model.call_args.args[0]["toolResults"] if e["name"] == "designer_notice"]
    assert any("edits were NOT applied" in n for n in notices)
    assert any("Unknown or disabled lookup 'nope'" in n for n in notices)


def test_closed_lookups_keep_returned_edits():
    edits = [{"op": "replace", "path": "/a", "value": "1"}]
    model = Mock(return_value=({"calls": [{"name": "x", "query": "y"}], "edits": edits, "summary": "s"}, "t"))
    answer, _, _ = ai.assistant_library.run_with_tools({"type": "table"}, {}, None, model)
    assert answer["edits"] == edits and answer["calls"] == [] and model.call_count == 1


NOTE = '{"summary":"Looking","edits":[]}'
FINAL = '{"summary":"Final","edits":[]}'
LOOKUP = '{"summary":"Look","edits":[],"calls":[{"name":"x","query":"y"}]}'


def _openai_reply(*messages):
    return {"status": "completed", "output": [
        {"type": "message", "phase": phase, "content": [{"type": "output_text", "text": text}]} for phase, text in messages
    ]}


@pytest.mark.parametrize("messages, expected", [
    ([("commentary", "I will check the orders."), ("final_answer", FINAL)], "Final"),
    ([("commentary", NOTE), ("final_answer", FINAL)], "Final"),
    ([(None, "I will check the orders."), (None, FINAL)], "Final"),
    ([("final_answer", FINAL + "\n" + NOTE)], "Final"),
    ([("final_answer", FINAL + "\n\n{")], "Final"),
    ([("final_answer", '{"summary":"Two\nlines","edits":[]}')], "Two\nlines"),
    # An answer written alongside a lookup has not seen its result.
    ([("commentary", LOOKUP), ("final_answer", FINAL)], "Look"),
    ([("final_answer", LOOKUP + FINAL)], "Look"),
])
def test_an_openai_reply_in_several_parts_is_understood(monkeypatch, messages, expected):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "test"
    post = Mock(return_value=Mock(status_code=200, json=lambda: _openai_reply(*messages)))
    monkeypatch.setattr(ai.requests, "post", post)
    assert ai.generate({"config": {}}, "gpt-6-luna")[0]["summary"] == expected
    post.assert_called_once()


def test_an_unusable_reply_logs_its_shape_and_not_its_words(monkeypatch, caplog):
    database = MagicMock()
    monkeypatch.setattr(ai, "db", database)
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "test"
    reply = _openai_reply(("private-phase", "private-words {"), ("final_answer", '{"private-key": 1}'))
    monkeypatch.setattr(ai.requests, "post", Mock(return_value=Mock(status_code=200, json=lambda: reply)))
    with pytest.raises(ai.ProviderError, match="INVALID_JSON"):
        ai.generate({"config": {}}, "gpt-6-luna")
    assert "final_answer:18:1,none:15:1" in caplog.text and "private-" not in caplog.text
