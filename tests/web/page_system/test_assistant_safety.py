"""What the page designer may send to a provider, how keys are stored and how a run is limited."""

import json
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
from flask import Flask
from limits.storage import MemoryStorage
from sqlalchemy.exc import DBAPIError

from Web.admin import settings as settings_routes
from Web.page_system import assistant_library as lib
from Web.page_system import assistant_run, assistant_sql
from Web.page_system import page_assistant as ai
from Web.page_system.routes.configuration import config as routes
from Web.services import secret_settings

RUN_ID = "0123456789abcdef"


@pytest.fixture
def app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "first"
    with app.app_context():
        yield app


def make_run(limit=1000, storage=None, run_id=RUN_ID):
    return assistant_run.Run(storage or MemoryStorage(), 1, run_id, limit)


def database_error(code, message):
    return DBAPIError("SELECT", {}, SimpleNamespace(pgcode=code, diag=SimpleNamespace(message_primary=message)))


# --- Provider keys


def test_keys_are_encrypted_once_and_other_settings_are_untouched(app):
    stored = secret_settings.protect("google_api_key", " test-key ")
    assert "test-key" not in stored
    assert secret_settings.reveal("google_api_key", stored) == "test-key"
    assert secret_settings.protect("google_api_key", stored) == stored
    assert secret_settings.protect("company_name", "Acme") == "Acme"
    assert secret_settings.protect("google_api_key", "") == ""
    assert secret_settings.reveal("google_api_key", " older plain key ") == "older plain key"


def test_changed_secret_key_asks_for_the_key_again(app, monkeypatch):
    stored = secret_settings.protect("google_api_key", "test-key")
    app.config["SECRET_KEY"] = "second"
    with pytest.raises(secret_settings.SecretSettingError, match="Enter it again"):
        secret_settings.reveal("google_api_key", stored)
    database = MagicMock()
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = stored
    monkeypatch.setattr(ai, "db", database)
    with pytest.raises(ai.ProviderError, match="Enter it again"):
        ai.generate({}, "gemini-3.1-flash-lite")


def test_settings_route_never_returns_a_provider_key(app, monkeypatch):
    rows = [
        SimpleNamespace(key=key, value="visible", description=None, updated_at=None)
        for key in ("google_api_key", "company_name")
    ]
    database = MagicMock()
    database.session.query.return_value.order_by.return_value.all.return_value = rows
    monkeypatch.setattr(settings_routes, "db", database)
    view = settings_routes.gui_admin_settings
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    with app.test_request_context("/gui/admin/settings"):
        result = view()
    body = (result[0] if isinstance(result, tuple) else result).get_json()
    assert [s["value"] for s in body["settings"]] == [None, "visible"]


def test_a_request_containing_the_key_is_not_sent(app, monkeypatch):
    database = MagicMock()
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "test-key"
    monkeypatch.setattr(ai, "db", database)
    post = Mock()
    monkeypatch.setattr(ai.requests, "post", post)
    with pytest.raises(ai.ProviderError, match="was not sent") as exc:
        ai.generate({"config": {"note": "uses test-key"}}, "openai")
    assert "test-key" not in str(exc.value)
    post.assert_not_called()


# --- Database errors and form values


@pytest.mark.parametrize("code", ["22P02", "42P01", "42883", "P0001", None])
def test_errors_from_running_a_query_never_quote_postgres(code):
    result = assistant_sql.describe_error(database_error(code, 'relation "private-row" does not exist'))
    assert "private-row" not in json.dumps(result)


def test_browser_errors_are_cleaned_before_reaching_the_model(monkeypatch):
    model = Mock(return_value=({"edits": [], "summary": "ok"}, "test"))
    monkeypatch.setattr(ai, "generate", model)
    leak = 'invalid input syntax for type integer: "private-row"'
    ai.propose(
        {"type": "workbench"},
        "workbench",
        {"prompt": "Fix", "fullJson": True, "feedback": leak, "repairHistory": [leak], "renderCheck": {"errors": [leak]}},
    )
    sent = json.dumps(model.call_args.args[0])
    assert "private-row" not in sent and sent.count("value hidden") == 3


def test_form_preview_reports_filled_or_empty_only(monkeypatch):
    form = {
        "load_sql": "SELECT 1",
        "form_structure": [{"name": n, "autoPopulateColumn": n} for n in ("customer", "phone")],
    }
    row = {"customer": "Private Ltd", "phone": None}
    monkeypatch.setattr(lib, "_run_preview", lambda *a: (["customer", "phone"], row, set(), False))
    result = lib.preview_form(form, {"order_id": "SO-PRIVATE"})
    assert result["fields"] == {"customer": "filled", "phone": "empty"}
    assert result["parameters"] == {"order_id": "supplied"}
    monkeypatch.setattr(lib, "_run_preview", lambda *a: (["customer", "phone"], None, set(), False))
    missing = lib.preview_form(form, {"order_id": "SO-PRIVATE"})
    assert "private" not in json.dumps([result, missing]).lower()
    assert "order_id" in missing["issues"][0]


def test_guard_still_notices_a_field_that_stops_loading(monkeypatch):
    before, after = {"load_sql": "SELECT 1"}, {"load_sql": "SELECT 2"}
    states = {"SELECT 1": "filled", "SELECT 2": "empty"}
    monkeypatch.setattr(ai, "_openapi_spec", lambda: {})
    monkeypatch.setattr(lib, "preview_form", lambda c, v: {"fields": {"ref": states[c["load_sql"]]}, "issues": []})
    with pytest.raises(ValueError, match="ref"):
        ai._guard_existing_behaviour(before, {"config": after}, "form", {"pageParams": {}}, None, None)
    states["SELECT 2"] = "not checked"
    ai._guard_existing_behaviour(before, {"config": after}, "form", {"pageParams": {}}, None, None)


# --- Run limit


@pytest.mark.parametrize(
    "value,expected",
    [(None, 1_000_000), ("", 1_000_000), ("2,500,000", 2_500_000), ("0", 1_000_000), ("-5", 1_000_000), ("lots", 1_000_000)],
)
def test_limit_setting(value, expected):
    assert assistant_run.parse_limit(value) == expected


def test_run_counts_across_requests_and_refuses_past_the_limit():
    storage = MemoryStorage()
    make_run(storage=storage).reserve(700)
    make_run(storage=storage).settle(700, 600)
    again = make_run(storage=storage)
    assert again.remaining == 400
    with pytest.raises(assistant_run.RunLimitReached, match="1,000 tokens"):
        again.reserve(401)
    assert again.used == 600
    assert make_run(storage=storage, run_id="another-run-000001").used == 0


def test_parallel_requests_cannot_pass_the_limit_together():
    storage, accepted = MemoryStorage(), []

    def claim():
        try:
            make_run(storage=storage).reserve(300)
            accepted.append(1)
        except assistant_run.RunLimitReached:
            pass

    threads = [threading.Thread(target=claim) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(accepted) <= 3 and make_run(storage=storage).used == 300 * len(accepted)


@pytest.mark.parametrize("run_id", [None, "", "short", "x" * 65, "0123456789abcde:", 5])
def test_run_needs_a_valid_id(run_id):
    with pytest.raises(ValueError):
        make_run(run_id=run_id)


@pytest.mark.parametrize("model", ["gemini-3.1-flash-lite", "gpt-6-luna", "openai"])
def test_provider_usage_is_counted_for_each_attempt(app, monkeypatch, model):
    database = MagicMock()
    database.engine.connect.return_value.__enter__.return_value.scalar.return_value = "test-key"
    monkeypatch.setattr(ai, "db", database)
    text = json.dumps({"summary": "ok", "edits": []})
    if not model.startswith("gemini"):
        first = {"status": "incomplete", "usage": {"total_tokens": 900}}
        output = [{"type": "message", "content": [{"type": "output_text", "text": text}]}]
        second = {"status": "completed", "output": output, "usage": {"total_tokens": 1100}}
    else:
        first = {"candidates": [{"finishReason": "MAX_TOKENS"}], "usageMetadata": {"totalTokenCount": 900}}
        parts = {"parts": [{"text": text}]}
        second = {
            "candidates": [{"finishReason": "STOP", "content": parts}],
            "usageMetadata": {"totalTokenCount": 1100},
        }
    replies = [Mock(status_code=200, json=Mock(return_value=r)) for r in (first, second)]
    post = Mock(side_effect=replies)
    monkeypatch.setattr(ai.requests, "post", post)
    run = make_run(limit=100_000)
    with assistant_run.use(run):
        ai.generate({}, model)
    assert post.call_count == 2 and run.used == 2000

    post.side_effect = None
    post.return_value = Mock(status_code=429, json=Mock(return_value={}))
    with assistant_run.use(run), pytest.raises(ai.ProviderError):
        ai.generate({}, model)
    assert run.used == 2000

    post.side_effect = ai.requests.Timeout()
    with assistant_run.use(run), pytest.raises(ai.ProviderError):
        ai.generate({}, model)
    assert run.used > 2000

    calls = post.call_count
    with assistant_run.use(make_run(limit=100)), pytest.raises(assistant_run.RunLimitReached):
        ai.generate({}, model)
    assert post.call_count == calls


def test_route_requires_a_run_and_reports_the_limit(app, monkeypatch):
    page = SimpleNamespace(active=True, id=1, type="Table", name="orders")
    monkeypatch.setattr(routes, "get_page_by_name", lambda name: page)
    monkeypatch.setattr(routes, "_require_admin_for_page_edit", lambda page: None)
    monkeypatch.setattr(routes, "user_has_access_to_page", lambda page: True)
    monkeypatch.setattr(routes, "get_live_version", lambda page: SimpleNamespace(id=1))
    monkeypatch.setattr(routes, "db", MagicMock())
    provider = Mock()
    monkeypatch.setattr(ai, "propose", provider)
    body = {"version": 1, "action": "suggest", "config": {"type": "table"}, "prompt": "x"}
    monkeypatch.setattr(routes, "_assistant_run", lambda body: make_run(run_id=body.get("runId")))
    with app.test_request_context("/", method="POST", json=body):
        assert routes.gui_page_assistant.__wrapped__("orders")[1] == 409
    provider.assert_not_called()
    provider.side_effect = lambda *a, **k: assistant_run.current().reserve(5000)
    with app.test_request_context("/", method="POST", json={**body, "runId": RUN_ID}):
        response, status = routes.gui_page_assistant.__wrapped__("orders")
    assert status == 429 and "saved draft is intact" in response.get_json()["error"]
    provider.side_effect = lambda *a, **k: {"summary": "ok"}
    with app.test_request_context("/", method="POST", json={**body, "runId": RUN_ID}):
        assert routes.gui_page_assistant.__wrapped__("orders").get_json()["run"] == {"used": 0, "limit": 1000}


# --- Compaction


def test_lookups_are_compacted_earlier_as_the_run_is_spent():
    window = lib.context_chars("gemini-3.1-flash-lite")
    context = {"type": "table", "config": {}, "prompt": "x"}
    history = [{"name": "read_code", "query": str(i), "result": {"1": "y" * 20_000}} for i in range(8)]
    run = make_run(limit=1_000_000)

    def compacted():
        with assistant_run.use(run):
            working = assistant_run.working_chars(window, lib.DEFAULT_BUDGET)
        with lib.use_budget(working, window):
            return lib.compact_history(context, history)

    assert compacted() == history
    run.reserve(800_000)
    result = compacted()
    assert lib._size(result) < lib._size(history) / 2
    assert result[-1] == history[-1] and result[0]["compacted"]


def test_a_large_page_keeps_some_lookups_and_can_still_call_tools():
    context = {"type": "table", "config": {"x": "y" * 100_000}, "prompt": "x"}
    history = [{"name": "read_code", "query": "1", "result": {"1": "z" * 5000}}]
    with lib.use_budget(lib.DEFAULT_BUDGET, 2_000_000):
        assert lib.compact_history(context, history) == history


def test_run_finishes_instead_of_starting_lookups_near_the_limit(monkeypatch):
    seen = []

    def turn(context, model):
        seen.append(context)
        return {"summary": "ok", "edits": []}, "m"

    monkeypatch.setattr(ai, "generate", turn)
    # Otherwise this only passes where the interface has been built.
    monkeypatch.setattr(ai.assistant_library, "renderer_lines", lambda kind: ["foo"])
    body = {"prompt": "x", "fullJson": True, "includeRenderer": True, "stepLookups": True}
    run = make_run(limit=1_000_000)
    for used, tools in ((0, True), (950_000, False)):
        run.reserve(used) if used else None
        with assistant_run.use(run):
            ai.propose({"type": "workbench"}, "workbench", body)
        assert ("tools" in seen[-1]) is tools
