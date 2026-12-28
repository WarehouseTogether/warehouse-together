"""Agent pages: what an agent may see, what it takes to change something, and how a run ends."""

import json
from types import SimpleNamespace

import pytest
import requests
from flask import Flask, jsonify, request
from limits.storage import MemoryStorage

from Web.page_system import agent_log, agent_sources, agents, assistant_run, page_assistant
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.operations import build_initial_page_config
from Web.page_system.routes import agents as routes

FORM = {
    "header": {"title": "Put Order On Hold"},
    "parameters": {"order_id": {"type": "string", "required": True}},
    "load_sql": "SELECT * FROM wms.orders WHERE id = :order_id",
    "form_structure": [
        {"type": "text", "name": "customer", "label": "Customer", "readOnly": True},
        {"type": "textarea", "name": "reason", "label": "Reason", "required": True},
        {"type": "select", "name": "urgency", "label": "Urgency", "options": [{"value": "L", "label": "Low"}]},
        {"type": "password", "name": "pin", "label": "PIN"},
        {"type": "hidden", "name": "request_id"},
        {"type": "button", "id": "save", "button_label": "Hold", "action": {"type": "sql", "sql": "SELECT wms.hold_order(:order_id)"}},
        {"type": "button", "id": "open", "button_label": "Open", "action": {"type": "navigate", "on_success": {"navigate": {"page": "orders"}}}},
    ],
}
TABLE = {
    "sql": "SELECT id, status FROM wms.orders",
    "elements": {
        "table": {
            "columns": {"id": {"title": "Order", "type": "varchar"}, "status": {"title": "Status", "type": "varchar"}},
            "buttons": {
                "cancel": {
                    "title": "Cancel",
                    "disabled_when": {"source": "row", "field": "status", "op": "eq", "value": "SHIPPED"},
                    "disabled_reason": "Already shipped.",
                    "action": {"type": "sql", "selection": "single", "sql": "SELECT wms.cancel(:id)", "confirm": "Cancel {row.id}?"},
                }
            },
        }
    },
}


AGENT = {"agent": {"can_change": True, "can_open_handsets": True}}


def person(user_id=7, *roles):
    names = roles or ("operative",)
    return SimpleNamespace(
        id=user_id, is_authenticated=True, active=True, has_role=lambda name: name in names,
        roles=[SimpleNamespace(id=index, name=name) for index, name in enumerate(names, 1)],
    )


@pytest.fixture
def wms(monkeypatch):
    """The application behind the assistant, with one order in it."""
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "test"
    state = SimpleNamespace(
        order={"customer": "Acme", "request_id": "r1", "pin": "1234"}, rows=[{"id": "SO-1", "status": "NEW"}],
        version=1, sent=[], reply=(200, {"message": "Held."}), storage=MemoryStorage(), queries=[],
    )
    pages = {"order_hold": ("form", FORM), "orders": ("Table", TABLE), "admin_users": ("Table", TABLE), "logs": ("builtin", {})}

    def live(name):
        if name not in pages:
            return None, None, {}
        kind, config = pages[name]
        role = SimpleNamespace(id=1, name="operative")
        return SimpleNamespace(name=name, alias=name, type=kind, active=True, roles=[role]), SimpleNamespace(id=state.version), config

    def call(method, path, query=None, body=None):
        if method == "POST":
            state.sent.append((path, body))
            return (*state.reply, "agent-1")
        state.queries.append(query)
        if path.endswith("/form/load"):
            return 200, {"values": dict(state.order)}, "agent-1"
        return 200, {"data": state.rows, "recordsTotal": len(state.rows)}, "agent-1"

    monkeypatch.setattr(agents, "get_live_page_config", live)
    monkeypatch.setattr(agents, "_call", call)
    monkeypatch.setattr(agents, "_storage", lambda: state.storage)
    monkeypatch.setattr(agents, "db", SimpleNamespace(session=SimpleNamespace(rollback=lambda: None)))
    with app.app_context(), agents.use_agent("helper", AGENT):
        yield state


def hold(**values):
    return {"page": "order_hold", "button": "save", "params": {"order_id": "SO-1"}, "values": {"reason": "Waiting", **values}}


# --- Who and what


@pytest.mark.parametrize("page", ["admin_users", "logs", "missing"])
def test_administration_and_unknown_pages_are_refused_even_for_admins(wms, page):
    for tool in (agents.describe, agents.read, agents.prepare):
        with pytest.raises(agents.ToolError):
            tool({"page": page, "button": "cancel", "where": {"id": "SO-1"}}, person(1, "admin"))


def test_a_page_outside_the_users_groups_is_not_described(wms):
    outsider = person(3, "nobody")
    outsider.roles[0].id = 99
    with pytest.raises(agents.ToolError):
        agents.describe({"page": "orders"}, outsider)


def test_describe_leaves_out_sql_and_read_leaves_out_passwords(wms):
    view = agents.describe({"page": "order_hold"}, person())
    assert "SELECT" not in json.dumps(view)
    assert [action["button"] for action in view["actions"]] == ["save", "open"]
    assert "pin" not in agents.read({"page": "order_hold", "params": {"order_id": "SO-1"}}, person())["values"]


# --- Preparing


@pytest.mark.parametrize("values, problem", [
    ({"customer": "Me"}, "set by the page"), ({"request_id": "x"}, "set by the page"),
    ({"pin": "1"}, "entered by a person"), ({"urgency": "Z"}, "must be one of"),
    ({"nope": 1}, "Unknown fields"), ({"reason": ""}, "required"),
])
def test_values_the_page_would_not_accept_are_refused(wms, values, problem):
    with pytest.raises(agents.ToolError, match=problem):
        agents.prepare(hold(**values), person())
    assert not wms.sent


def test_the_card_shows_every_value_and_which_came_from_the_assistant(wms):
    card = agents.prepare(hold(urgency="L"), person())
    details = {item["label"]: item for item in card["details"]}
    assert details["Reason"]["from_assistant"] and details["Urgency"]["value"] == "Low"
    assert details["Customer"]["value"] == "Acme" and "from_assistant" not in details["Customer"]
    assert "PIN" not in details and not wms.sent


def test_rows_are_read_again_by_the_server_and_conditions_apply(wms):
    ask = {"page": "orders", "button": "cancel", "where": {"id": "SO-1"}}
    card = agents.prepare(ask, person())
    assert card["rows"] == [["SO-1", "NEW"]] and card["confirm"] == "Cancel SO-1?"
    wms.rows = [{"id": "SO-1", "status": "SHIPPED"}]
    with pytest.raises(agents.ToolError, match="Already shipped"):
        agents.prepare(ask, person())
    wms.rows = [{"id": "SO-1", "status": "NEW"}, {"id": "SO-2", "status": "NEW"}]
    with pytest.raises(agents.ToolError, match="exactly one"):
        agents.prepare(ask, person())
    with pytest.raises(agents.ToolError, match="Choose the rows"):
        agents.prepare({**ask, "where": {}}, person())


# --- Approving


def test_an_approval_works_once_with_exactly_the_values_shown(wms):
    token = agents.prepare(hold(), person())["token"]
    assert agents.commit(token, person())["done"] is True
    path, body = wms.sent[0]
    assert path == "/gui/page/order_hold/actions/save/execute"
    assert body["form_data"]["reason"] == "Waiting" and body["form_data"]["customer"] == "Acme"
    with pytest.raises(agents.ApprovalError, match="already been used"):
        agents.commit(token, person())
    assert len(wms.sent) == 1


def test_an_approval_is_refused_for_anyone_else_or_after_a_change(wms, monkeypatch):
    token = agents.prepare(hold(), person())["token"]
    with pytest.raises(agents.ApprovalError, match="another user"):
        agents.commit(token, person(8))
    with pytest.raises(agents.ApprovalError, match="not valid"):
        agents.commit(token[:-4] + "aaaa", person())
    wms.order["customer"] = "Someone else"
    with pytest.raises(agents.ApprovalError, match="has changed"):
        agents.commit(token, person())
    wms.order["customer"], wms.version = "Acme", 2
    with pytest.raises(agents.ApprovalError, match="has changed"):
        agents.commit(token, person())
    wms.version = 1
    monkeypatch.setattr(agents, "APPROVAL_SECONDS", -1)
    with pytest.raises(agents.ApprovalError, match="expired"):
        agents.commit(token, person())
    assert not wms.sent


def test_a_restart_cancels_approvals_when_used_ones_are_only_in_memory(wms, monkeypatch):
    token = agents.prepare(hold(), person())["token"]
    monkeypatch.setattr(agents, "PROCESS_ID", "after-restart")
    with pytest.raises(agents.ApprovalError, match="not valid"):
        agents.commit(token, person())


def test_a_number_the_page_draws_on_each_load_does_not_block_approval(wms, monkeypatch):
    monkeypatch.setitem(FORM, "load_sql", "SELECT nextval('wms.requests') AS request_id")
    draws = iter(range(100))
    monkeypatch.setattr(wms, "order", type("Order", (dict,), {"keys": lambda s: ["customer", "request_id"], "__getitem__": lambda s, k: next(draws) if k == "request_id" else "Acme"})())
    monkeypatch.setattr(agents, "_get", lambda *a, **k: {"values": {"customer": "Acme", "request_id": next(draws)}})
    token = agents.prepare(hold(), person())["token"]
    assert agents.commit(token, person())["done"] is True


def test_a_server_error_after_approval_is_never_reported_as_a_failure(wms):
    token = agents.prepare(hold(), person())["token"]
    wms.reply = (500, {"error": "Internal server error"})
    with pytest.raises(RuntimeError):
        agents.commit(token, person())


def test_database_text_is_not_passed_on():
    text = '(psycopg2.errors.X) Key (email)=(a@b.c) [SQL: UPDATE ...]'
    assert agents._problem({"error": text}) == "The application could not do that."
    assert agents._problem({"error": "UOM EA is in use."}) == "UOM EA is in use."


# --- The conversation


@pytest.fixture
def talk(wms, monkeypatch):
    seen = []

    def start(*answers):
        replies = iter(answers)

        def complete(content, instructions, schema, model, access, valid, **_):
            seen.append((json.loads(content), instructions))
            return next(replies), model

        monkeypatch.setattr(page_assistant, "complete", complete)
        monkeypatch.setattr(page_assistant, "provider_key", lambda model: ("key", "setting", "provider"))
        return seen

    return start


def call(name, **arguments):
    return {"name": name, "arguments": json.dumps(arguments)}


def ask(**body):
    return agents.step({"messages": [{"role": "user", "text": "Hold SO-1"}], **body}, person())


def test_the_model_has_no_way_to_approve(wms, talk):
    assert not {"commit", "approve"} & set(agents.TOOLS)
    talk({"status": "done", "reply": "", "calls": [call("commit", token="x")]}, {"status": "done", "reply": "", "calls": [call("prepare", **hold())]})
    assert "error" in ask()["history"][0]["result"]
    answer = ask()
    token = answer["approval"]["token"]
    assert token and token not in json.dumps(answer["history"]) and not wms.sent


def test_one_change_at_a_time_and_no_repeat_of_a_failed_call(wms, talk):
    failing = call("describe", page="missing")
    talk({"status": "done", "reply": "", "calls": [call("prepare", **hold()), call("prepare", **hold())]}, {"status": "done", "reply": "", "calls": [failing]}, {"status": "done", "reply": "", "calls": [failing]})
    assert "One change at a time" in ask()["history"][1]["result"]["error"]
    first = ask()
    assert first["activity"] == [{"tool": "describe", "about": "missing", "failed": True}]
    assert "already failed" in ask(history=first["history"])["history"][-1]["result"]["error"]


def test_decisions_are_always_sent_even_when_lookups_are_compacted(wms, talk):
    seen = talk({"status": "done", "reply": "Done", "calls": []})
    history = [{"name": "read", "query": str(n), "result": {"rows": ["x" * 4000]}} for n in range(200)]
    with assistant_run.use(assistant_run.Run(wms.storage, 7, "a" * 32)):
        answer = ask(history=history, decisions=[{"decision": "done", "asked": {"action": "Hold"}}])
    assert seen[0][0]["decisions"][0]["decision"] == "done"
    assert len(json.dumps(answer["history"])) < len(json.dumps(history)) and answer["done"]


def test_a_nearly_spent_run_answers_without_tools(wms, talk):
    seen = talk({"status": "done", "reply": "Here is what I found", "calls": [call("find", words="x")]})
    run = assistant_run.Run(wms.storage, 7, "a" * 32, 1000)
    run.reserve(990)
    with assistant_run.use(run):
        answer = ask()
    assert "tools" not in seen[0][0] and answer["done"] and answer["history"] == []


def test_the_pages_own_instructions_and_guides_are_offered(wms, talk):
    seen = talk({"status": "done", "reply": "Hi", "calls": []})
    own = {"returns": {"description": "Handle a return.", "text": "Ask for the RMA."}}
    with agents.use_agent("returns_desk", {"agent": {"instructions": "Call orders jobs.", "guides": own}}):
        ask()
        assert "Call orders jobs." in seen[0][1] and agents.guide({"name": "returns"}, person())["guide"] == "Ask for the RMA."
        assert {"returns", "late_and_stuck_orders"} <= set(agents.guides())
        for name, (about, body) in agents.guides().items():
            assert name in seen[0][1] and body not in seen[0][1] and about and body


def test_long_results_drop_whole_rows():
    short = agents._limit({"total": 9, "rows": [{"a": "x" * 100}] * 9}, 700)
    assert 0 < len(short["rows"]) < 9 and short["total"] == 9 and "first" in short["note"]


def test_calls_go_through_the_application_as_the_same_user():
    app = Flask(__name__)

    @app.route("/echo", methods=["POST"])
    def echo():
        return jsonify(cookie=request.headers.get("Cookie"), csrf=request.headers.get("X-CSRFToken"),
                       audit=request.headers.get("X-Request-Id"), body=request.get_json())

    with app.test_request_context(headers={"Cookie": "session=abc", "X-CSRFToken": "t", "X-Request-Id": "mine"}):
        status, data, request_id = agents._call("POST", "/echo", {}, {"a": 1})
        assert request.path == "/"
    assert status == 200 and data == {"cookie": "session=abc", "csrf": "t", "audit": request_id, "body": {"a": 1}}
    assert request_id.startswith("agent-")


# --- What one agent page may do


def test_an_agent_that_may_not_change_anything_cannot_prepare_or_commit(wms, talk):
    token = agents.prepare(hold(), person())["token"]
    seen = talk({"status": "working", "reply": "", "calls": [call("prepare", **hold())]})
    with agents.use_agent("helper", {"agent": {}}):
        answer = ask()
        assert not {"prepare", "handset"} & set(seen[0][0]["tools"]) and answer["approval"] is None
        with pytest.raises(agents.ToolError):
            agents.prepare(hold(), person())
        with pytest.raises(agents.ApprovalError, match="no longer"):
            agents.commit(token, person())
    with agents.use_agent("another", AGENT), pytest.raises(agents.ApprovalError):
        agents.commit(token, person())
    assert not wms.sent


def test_an_agent_only_sees_the_pages_it_names(wms):
    with agents.use_agent("helper", {"agent": {"pages": ["orders", "admin_users"]}}):
        assert agents.describe({"page": "orders"}, person())["page"] == "orders"
        for page in ("order_hold", "admin_users"):
            with pytest.raises(agents.ToolError):
                agents.describe({"page": page}, person(1, "admin"))


def test_only_declared_page_parameters_reach_the_agent(wms, talk):
    seen = talk({"status": "done", "reply": "Hi", "calls": []})
    with agents.use_agent("helper", {"parameters": {"order_id": {"type": "string"}}, "agent": {}}):
        ask(params={"order_id": "SO-1", "other": "x"})
    assert seen[0][0]["openedWith"] == {"order_id": "SO-1"}


def test_new_agent_pages_are_publishable_and_mistakes_are_named():
    config = build_initial_page_config("AI Agent", "Helper")
    assert ConfigValidator.validate_config(config, "agent") == (True, [])
    config["agent"] = {"can_change": "yes", "pages": [], "model": "x", "token_limit": 0, "guides": {"A b": {}}, "colour": 1}
    problems = " ".join(ConfigValidator.validate_config(config, "agent")[1])
    for name in ("can_change", "pages", "model", "token_limit", "guides", "colour"):
        assert f"agent.{name}" in problems


def test_instructions_are_not_shown_to_people_who_cannot_edit_the_page():
    shown = agents.public_config({"agent": {"instructions": "secret", "guides": {}, "pages": ["x"], "examples": ["Hi"]}})
    assert shown["agent"] == {"examples": ["Hi"]}


# --- Runs that used to stall


def test_a_column_given_as_a_parameter_says_where_it_belongs(wms):
    with pytest.raises(agents.ToolError, match="Put it in where"):
        agents.read({"page": "orders", "params": {"status": "NEW"}}, person())


def test_limit_and_sort_put_in_params_still_work():
    given = {"page": "orders", "params": {"limit": 50, "sort": "due", "order_id": "SO-1"}, "sort": "name"}
    lifted = agents._lifted(given, {"parameters": {"order_id": {}}})
    assert lifted == {"page": "orders", "params": {"order_id": "SO-1"}, "limit": 50, "sort": "name"}
    # A page's own parameter of that name stays one.
    assert agents._lifted(given, {"parameters": {"limit": {}}})["params"] == {"limit": 50, "order_id": "SO-1"}


def test_a_page_is_read_when_limit_and_sort_are_in_params(wms, monkeypatch):
    seen = {}
    monkeypatch.setattr(agents, "_rows", lambda page, config, params, **options: (seen.update(options, params=params), ([], 0))[1])
    agents.read({"page": "orders", "params": {"limit": 50, "sort": "status"}}, person())
    assert seen["limit"] == 50 and seen["sort"] == "status" and set(seen["params"]) == {"timezone"}


def test_ranges_become_the_pages_own_filters():
    config = {"elements": {"table": {"columns": {"due": {"type": "timestamptz"}, "qty": {"type": "int8"}, "name": {"type": "text"}}}}}
    filters = agents._filters({"due": {"from": "2026-01-01", "to": "2026-01-31"}, "qty": {"more_than": 0}, "name": {"contains": "ab"}}, config)
    assert [c["type"] for c in filters["due"]["conditions"]] == ["on-or-after", "on-or-before"] and filters["due"]["operator"] == "and"
    assert filters["qty"]["conditions"] == [{"type": "more-than", "value": "0"}]
    assert filters["name"]["conditions"] == [{"type": "is-like", "value": "ab"}]
    for bad in ({"due": {"contains": "2026"}}, {"name": {"from": "a"}}, {"qty": {}}):
        with pytest.raises(agents.ToolError):
            agents._filters(bad, config)


def test_a_search_the_page_would_ignore_is_refused(wms):
    with pytest.raises(agents.ToolError, match="no search box"):
        agents.read({"page": "orders", "search": "SO-1"}, person())


def test_a_promise_without_a_call_carries_on_but_not_for_ever(wms, talk):
    promise = {"status": "working", "reply": "I am checking.", "calls": []}
    talk(promise, promise, promise)
    first = ask()
    second = ask(history=first["history"])
    assert not first["done"] and not second["done"] and first["activity"] == []
    assert ask(history=second["history"])["done"]


def test_an_empty_answer_ends_with_an_error_rather_than_a_loop(wms, talk):
    empty = {"status": "done", "reply": " ", "calls": []}
    talk(empty, empty, empty)
    history = ask(history=ask()["history"])["history"]
    with pytest.raises(ValueError, match="did not give an answer"):
        ask(history=history)


def test_repeated_failures_make_it_stop_and_explain(wms, talk):
    seen = talk({"status": "done", "reply": "I could not open it.", "calls": []})
    history = [{"name": "read", "query": str(n), "result": {"error": "No"}} for n in range(agents.MAX_FAILURES)]
    assert ask(history=history)["done"]
    assert "tools" not in seen[0][0] and "all failed" in seen[0][1]


def test_a_provider_that_does_not_answer_is_asked_once_more_and_then_reported(monkeypatch):
    waits, answers = [], [requests.Timeout(), None]

    def post(url, timeout, **_):
        waits.append(timeout[1])
        outcome = answers.pop(0) if answers else requests.Timeout()
        if isinstance(outcome, Exception):
            raise outcome
        text = json.dumps({"reply": "Hi", "calls": []})
        body = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": text}]}}]}
        return SimpleNamespace(status_code=200, json=lambda: body)

    monkeypatch.setattr(page_assistant.requests, "post", post)
    def go():
        return page_assistant.complete("{}", "", {}, "gemini-3.1-flash-lite", ("key", "s", "Google"), lambda a: True, wait=40, waits=2)

    assert go()[0]["reply"] == "Hi" and waits == [40, 40]
    with pytest.raises(page_assistant.ProviderError, match="timed out"):
        go()
    assert len(waits) == 4


# --- The routes and the log


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config.update(SECRET_KEY="test", TESTING=True, LOGIN_DISABLED=True)
    log = []
    page = SimpleNamespace(name="helper", type="agent")
    monkeypatch.setattr(routes, "current_user", person())
    monkeypatch.setattr(routes, "check_page_access", lambda name: ({"page": page, "config": AGENT}, None))
    monkeypatch.setattr(routes, "_assistant_run", lambda body, lower: SimpleNamespace(used=5, limit=10, summary=dict))
    monkeypatch.setattr(agent_log, "start", lambda *args, **kwargs: log.append(["start", args, kwargs]) or 1)
    monkeypatch.setattr(agent_log, "finish", lambda row, status, **kwargs: log.append([status, kwargs]))
    app.register_blueprint(routes.agents_bp)
    return SimpleNamespace(http=app.test_client(), log=log, page=page)


def send(client, action="step", **body):
    base = {"conversationId": "c" * 32, "runId": "r" * 32, "messages": [{"role": "user", "text": "Hi"}]}
    return client.http.post(f"/gui/page/helper/agent/{action}", json={**base, **body})


def test_every_step_is_logged_before_and_after_the_model_is_called(client, monkeypatch):
    answer = {"reply": "Hello", "history": [], "activity": [], "approval": None, "asking": None, "done": True, "calls": []}
    monkeypatch.setattr(agents, "step", lambda body, user: client.log.append("model") or dict(answer))
    assert "calls" not in send(client).get_json()
    assert [entry if isinstance(entry, str) else entry[0] for entry in client.log] == ["start", "model", "ANSWERED"]
    assert "Hi" in client.log[0][1]


@pytest.mark.parametrize("error, status", [
    (page_assistant.ProviderError("Google timed out."), 503), (ValueError("Too long."), 400), (KeyError("x"), 500),
])
def test_a_failed_step_is_logged_and_always_answered(client, monkeypatch, error, status):
    def step(body, user):
        raise error

    monkeypatch.setattr(agents, "step", step)
    monkeypatch.setattr(routes, "db", SimpleNamespace(session=SimpleNamespace(rollback=lambda: None)))
    response = send(client)
    assert response.status_code == status and response.get_json()["error"]
    assert client.log[-1][0] == "FAILED" and client.log[-1][1]["error"]


def test_other_page_types_and_unknown_conversations_are_refused(client):
    assert send(client, conversationId="x").status_code == 409
    client.page.type = "Table"
    assert send(client).status_code == 400 and not client.log


def test_a_log_that_cannot_be_written_never_stops_the_agent(monkeypatch):
    monkeypatch.setattr(agent_log, "db", SimpleNamespace(engine=None))
    assert agent_log.start("STEP", "helper", 1, "c" * 32) is None
    agent_log.finish(1, "ANSWERED", reply="x")


# --- Agents asking agents


@pytest.fixture
def team(wms, monkeypatch):
    """Three more agents: one anyone here can open, one for administrators, and one that is switched off for this user."""
    def page(number, name):
        return SimpleNamespace(id=number, name=name, alias=name.title(), roles=[])

    pages = [page(1, "helper"), page(2, "orders_desk"), page(3, "admin_desk"), page(4, "private_desk")]
    query = SimpleNamespace(options=lambda *_: query, filter_by=lambda **_: query, order_by=lambda *_: pages)
    monkeypatch.setattr(agents, "Pages", SimpleNamespace(query=query, roles=None, name=None))
    monkeypatch.setattr(agents, "selectinload", lambda *_: None)
    monkeypatch.setattr(agents, "user_has_access_to_page", lambda page, user: page.name != "private_desk")


ASKING = {"agent": {"can_ask": True}}


def test_an_agent_can_ask_only_agents_the_user_can_open(team, talk):
    seen = talk({"status": "working", "reply": "", "calls": [call("ask", agent="orders_desk", message="Hold SO-1")]})
    with agents.use_agent("helper", ASKING):
        answer = ask()
        assert answer["asking"] == {"kind": "agent", "agent": "orders_desk", "title": "Orders_Desk", "message": "Hold SO-1"}
        assert not answer["done"] and answer["history"][-1]["result"] == {"waiting_for_agent": "orders_desk"}
        assert [a["agent"] for a in seen[0][0]["agents"]] == ["orders_desk"]
        for name in ("helper", "admin_desk", "private_desk", "nobody"):
            with pytest.raises(agents.ToolError):
                agents.ask({"agent": name, "message": "Hi"}, person(1, "admin"))
    with agents.use_agent("helper", {"agent": {"can_ask": ["another"]}}), pytest.raises(agents.ToolError):
        agents.ask({"agent": "orders_desk", "message": "Hi"}, person())


def test_agents_cannot_go_round_in_circles_or_on_for_ever(team, talk):
    seen = talk({"status": "done", "reply": "Hi", "calls": []}, {"status": "done", "reply": "Hi", "calls": []})
    with agents.use_agent("helper", ASKING, ["orders_desk"]):
        ask()
    assert "ask" not in seen[0][0]["tools"] and "agents" not in seen[0][0]
    assert "orders_desk, is talking to you" in seen[0][1]
    with agents.use_agent("helper", ASKING, ["first", "second"]):
        ask()
    assert "ask" not in seen[1][0]["tools"]


def test_one_question_or_change_at_a_time(team, talk):
    talk({"status": "working", "reply": "", "calls": [call("ask", agent="orders_desk", message="Hi"), call("prepare", **hold())]})
    with agents.use_agent("helper", {"agent": {"can_ask": True, "can_change": True}}):
        answer = ask()
    assert answer["asking"] and answer["approval"] is None and "One change" in answer["history"][-1]["result"]["error"]


def test_a_chain_the_agents_settings_do_not_allow_is_refused(client, monkeypatch):
    settings = {"helper": {}, "asker": {"can_ask": ["helper"], "token_limit": 7}, "other": {"can_ask": ["asker"]}, "quiet": {}}
    limits = []
    monkeypatch.setattr(routes, "check_page_access", lambda name: (
        {"page": SimpleNamespace(name=name, type="agent"), "config": {"agent": settings[name]}}, None,
    ))
    monkeypatch.setattr(routes, "_assistant_run", lambda body, lower: limits.append(lower) or SimpleNamespace(used=5, limit=10, summary=dict))
    answer = {"reply": "Hello", "history": [], "activity": [], "approval": None, "asking": None, "done": True, "calls": []}
    monkeypatch.setattr(agents, "step", lambda body, user: dict(answer))
    assert send(client, chain=["asker"]).status_code == 200
    # The limit of the agent the user is talking to applies, and the log says who asked.
    assert limits == [7] and client.log[0][1][-1] == "asker"
    for chain in (["quiet"], ["other"], ["asker", "quiet"], ["other", "asker", "helper"], "asker", [1]):
        assert send(client, chain=chain).status_code == 409


def test_a_change_put_off_until_later_can_be_made_next(wms, talk):
    """Preparing several at once used to block every one after the first as already failed."""
    second = call("prepare", **hold(reason="Second"))
    talk({"status": "working", "reply": "", "calls": [call("prepare", **hold()), second]}, {"status": "working", "reply": "", "calls": [second]})
    first = ask()
    assert not first["activity"][1]["failed"]
    assert ask(history=first["history"])["approval"]


def test_only_changes_the_page_does_not_ask_about_can_be_always_allowed(wms):
    assert agents.prepare(hold(), person())["always"]["key"] == "page:order_hold:save"
    assert "always" not in agents.prepare({"page": "orders", "button": "cancel", "where": {"id": "SO-1"}}, person())


# --- The API, the database and the code

SPEC = {
    "paths": {
        "/api/orders/{order_id}": {
            "get": {"tags": ["orders"], "summary": "Get an order", "parameters": [{"in": "query", "name": "lines", "schema": {"type": "string"}}]},
            "patch": {"tags": ["orders"], "summary": "Change an order.", "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Order"}}}}},
            "delete": {"tags": ["orders"], "summary": "Remove an order"},
        },
        "/api/tasks/priorities": {"post": {"tags": ["tasks"], "summary": "Update many task priorities", "requestBody": {"content": {"application/json": {"schema": {
            "type": "object", "required": ["task_ids"], "properties": {"task_ids": {"type": "array", "items": {"type": "integer"}}, "priority": {"type": "integer"}}}}}}}},
        "/api/users/{user_id}": {"delete": {"tags": ["users"], "summary": "Remove a user"}, "get": {"tags": ["users"]}},
    },
    "components": {"schemas": {"Order": {"type": "object", "properties": {"priority": {"type": "integer"}, "id": {"type": "string", "readOnly": True}}}}},
}
EVERYTHING = {"agent": {switch: True for switch in agents.SWITCHES}}


@pytest.fixture
def api(wms, monkeypatch):
    from flask import current_app

    app = current_app._get_current_object()
    app.extensions["designer_openapi"] = lambda: SPEC
    for rule, methods in (("/api/orders/<string:order_id>", ["GET", "PATCH", "DELETE"]), ("/api/tasks/priorities", ["POST"]),
                          ("/api/users/<int:user_id>", ["GET", "DELETE"])):
        app.add_url_rule(rule, rule, lambda **_: "", methods=methods)
    state = SimpleNamespace(record={"id": "SO-1", "priority": 5}, sent=[], reply=(200, {"message": "Changed."}))

    def respond(method, path, query=None, body=None):
        if method == "GET":
            return 200, {"data": dict(state.record)}, "agent-1"
        state.sent.append((method, path, body))
        return (*state.reply, "agent-1")

    monkeypatch.setattr(agents, "_call", respond)
    with app.test_request_context(), agents.use_agent("helper", EVERYTHING):
        yield state


def change_order(**body):
    return {"method": "PATCH", "path": "/api/orders/SO-1", "body": body}


def test_the_api_is_found_by_what_it_does_and_leaves_out_administration(api):
    found = agents.find_api({"words": "task priorities"}, person())["operations"]
    assert found[0]["path"] == "/api/tasks/priorities"
    assert found[0]["body"] == {"task_ids (required)": ["integer"], "priority": "integer"}
    assert not agents.find_api({"words": "user"}, person())["operations"]


def test_api_reads_run_at_once_and_changes_wait_for_the_user(api):
    assert agents.call_api({"path": "/api/orders/SO-1"}, person())["data"]["priority"] == 5
    card = agents.call_api(change_order(priority=9), person())
    assert not api.sent and card["title"] == "PATCH /api/orders/SO-1"
    assert card["details"] == [{"label": "priority", "value": "9", "from_assistant": True, "before": "5"}]
    assert agents.commit(card["token"], person())["done"]
    assert api.sent == [("PATCH", "/api/orders/SO-1", {"priority": 9})]
    with pytest.raises(agents.ApprovalError, match="already been used"):
        agents.commit(card["token"], person())


def test_an_api_change_is_refused_if_the_record_moved_on_or_it_is_someone_elses(api):
    card = agents.call_api(change_order(priority=9), person())
    with pytest.raises(agents.ApprovalError, match="another user"):
        agents.commit(card["token"], person(8))
    api.record["priority"] = 6
    with pytest.raises(agents.ApprovalError, match="has changed"):
        agents.commit(card["token"], person())
    assert not api.sent


@pytest.mark.parametrize("arguments, problem", [
    ({"method": "DELETE", "path": "/api/users/1"}, "not available"), ({"path": "/api/users/1"}, "not available"),
    ({"path": "/api/orders/x/../../users/1"}, "path alone"), ({"path": "/api/orders/x%2Fcancel"}, "path alone"),
    ({"path": "/gui/page/x"}, "path alone"), ({"path": "/api/orders/SO-1?lines=1"}, "path alone"), ({"path": "/api/nothing"}, "There is no"),
    ({"path": "/api/orders/SO-1", "query": {"x": 1}}, "Unknown query"), (change_order(colour="red"), "does not take"),
    (change_order(id="SO-2"), "does not take"), ({"method": "POST", "path": "/api/tasks/priorities", "body": {"priority": 1}}, "missing: task_ids"),
])
def test_calls_outside_the_published_api_or_its_fields_are_refused(api, arguments, problem):
    with pytest.raises(agents.ToolError, match=problem):
        agents.call_api(arguments, person(1, "admin"))
    assert not api.sent


def test_the_card_shows_everything_that_would_be_sent_or_nothing_is(api):
    body = {"method": "POST", "path": "/api/tasks/priorities", "body": {"task_ids": list(range(1000)), "priority": 80}}
    assert "999" in agents.call_api(body, person())["details"][0]["value"]
    body["body"]["task_ids"] = list(range(9000))
    with pytest.raises(agents.ToolError, match="too long"):
        agents.call_api(body, person())


def test_removing_something_is_never_always_allowed(api):
    assert agents.call_api(change_order(priority=9), person())["always"]["key"] == "api:PATCH:/api/orders/{order_id}"
    assert "always" not in agents.call_api({"method": "DELETE", "path": "/api/orders/SO-1"}, person())


def test_an_agent_that_may_not_change_anything_only_reads_the_api(api):
    with agents.use_agent("reader", {"agent": {"can_use_api": True}}):
        assert agents.call_api({"path": "/api/orders/SO-1"}, person())["data"]
        with pytest.raises(agents.ToolError, match="Only GET"):
            agents.call_api(change_order(priority=9), person())


def test_the_database_and_code_are_for_administrators_whatever_the_page_says(api):
    assert {"query", "schema", "code"} <= set(agents._tools(person(1, "admin")))
    assert not {"query", "schema", "code"} & set(agents._tools(person()))
    for tool in (agents.query, agents.schema, agents.code):
        with pytest.raises(agents.ToolError, match="not available"):
            tool({"sql": "SELECT 1", "words": "orders"}, person())


@pytest.mark.parametrize("file", [
    ".env", "Web/config.py", "private/docs/ai-strategy.md", "../../etc/passwd", "/etc/passwd", "Web/../.env", "CLAUDE.md",
    "Web/static/neo/index.html", "Web/page_system",
])
def test_settings_and_private_files_are_not_code(file):
    with pytest.raises(agents.ToolError, match="no such file"):
        agent_sources.code({"file": file})


def test_code_is_found_by_its_words_then_read():
    found = agent_sources.code({"words": "def reads_private_data"})["files"][0]
    assert found["file"] == "Web/page_system/assistant_sql.py"
    line = min(found["lines"])
    assert "reads_private_data" in agent_sources.code({"file": found["file"], "from": line})["text"].splitlines()[0]


# --- Looking for another way

SCREEN = """
await http.get<Wave>(`/api/orders/${encodeURIComponent(id)}`)
await http.patch<{ ok: boolean; id: string }>(
  `/api/orders/${id}?expand=lines`, body)
const url = '/api/tasks/priorities'
await http.get('/wave_management/api/profiles')
"""


@pytest.fixture
def screen(api, monkeypatch):
    lines = {"wave_order_selection": SCREEN.splitlines(), "label": []}
    monkeypatch.setattr(agent_sources.assistant_library, "renderer_lines", lambda kind: lines[kind])
    known = agents.get_live_page_config
    role = SimpleNamespace(id=1, name="operative")

    def live(name):
        if name not in ("manage_wave", "custom", "labels"):
            return known(name)
        kind = {"manage_wave": "wave_order_selection", "labels": "label"}.get(name, "something_new")
        return SimpleNamespace(name=name, alias=name, type=kind, active=True, roles=[role]), SimpleNamespace(id=1), {}

    monkeypatch.setattr(agents, "get_live_page_config", live)


def test_a_screen_it_cannot_press_says_which_operations_do_the_same_work(screen):
    view = agents.describe({"page": "manage_wave"}, person())
    # A delete at the same address is not something this screen does. An address kept in a variable could be any call.
    assert [(o["method"], o["path"]) for o in view["operations"]] == [
        ("GET", "/api/orders/{order_id}"), ("PATCH", "/api/orders/{order_id}"), ("POST", "/api/tasks/priorities")]
    assert view["operations"][1]["body"] == {"priority": "integer"} and "call_api" in view["note"]


@pytest.mark.parametrize("page", ["labels", "custom"])
def test_a_screen_with_no_known_operations_sends_it_to_look_for_one(screen, page):
    view = agents.describe({"page": page}, person())
    assert "operations" not in view and "find_api" in view["note"]
    with pytest.raises(agents.ToolError, match="find_api"):
        agents.read({"page": page}, person())


def test_without_the_api_a_screen_is_only_linked_to(screen):
    with agents.use_agent("helper", AGENT):
        view = agents.describe({"page": "manage_wave"}, person())
    assert "operations" not in view and "api" not in view["note"].lower() and "link" in view["note"]


def run_of(state, letter="a"):
    return assistant_run.use(assistant_run.Run(state, 7, letter * 32))


NO = {"status": "done", "reply": "I can’t add orders to a wave from here.", "calls": []}
BLOCKED = {"status": "blocked", "reply": "Nada que hacer.", "calls": []}


@pytest.mark.parametrize("answer", [NO, BLOCKED])
def test_giving_up_without_looking_at_the_api_is_questioned_once(api, talk, answer):
    seen, storage = talk(answer, answer, answer), MemoryStorage()
    with run_of(storage):
        first = ask()
        assert not first["done"] and not first["reply"] and "find_api" in first["history"][-1]["result"]["error"]
        assert ask(history=first["history"])["done"]
    assert len(seen) == 2
    # A new request is a new chance, whatever was said before.
    with run_of(storage, "b"):
        assert not ask(history=first["history"])["done"]


def test_giving_up_after_looking_is_accepted(api, talk):
    talk({"status": "working", "reply": "", "calls": [call("find_api", words="nothing like this")]}, NO)
    with run_of(MemoryStorage()):
        assert ask(history=ask()["history"])["done"]


def test_an_ordinary_answer_or_an_agent_that_cannot_change_things_is_not_questioned(api, talk):
    talk({"status": "done", "reply": "SO-1 is on hold.", "calls": []}, NO, NO)
    with run_of(MemoryStorage()):
        assert ask()["done"]
        for config in ({"agent": {"can_use_api": True}}, AGENT):
            with agents.use_agent("reader", config):
                assert ask()["done"]


def test_every_operation_an_agent_can_use_to_change_something_is_described():
    """An operation with no description is one an agent will not find or understand."""
    from Web.api.surface import partition_spec
    from Web.app import app

    paths = partition_spec(app.extensions["designer_openapi"](), public=True)["paths"]
    missing = [
        f"{method.upper()} {path}" for path, operations in paths.items() for method, operation in operations.items()
        if method in ("post", "put", "patch", "delete") and not operation.get("summary")
    ]
    assert not missing


def test_the_wave_screens_own_source_gives_its_operations():
    from pathlib import Path

    source = Path(agent_sources.ROOT, "gui/src/modules/WaveOrderSelection.tsx").read_text(encoding="utf-8")
    from Web.api.surface import partition_spec
    from Web.app import app

    spec = partition_spec(app.extensions["designer_openapi"](), public=True)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(agent_sources.assistant_library, "renderer_lines", lambda kind: source.splitlines())
        found = {(o["method"], o["path"]) for o in agent_sources.screen_operations(spec, "wave_order_selection")}
    assert {("POST", "/api/waves/{wave_id}/orders"), ("POST", "/api/waves/{wave_id}/allocate"),
            ("POST", "/api/waves/{wave_id}/release")} <= found
