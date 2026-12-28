"""Agents on record pages: the same record, buttons and refusals as the user gets on screen."""

import copy
from types import SimpleNamespace

import pytest

from tests.web.page_system.test_agents import person, wms  # noqa: F401
from tests.web.page_system.test_records import LINES, RECORD
from Web.page_system import agents


@pytest.fixture
def order(wms, monkeypatch):  # noqa: F811
    """One order on a record page, whose lines are a section."""
    wms.record = {"id": "SO-1", "status": "NEW", "blocked": "", "internal": 5}
    wms.rows = [{"id": "L1"}, {"id": "L2"}]
    config = copy.deepcopy(RECORD)
    config["record"]["buttons"]["ship"]["action"]["confirm"] = "Ship {record.id}?"
    pages = {"order": ("record", config), "order_lines": ("Table", LINES)}
    call = agents._call

    def live(name):
        kind, settings = pages[name]
        page = SimpleNamespace(name=name, alias=name, type=kind, active=True, roles=[SimpleNamespace(id=1, name="operative")])
        return page, SimpleNamespace(id=1), settings

    def answer(method, path, query=None, body=None):
        if path.endswith("/record"):
            return 200, {"record": wms.record if (query or {}).get("order_id") == "SO-1" else None}, "agent-1"
        return call(method, path, query, body)

    monkeypatch.setattr(agents, "get_live_page_config", live)
    monkeypatch.setattr(agents, "_available_pages", lambda user: [(live(name)[0], pages[name][1], "") for name in pages])
    monkeypatch.setattr(agents, "_call", answer)
    wms.config = config
    return wms


SHIP = {"page": "order", "button": "ship", "params": {"order_id": "SO-1"}}
REMOVE = {"page": "order_lines", "button": "remove", "params": {"order": "SO-1"}, "where": {"id": ["L1", "L2"]}}


def test_a_record_page_is_described_and_read(order):
    view = agents.describe({"page": "order"}, person())
    assert view["fields"] == {"status": "Status"}
    assert view["sections"] == [{"title": "Lines", "page": "order_lines", "params": {"order": "order_id"}}]
    assert [action["button"] for action in view["actions"]] == ["ship"] and "SELECT" not in str(view)
    assert agents.read({"page": "order", "params": {"order_id": "SO-1"}}, person())["record"]["status"] == "NEW"


def test_a_records_button_is_prepared_and_sent(order):
    card = agents.prepare(SHIP, person())
    assert {item["label"]: item["value"] for item in card["details"]} == {"Record": "Order SO-1", "Status": "NEW"}
    assert card["confirm"] == "Ship SO-1?"
    assert agents.commit(card["token"], person())["done"] is True
    assert order.sent[0][0] == "/gui/page/order/actions/ship/execute"


@pytest.mark.parametrize(
    "ask, problem",
    [
        ({**SHIP, "values": {"a": 1}}, "takes no values"),
        ({**SHIP, "where": {"id": "SO-1"}}, "Choose it with params"),
        ({**SHIP, "params": {"order_id": "SO-2"}}, "no such record"),
        ({**SHIP, "button": "nope"}, "Buttons: ship"),
    ],
)
def test_requests_that_do_not_fit_a_record_page_are_explained(order, ask, problem):
    with pytest.raises(agents.ToolError, match=problem):
        agents.prepare(ask, person())


@pytest.mark.parametrize("ask", [SHIP, REMOVE])
def test_the_records_reason_is_given_when_a_button_is_off(order, ask):
    order.record = {**order.record, "blocked": "The order is on hold"}
    with pytest.raises(agents.ToolError, match="The order is on hold"):
        agents.prepare(ask, person())


def test_a_sections_button_is_sent_with_the_record_it_belongs_to(order):
    card = agents.prepare(REMOVE, person())
    assert agents.commit(card["token"], person())["done"] is True
    path, body = order.sent[0]
    assert path == "/gui/page/order_lines/actions/remove/execute"
    assert body["record"] == {"page": "order", "params": {"order_id": "SO-1"}} and len(body["selected_rows"]) == 2


def test_only_changes_that_matter_to_the_button_undo_an_approval(order):
    token = agents.prepare(SHIP, person())["token"]
    order.record = {**order.record, "internal": 6}
    assert agents.commit(token, person())["done"] is True

    token = agents.prepare(SHIP, person())["token"]
    order.record = {**order.record, "status": "HELD"}
    with pytest.raises(agents.ApprovalError, match="has changed"):
        agents.commit(token, person())

    # On a page that is refreshing itself, the facts move on their own.
    order.config["record"]["refresh"] = 5
    token = agents.prepare(SHIP, person())["token"]
    order.record = {**order.record, "status": "NEW"}
    assert agents.commit(token, person())["done"] is True
    token = agents.prepare(SHIP, person())["token"]
    order.record = {**order.record, "blocked": "The order is on hold"}
    with pytest.raises(agents.ApprovalError):
        agents.commit(token, person())
