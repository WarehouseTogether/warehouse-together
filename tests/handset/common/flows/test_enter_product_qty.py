import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Common.Flows import enter_product_qty


class _FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.alerts = []
        self.prompts = []

    async def handset_input(self, prompt, type="input", options=None, **request_fields):
        self.prompts.append(
            {"prompt": prompt, "type": type, "options": options, "request_fields": request_fields}
        )
        if not self._responses:
            raise AssertionError("No more responses configured for handset_input")
        return self._responses.pop(0)

    async def alert(self, message):
        self.alerts.append(str(message))


class EnterProductQtyTest(unittest.IsolatedAsyncioTestCase):
    async def test_allow_zero_accepts_zero_quantity(self):
        client = _FakeClient(["0"])
        product = {
            "id": "PROD-001",
            "description": "Widget",
            "base_uom_code": "EA",
            "default_uom": "EA",
        }
        uoms = [{"uom_code": "EA", "uom_name": "Each", "conversion_factor": "1"}]

        with patch.object(enter_product_qty, "get_product", AsyncMock(return_value=(product, None))), patch.object(
            enter_product_qty,
            "list_product_uoms",
            AsyncMock(return_value=(uoms, None)),
        ):
            result = await enter_product_qty.run(
                client,
                product_id="PROD-001",
                allow_zero=True,
                session=object(),
                headers={},
            )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["outputs"]["base_qty"], 0)
        self.assertEqual(result["outputs"]["entered_qty"], "0")
        self.assertEqual(client.prompts[0]["request_fields"]["input_suffix"], "Each")
        self.assertEqual(client.prompts[0]["request_fields"]["input_type"], "number")
        self.assertEqual(client.prompts[0]["request_fields"]["input_mode"], "decimal")
        self.assertEqual(client.alerts, [])

    async def test_zero_reprompts_when_allow_zero_is_false(self):
        client = _FakeClient(["0", "1"])
        product = {
            "id": "PROD-001",
            "description": "Widget",
            "base_uom_code": "EA",
            "default_uom": "EA",
        }
        uoms = [{"uom_code": "EA", "uom_name": "Each", "conversion_factor": "1"}]

        with patch.object(enter_product_qty, "get_product", AsyncMock(return_value=(product, None))), patch.object(
            enter_product_qty,
            "list_product_uoms",
            AsyncMock(return_value=(uoms, None)),
        ):
            result = await enter_product_qty.run(
                client,
                product_id="PROD-001",
                session=object(),
                headers={},
            )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["outputs"]["base_qty"], 1)
        self.assertTrue(any("greater than zero" in alert.lower() for alert in client.alerts))


if __name__ == "__main__":
    unittest.main()
