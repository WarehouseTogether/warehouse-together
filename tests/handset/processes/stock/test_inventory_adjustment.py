import sys
import unittest
from pathlib import Path
import json


HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Processes.Stock import inventory_adjustment


class _FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.prompts = []
        self.alerts = []

    async def handset_input(self, prompt, type="input", options=None):
        self.prompts.append({"prompt": prompt, "type": type, "options": options})
        if not self._responses:
            raise AssertionError("No more responses configured for handset_input")
        return self._responses.pop(0)

    async def alert(self, message, **request_fields):
        self.alerts.append(str(message))


class _FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        return self._payload

    async def text(self):
        return json.dumps(self._payload)


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        if not self._responses:
            raise AssertionError("No more responses configured for session.get")
        next_response = self._responses.pop(0)
        return _FakeResponse(
            status=next_response["status"],
            payload=next_response["payload"],
        )


class InventoryAdjustmentReasonCodeTest(unittest.IsolatedAsyncioTestCase):
    async def test_uses_default_reason_code_without_prompt(self):
        client = _FakeClient([])

        result = await inventory_adjustment._resolve_reason_code(
            client,
            positive_reason_codes=[],
            negative_reason_codes=[],
            always_prompt_reason_code=False,
            default_increase_reason_code="GAIN",
            default_decrease_reason_code=None,
            allow_manual_reason_code_entry=False,
            quantity_change=5,
        )

        self.assertEqual(
            result,
            {"status": "ok", "reason_code": "GAIN", "prompted": False},
        )
        self.assertEqual(client.prompts, [])

    async def test_uses_configured_list_as_pick_list(self):
        client = _FakeClient(["DAMAGED"])

        result = await inventory_adjustment._resolve_reason_code(
            client,
            positive_reason_codes=[],
            negative_reason_codes=["COUNT", "DAMAGED"],
            always_prompt_reason_code=False,
            default_increase_reason_code=None,
            default_decrease_reason_code=None,
            allow_manual_reason_code_entry=False,
            quantity_change=-2,
        )

        self.assertEqual(
            result,
            {"status": "ok", "reason_code": "DAMAGED", "prompted": True},
        )
        self.assertEqual(client.prompts[0]["type"], "select")

    async def test_returns_configuration_error_when_manual_entry_disabled(self):
        client = _FakeClient([])

        result = await inventory_adjustment._resolve_reason_code(
            client,
            positive_reason_codes=[],
            negative_reason_codes=[],
            always_prompt_reason_code=False,
            default_increase_reason_code=None,
            default_decrease_reason_code=None,
            allow_manual_reason_code_entry=False,
            quantity_change=-1,
        )

        self.assertEqual(result["status"], "error")
        self.assertIn("Set a reason code type", result["message"])
        self.assertEqual(client.prompts, [])

    async def test_allows_manual_entry_when_enabled(self):
        client = _FakeClient(["MANUAL-REASON"])

        result = await inventory_adjustment._resolve_reason_code(
            client,
            positive_reason_codes=[],
            negative_reason_codes=[],
            always_prompt_reason_code=False,
            default_increase_reason_code=None,
            default_decrease_reason_code=None,
            allow_manual_reason_code_entry=True,
            quantity_change=-1,
        )

        self.assertEqual(
            result,
            {"status": "ok", "reason_code": "MANUAL-REASON", "prompted": True},
        )
        self.assertEqual(client.prompts[0]["type"], "input")

    async def test_positive_adjustment_uses_positive_reason_codes_over_shared_list(self):
        client = _FakeClient(["FOUND"])

        result = await inventory_adjustment._resolve_reason_code(
            client,
            positive_reason_codes=["FOUND", "REWORK"],
            negative_reason_codes=["DAMAGED", "SHRINK"],
            always_prompt_reason_code=False,
            default_increase_reason_code=None,
            default_decrease_reason_code=None,
            allow_manual_reason_code_entry=False,
            quantity_change=3,
        )

        self.assertEqual(
            result,
            {"status": "ok", "reason_code": "FOUND", "prompted": True},
        )
        self.assertEqual(client.prompts[0]["options"], ["FOUND", "REWORK", "back"])

    async def test_negative_adjustment_errors_when_direction_list_blank_and_manual_disabled(self):
        client = _FakeClient([])

        result = await inventory_adjustment._resolve_reason_code(
            client,
            positive_reason_codes=["FOUND"],
            negative_reason_codes=[],
            always_prompt_reason_code=False,
            default_increase_reason_code=None,
            default_decrease_reason_code=None,
            allow_manual_reason_code_entry=False,
            quantity_change=-2,
        )

        self.assertEqual(result["status"], "error")
        self.assertIn("decrease adjustments", result["message"])
        self.assertEqual(client.prompts, [])

    async def test_lists_reason_codes_from_active_type_links(self):
        session = _FakeSession(
            [
                {
                    "status": 200,
                    "payload": {
                        "data": [
                            {"code": "FOUND"},
                            {"code": "INACTIVE"},
                            {"code": "FOUND"},
                        ],
                        "meta": {"page": {"total_pages": 2}},
                    },
                },
                {
                    "status": 200,
                    "payload": {
                        "data": [
                            {"code": "REWORK"},
                        ],
                        "meta": {"page": {"total_pages": 2}},
                    },
                },
            ]
        )

        result = await inventory_adjustment._list_reason_codes_for_type(
            session,
            headers={"Accept": "application/json"},
            type_code=" adjustment_positive ",
        )

        self.assertEqual(result, ["FOUND", "INACTIVE", "REWORK"])
        self.assertEqual(
            session.calls[0]["params"]["filter[type_code]"],
            "ADJUSTMENT_POSITIVE",
        )
        self.assertEqual(session.calls[1]["params"]["page[number]"], 2)

    async def test_returns_no_reason_codes_when_type_is_not_active(self):
        session = _FakeSession(
            [
                {
                    "status": 200,
                    "payload": {
                        "data": [],
                        "meta": {"page": {"total_pages": 1}},
                    },
                },
            ]
        )

        result = await inventory_adjustment._list_reason_codes_for_type(
            session,
            headers={"Accept": "application/json"},
            type_code="ADJUSTMENT_POSITIVE",
        )

        self.assertEqual(result, [])
        self.assertEqual(len(session.calls), 1)


if __name__ == "__main__":
    unittest.main()
