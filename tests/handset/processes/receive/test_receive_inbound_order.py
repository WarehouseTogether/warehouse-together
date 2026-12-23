import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Processes.Receive import receive_purchase_order


class _FakeConfig:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.requests = []

    async def get(self, key, default=None, **kwargs):
        self.requests.append((key, default, kwargs))
        return self.values.get(key, default)


class _FakeClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.handset_token = "HANDSET-TOKEN"
        self.titles = []
        self.prompts = []
        self.alerts = []

    async def title(self, value):
        self.titles.append(value)

    async def handset_input(self, prompt, type="input", options=None):
        self.prompts.append((prompt, type, options))
        return self.responses.pop(0)

    async def alert(self, message, **request_fields):
        self.alerts.append(str(message))

    async def refresh_desktop_ui(self):
        return None


class _FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    async def json(self):
        return self.body


class _FakeSession:
    def __init__(self, response):
        self.response = response
        self.get_calls = []
        self.post_calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def get(self, url, headers=None):
        self.get_calls.append((url, headers))
        return self.response

    def post(self, url, json=None, headers=None):
        self.post_calls.append((url, json, headers))
        return self.response


class ReceiveInboundOrderTest(unittest.IsolatedAsyncioTestCase):
    def test_inbound_receipt_blocks_quantity_above_outstanding(self):
        self.assertTrue(receive_purchase_order._exceeds_outstanding_quantity(3, 2))
        self.assertFalse(receive_purchase_order._exceeds_outstanding_quantity(2, 2))
        self.assertFalse(receive_purchase_order._exceeds_outstanding_quantity(3, None))

    async def test_default_install_accepts_purchase_order_with_po_terminology(self):
        client = _FakeClient(["PO-100", "back"])
        config = _FakeConfig()

        with patch.object(
            receive_purchase_order,
            "validate_location",
            AsyncMock(return_value=({"id": "INB"}, None)),
        ), patch.object(
            receive_purchase_order,
            "load_inbound_order",
            AsyncMock(return_value={"id": "PO-100", "type": "PURCHASE_ORDER", "lines": []}),
        ) as load_order, patch.object(
            receive_purchase_order,
            "scan_product",
            AsyncMock(return_value={"status": "cancel", "outputs": {}}),
        ):
            await receive_purchase_order.start(client, None, config)

        self.assertEqual(client.titles, ["Receive Purchase Order"])
        self.assertEqual(client.prompts[0][0], "Enter or Scan PO Reference")
        self.assertNotIn("not a Purchase Order", " ".join(client.alerts))
        load_order.assert_awaited_once_with("PO-100", "HANDSET-TOKEN")
        requested_defaults = {key: default for key, default, _kwargs in config.requests}
        self.assertEqual(requested_defaults["required_inbound_order_type"], "PURCHASE_ORDER")
        self.assertEqual(requested_defaults["document_label"], "Purchase Order")
        self.assertEqual(requested_defaults["document_short_label"], "PO")

    async def test_return_install_accepts_customer_return_and_uses_return_settings(self):
        client = _FakeClient(["RMA-100", "back"])
        config = _FakeConfig({
            "required_inbound_order_type": "customer_return",
            "document_label": "Return",
            "document_short_label": "RMA",
            "default_receiving_location": "RETURNS-IN",
        })

        with patch.object(
            receive_purchase_order,
            "validate_location",
            AsyncMock(return_value=({"id": "RETURNS-IN"}, None)),
        ) as validate_location, patch.object(
            receive_purchase_order,
            "load_inbound_order",
            AsyncMock(return_value={"id": "RMA-100", "type": "CUSTOMER_RETURN", "lines": []}),
        ), patch.object(
            receive_purchase_order,
            "scan_product",
            AsyncMock(return_value={"status": "cancel", "outputs": {}}),
        ):
            await receive_purchase_order.start(client, None, config)

        self.assertEqual(client.titles, ["Receive Return"])
        self.assertEqual(client.prompts[0][0], "Enter or Scan RMA Reference")
        self.assertNotIn("not a Return", " ".join(client.alerts))
        validate_location.assert_awaited_once_with("RETURNS-IN", "HANDSET-TOKEN")

    async def test_return_install_rejects_wrong_inbound_order_type(self):
        client = _FakeClient(["PO-100", "back"])
        config = _FakeConfig({
            "required_inbound_order_type": "CUSTOMER_RETURN",
            "document_label": "Return",
            "document_short_label": "RMA",
            "default_receiving_location": "RETURNS-IN",
        })

        with patch.object(
            receive_purchase_order,
            "validate_location",
            AsyncMock(return_value=({"id": "RETURNS-IN"}, None)),
        ), patch.object(
            receive_purchase_order,
            "load_inbound_order",
            AsyncMock(return_value={"id": "PO-100", "type": "PURCHASE_ORDER", "lines": []}),
        ), patch.object(
            receive_purchase_order,
            "scan_product",
            AsyncMock(),
        ) as scan:
            await receive_purchase_order.start(client, None, config)

        self.assertIn("This document is not a Return.", client.alerts)
        scan.assert_not_awaited()

    async def test_return_install_rejects_terminal_inbound_order_status(self):
        client = _FakeClient(["RMA-100", "back"])
        config = _FakeConfig({
            "required_inbound_order_type": "CUSTOMER_RETURN",
            "document_label": "Return",
            "document_short_label": "RMA",
            "default_receiving_location": "RETURNS-IN",
        })

        with patch.object(
            receive_purchase_order,
            "validate_location",
            AsyncMock(return_value=({"id": "RETURNS-IN"}, None)),
        ), patch.object(
            receive_purchase_order,
            "load_inbound_order",
            AsyncMock(return_value={
                "id": "RMA-100",
                "type": "CUSTOMER_RETURN",
                "status": "CANCELLED",
                "lines": [],
            }),
        ), patch.object(
            receive_purchase_order,
            "scan_product",
            AsyncMock(),
        ) as scan:
            await receive_purchase_order.start(client, None, config)

        self.assertIn("This return is cancelled and cannot be received.", client.alerts)
        scan.assert_not_awaited()

    async def test_loader_uses_canonical_inbound_order_endpoint(self):
        response = _FakeResponse(200, {"id": "RMA-100", "type": "CUSTOMER_RETURN"})
        session = _FakeSession(response)

        with patch.object(receive_purchase_order.aiohttp, "ClientSession", return_value=session):
            order = await receive_purchase_order.load_inbound_order("RMA-100", "TOKEN")

        self.assertEqual(order["id"], "RMA-100")
        self.assertEqual(
            session.get_calls[0][0],
            f"{receive_purchase_order.APP_BASE_URL}/api/inbound-orders/RMA-100",
        )
        self.assertEqual(session.get_calls[0][1]["X-Handset-Token"], "TOKEN")

    async def test_return_receipt_keeps_existing_generic_receipt_contract(self):
        with patch.object(receive_purchase_order, "submit_receipt", AsyncMock(return_value={"data": []})) as submit:
            message = await receive_purchase_order.post_receipt(
                "SKU-1",
                2,
                "RMA-LINE-1",
                "RETURNS-IN",
                "LPN-1",
                "TOKEN",
                document_label="Return",
            )

        token, payload = submit.call_args.args
        self.assertEqual(token, "TOKEN")
        self.assertEqual(payload["inbound_order_line_id"], "RMA-LINE-1")
        self.assertEqual(payload["location"], "RETURNS-IN")
        self.assertEqual(payload["receipt_type"], "PO")
        self.assertEqual(message, "Success: Return receipt recorded")

    async def test_receipt_propagates_unconfirmed_outcomes(self):
        with patch.object(receive_purchase_order, "submit_receipt", AsyncMock(side_effect=ValueError("Unconfirmed"))):
            with self.assertRaisesRegex(ValueError, "Unconfirmed"):
                await receive_purchase_order.post_receipt(
                    "SKU-1", 2, "RMA-LINE-1", "RETURNS-IN", "LPN-1", "TOKEN", document_label="Return",
                )


if __name__ == "__main__":
    unittest.main()
