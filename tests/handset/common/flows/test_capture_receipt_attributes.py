import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Common.Flows import capture_receipt_attributes


class _FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.alerts = []
        self.prompts = []

    async def handset_input(self, prompt, type="input", options=None):
        self.prompts.append({"prompt": prompt, "type": type, "options": options})
        if not self._responses:
            raise AssertionError("No more responses configured for handset_input")
        return self._responses.pop(0)

    async def alert(self, message):
        self.alerts.append(str(message))


class CaptureReceiptAttributesTest(unittest.IsolatedAsyncioTestCase):
    async def test_returns_no_traceability_for_plain_product(self):
        client = _FakeClient([])
        product = {
            "id": "PLAIN-1",
            "description": "Plain Product",
            "lot_tracked": False,
            "expiry_tracked": False,
        }

        result = await capture_receipt_attributes.run(client, product=product)

        self.assertEqual(result["status"], "ok")
        self.assertIsNone(result["outputs"]["expiry_date"])
        self.assertIsNone(result["outputs"]["lot"])
        self.assertEqual(client.prompts, [])

    async def test_captures_expiry_for_expiry_tracked_product(self):
        future_expiry = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
        client = _FakeClient([future_expiry])
        product = {
            "id": "MILK-1",
            "description": "Milk",
            "traceability": {
                "lot_tracked": False,
                "expiry_tracked": True,
                "minimum_life_on_receipt": None,
                "lot_attributes": [],
            },
        }

        result = await capture_receipt_attributes.run(client, product=product)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["outputs"]["expiry_date"], future_expiry)
        self.assertIsNone(result["outputs"]["lot"])

    async def test_captures_lot_and_custom_attributes(self):
        client = _FakeClient(["LOT-001", "SUP-88", "yes"])
        product = {
            "id": "YOG-1",
            "description": "Yoghurt",
            "traceability": {
                "lot_tracked": True,
                "expiry_tracked": False,
                "minimum_life_on_receipt": None,
                "lot_attributes": [
                    {
                        "id": "supplier_batch",
                        "name": "Supplier Batch",
                        "data_type": "text",
                        "required_on_receipt": True,
                        "capture_on_receipt": True,
                        "display_order": 0,
                        "config": {},
                    },
                    {
                        "id": "qa_hold",
                        "name": "QA Hold",
                        "data_type": "boolean",
                        "required_on_receipt": False,
                        "capture_on_receipt": True,
                        "display_order": 1,
                        "config": {},
                    },
                ],
            },
        }

        result = await capture_receipt_attributes.run(client, product=product)

        self.assertEqual(result["status"], "ok")
        self.assertIsNone(result["outputs"]["expiry_date"])
        self.assertEqual(
            result["outputs"]["lot"],
            {
                "lot_code": "LOT-001",
                "attributes": {
                    "supplier_batch": "SUP-88",
                    "qa_hold": True,
                },
            },
        )

    async def test_reprompts_until_expiry_satisfies_minimum_life(self):
        invalid_expiry = (datetime.now(timezone.utc).date() + timedelta(days=2)).isoformat()
        valid_expiry = (datetime.now(timezone.utc).date() + timedelta(days=20)).isoformat()
        client = _FakeClient([invalid_expiry, valid_expiry])
        product = {
            "id": "SALAD-1",
            "description": "Prepared Salad",
            "traceability": {
                "lot_tracked": False,
                "expiry_tracked": True,
                "minimum_life_on_receipt": 10,
                "lot_attributes": [],
            },
        }

        result = await capture_receipt_attributes.run(client, product=product)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["outputs"]["expiry_date"], valid_expiry)
        self.assertTrue(any("minimum life" in alert.lower() for alert in client.alerts))

    async def test_cancel_returns_cancel_status(self):
        client = _FakeClient(["back"])
        product = {
            "id": "LOT-ONLY-1",
            "description": "Lot Controlled Item",
            "traceability": {
                "lot_tracked": True,
                "expiry_tracked": False,
                "minimum_life_on_receipt": None,
                "lot_attributes": [],
            },
        }

        result = await capture_receipt_attributes.run(client, product=product)

        self.assertEqual(result["status"], "cancel")
        self.assertEqual(result["outputs"], {})


if __name__ == "__main__":
    unittest.main()
