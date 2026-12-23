import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiohttp

from Handset.Processes.Picking import unpick_stock


def line(**changes):
    return {"allocation_id": 1, "quantity": 5, "order_id": "O1", "product_id": "SKU", "location_id": "PACK",
            "container_id": "TOTE", "serial_number": None, "lot_code": None, "expiry_date": None,
            "open_shipment_id": None, **changes}


def ok(**outputs):
    return {"status": "ok", "outputs": outputs}


class Post:
    """Stands in for post_stock: records the request and returns one response."""

    def __init__(self, status=200, error=None, result=None):
        self.calls, self.status, self.error = [], status, error
        self.result = {"held_orderline_ids": ["L"]} if result is None else result

    def __call__(self, _session, url, *, json, headers):
        self.calls.append((url, json))
        return self

    async def __aenter__(self):
        if self.error:
            raise self.error
        return SimpleNamespace(status=self.status, json=AsyncMock(return_value={"data": self.result}))

    async def __aexit__(self, *_):
        return False


def run(answers, stock, *, action="HOLD", post=None, quantity=3, containers=None):
    client = SimpleNamespace(title=AsyncMock(), alert=AsyncMock(), refresh_desktop_ui=AsyncMock(),
                             handset_input=AsyncMock(side_effect=answers), handset_token="T")
    post = post or Post()
    cancel = {"status": "cancel", "outputs": {}}
    with (
        patch.object(unpick_stock, "scan_container", AsyncMock(side_effect=containers or [
            ok(container={"id": "TOTE"}, container_id="tote"), cancel])),
        patch.object(unpick_stock, "scan_location", AsyncMock(return_value=ok(location={"id": "A01"}, location_id="a01"))),
        patch.object(unpick_stock, "scan_product", AsyncMock(side_effect=[ok(product_id="SKU"), cancel])),
        patch.object(unpick_stock, "enter_product_qty", AsyncMock(return_value=ok(base_qty=quantity))),
        patch.object(unpick_stock, "load_picked_stock", AsyncMock(return_value=stock)) as load,
        patch.object(unpick_stock, "response_error", AsyncMock(return_value="Refused")),
        patch.object(unpick_stock, "post_stock", post),
    ):
        config = SimpleNamespace(get=AsyncMock(return_value=action))
        result = asyncio.run(unpick_stock.start(client, None, config))
    return client, post, load, result


def alerts(client):
    return [call.args[0] for call in client.alert.call_args_list]


def test_unpicks_the_only_line_and_holds_the_order():
    client, post, load, result = run(["Confirm"], [line()])
    url, body = post.calls[0]
    assert url.endswith("/allocations/1/unpick")
    assert body == {"quantity": 3, "to_location_id": "A01", "demand_action": "HOLD", "reason": "Handset unpick"}
    assert load.call_args.args[2] == {"container_id": "TOTE"}
    assert result["outputs"]["unpicked_lines"] == 1
    assert "on hold" in alerts(client)[0]


def test_reports_what_happened_to_the_order_line_not_what_was_asked():
    for result, message in (
        ({"held_orderline_ids": ["L"]}, "on hold"),
        ({"requeued_orderline_ids": ["L"]}, "picked again"),
        ({"accepted_shortages": [{"orderline_id": "L"}]}, "reduced"),
        ({}, "Nothing more"),
    ):
        client, *_ = run(["Confirm"], [line()], action="REALLOCATE", post=Post(result=result))
        assert message in alerts(client)[0]


def test_operator_picks_the_order_when_several_share_the_product():
    _, post, _, _ = run(["2. Order O2 | Qty 5 | TOTE", "Confirm"], [line(), line(allocation_id=2, order_id="O2")])
    assert post.calls[0][0].endswith("/allocations/2/unpick")


def test_serialised_units_are_found_by_scan():
    stock = [line(quantity=1, serial_number="S1"), line(allocation_id=2, quantity=1, serial_number="S2")]
    client, post, _, _ = run(["S9", "s2", "Confirm"], stock)
    assert "S9 is not picked here" in alerts(client)[0]
    assert post.calls[0][0].endswith("/allocations/2/unpick")
    assert post.calls[0][1]["quantity"] == 1


def test_ask_setting_uses_the_operators_choice():
    _, post, _, _ = run(["Pick again", "Confirm"], [line()], action="ASK")
    assert post.calls[0][1]["demand_action"] == "REALLOCATE"


def test_backing_out_or_an_open_shipment_posts_nothing():
    _, post, _, result = run(["back"], [line()])
    assert post.calls == [] and result["outputs"]["unpicked_lines"] == 0
    client, post, _, _ = run([], [line(open_shipment_id="SH1")])
    assert post.calls == [] and "open shipment SH1" in alerts(client)[0]


def test_rejected_and_unanswered_requests_are_not_reported_as_done():
    client, _, _, result = run(["Confirm"], [line()], post=Post(status=409))
    assert alerts(client) == ["Refused"] and result["outputs"]["unpicked_lines"] == 0
    client, _, _, result = run(["Confirm"], [line()], post=Post(error=aiohttp.ClientError()))
    assert "No reply" in alerts(client)[0] and result["outputs"]["unpicked_lines"] == 0


def test_loose_picked_stock_is_read_by_location():
    containers = [{"status": "option", "option": "Loose stock", "outputs": {}}, {"status": "cancel", "outputs": {}}]
    _, _, load, _ = run(["Confirm"], [line(container_id=None)], containers=containers)
    assert load.call_args.args[2] == {"location_id": "A01"}
