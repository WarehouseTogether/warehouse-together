import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from Handset.Processes.Receive import close_purchase_order as close
from Handset.Processes.Receive import receive_purchase_order as receive
from process_catalog.core import discover_processes


def order(received=10, status="OPEN"):
    return {"id": "PO 1", "status": status, "lines": [
        {"id": "L1", "expected_quantity": 10, "received_quantity": received},
        {"id": "L2", "expected_quantity": 4, "received_quantity": 4},
    ]}


def client(answers=()):
    return SimpleNamespace(handset_token="TOKEN", title=AsyncMock(),
        handset_input=AsyncMock(side_effect=answers), alert=AsyncMock(), refresh_desktop_ui=AsyncMock())


@pytest.mark.parametrize("document, expected", [
    (order(), True), (order(9), False), (order(11), True),
    ({"lines": []}, False),
    ({"lines": [{"expected_quantity": 1}]}, False),
    ({"lines": [{"expected_quantity": None, "received_quantity": 1}]}, False),
    ({"lines": [{"expected_quantity": 1, "received_quantity": "invalid"}]}, False),
])
def test_completion_requires_every_line_and_known_totals(document, expected):
    assert close.fully_received(document) is expected


@pytest.mark.parametrize("answer", ["No", "back"])
def test_declining_closure_does_not_write(answer):
    c = client([answer])
    with patch.object(close, "close_order", AsyncMock()) as write:
        assert asyncio.run(close.confirm_close(c, order())) is False
    write.assert_not_awaited()


def test_standalone_scans_confirms_and_closes_with_outstanding_warning():
    c = client(["PO 1", "Yes", "back"])
    with patch.object(close, "load_purchase_order", AsyncMock(return_value=order(5))), \
         patch.object(close, "close_order", AsyncMock()) as write:
        asyncio.run(close.start(c, None, None))
    write.assert_awaited_once_with("PO 1", "TOKEN")
    assert "outstanding" in c.handset_input.call_args_list[1].args[0]
    assert "PO 1 closed" in c.alert.call_args.args[0]


@pytest.mark.parametrize("status", ["CLOSED", "CANCELLED"])
def test_terminal_po_is_not_changed(status):
    c = client()
    with patch.object(close, "close_order", AsyncMock()) as write:
        assert asyncio.run(close.confirm_close(c, order(status=status))) is False
    write.assert_not_awaited()
    c.handset_input.assert_not_awaited()


def test_automatic_closure_checks_fresh_totals_after_confirmation():
    c = client(["Yes"])
    with patch.object(close, "load_purchase_order", AsyncMock(side_effect=[order(), order(8)])), \
         patch.object(close, "close_order", AsyncMock()) as write:
        assert asyncio.run(close.offer_after_receipt(c, "PO 1")) is True
    write.assert_not_awaited()
    assert "left open" in c.alert.call_args.args[0]


def test_incomplete_po_does_not_prompt():
    c = client()
    with patch.object(close, "load_purchase_order", AsyncMock(return_value=order(9))):
        assert asyncio.run(close.offer_after_receipt(c, "PO 1")) is False
    c.handset_input.assert_not_awaited()


@pytest.mark.parametrize("error", [ValueError("Unavailable"), asyncio.TimeoutError()])
def test_closure_failure_preserves_confirmed_receipt(error):
    c = client(["Yes"])
    with patch.object(close, "load_purchase_order", AsyncMock(return_value=order())), \
         patch.object(close, "close_order", AsyncMock(side_effect=error)):
        assert asyncio.run(close.offer_after_receipt(c, "PO 1")) is True
    assert "Receipt recorded" in c.alert.call_args.args[0]


def test_closure_uses_existing_po_api_and_records_timestamp():
    response = AsyncMock()
    response.status = 200
    response.json.return_value = {"data": {"id": "PO 1", "status": "CLOSED"}}
    response.__aenter__.return_value = response
    session = AsyncMock()
    session.__aenter__.return_value = session
    from unittest.mock import MagicMock
    session.patch = MagicMock(return_value=response)
    with patch.object(close.aiohttp, "ClientSession", return_value=session):
        asyncio.run(close.close_order("PO 1", "TOKEN"))
    args, kwargs = session.patch.call_args
    assert args[0].endswith("/api/inbound-orders/PO%201")
    assert kwargs["json"]["status"] == "CLOSED"
    assert kwargs["json"]["closure_date"].endswith("+00:00")
    assert kwargs["headers"]["X-Handset-Token"] == "TOKEN"


@pytest.mark.parametrize("kind", ["PURCHASE_ORDER", "CUSTOMER_RETURN"])
def test_receiving_continues_into_closure_only_for_confirmed_po_receipts(kind):
    c = client(["PO 1", "back"])
    class Config:
        async def get(self, key, default=None, **kwargs):
            return {"capture_lpn": False, "required_inbound_order_type": kind}.get(key, default)
    document = order()
    document["type"] = kind
    document["lines"][0]["product_id"] = "SKU1"
    with patch.object(receive, "validate_location", AsyncMock(return_value=({"id": "INB"}, None))), \
         patch.object(receive, "load_inbound_order", AsyncMock(return_value=document)), \
         patch.object(receive, "scan_product", AsyncMock(side_effect=[{"status": "ok", "outputs": {"product_id": "SKU1"}}, {"status": "cancel"}])), \
         patch.object(receive, "capture_receipt_attributes", AsyncMock(return_value={"status": "ok", "outputs": {}})), \
         patch.object(receive, "get_outstanding_quantity_for_line", AsyncMock(return_value=10)), \
         patch.object(receive, "enter_product_qty", AsyncMock(return_value={"status": "ok", "outputs": {"base_qty": 10}})), \
         patch.object(receive, "post_receipt", AsyncMock(return_value="Receipt recorded")) as submit, \
         patch.object(receive, "offer_after_receipt", AsyncMock(return_value=True)) as offer:
        asyncio.run(receive.start(c, None, Config()))
    submit.assert_awaited_once()
    if kind == "PURCHASE_ORDER":
        offer.assert_awaited_once_with(c, "PO 1")
    else:
        offer.assert_not_awaited()


def test_close_po_is_discovered_as_a_handset_process():
    processes = {p.script_location: p for p in discover_processes()}
    assert processes["Receive/close_purchase_order.py"].default_menu_path == "1. Receive/5. Close Purchase Order"


def test_receipt_error_does_not_refresh_or_offer_po_closure():
    c = client(["PO 1", "back"])

    class Config:
        async def get(self, key, default=None, **kwargs):
            return False if key == "capture_lpn" else default

    document = order()
    document["type"] = "PURCHASE_ORDER"
    document["lines"][0]["product_id"] = "SKU1"
    with (
        patch.object(receive, "validate_location", AsyncMock(return_value=({"id": "INB"}, None))),
        patch.object(receive, "load_inbound_order", AsyncMock(return_value=document)),
        patch.object(receive, "scan_product", AsyncMock(side_effect=[
            {"status": "ok", "outputs": {"product_id": "SKU1"}}, {"status": "cancel"},
        ])),
        patch.object(receive, "capture_receipt_attributes", AsyncMock(return_value={"status": "ok", "outputs": {}})),
        patch.object(receive, "get_outstanding_quantity_for_line", AsyncMock(return_value=10)),
        patch.object(receive, "enter_product_qty", AsyncMock(side_effect=[
            {"status": "ok", "outputs": {"base_qty": 10, "product": {"id": "SKU1"}}}, {"status": "cancel"},
        ])),
        patch.object(receive, "post_receipt", AsyncMock(side_effect=ValueError("Receipt confirmation was not received."))) as submit,
        patch.object(receive, "offer_after_receipt", AsyncMock()) as offer,
    ):
        asyncio.run(receive.start(c, {"id": 42}, Config()))
    submit.assert_awaited_once()
    c.alert.assert_awaited_once_with("Receipt confirmation was not received.")
    c.refresh_desktop_ui.assert_not_awaited()
    offer.assert_not_awaited()
