import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Processes.Picking import Container_Picking as container_picking


class _Response:
    def __init__(self, status=200, payload=None, text=""):
        self.status = status
        self.payload = payload if payload is not None else {"data": {}}
        self._text = text

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self):
        return self.payload

    async def text(self):
        return self._text


class _Session:
    def __init__(self):
        self.pick_completed = False
        self.completion_payload = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def get(self, url, *, params=None, headers=None):
        del headers
        if "/equipment" in url:
            return _Response(payload={"data": {"location_id": "TROLLEY-LOC"}})
        if "/products" in url:
            return _Response(payload={"data": {"description": "Test product"}})
        if url.endswith("/tasks"):
            status = (params or {}).get("filter[status]")
            if status == "ASSIGNED":
                return _Response(payload={"data": {"items": []}})
            if status == "IN_PROGRESS" and not self.pick_completed:
                return _Response(
                    payload={
                        "data": {
                            "items": [
                                {
                                    "id": 101,
                                    "container_id": "TOTE-1",
                                    "details": [
                                        {
                                            "id": 102,
                                            "sequence": 1,
                                            "status": "IN_PROGRESS",
                                            "product_id": "SKU-1",
                                            "planned_quantity": "5",
                                            "from_location_id": "A-01",
                                            "to_container_id": "TOTE-1",
                                            "effective_from_sort_sequence": 10,
                                        }
                                    ],
                                }
                            ]
                        }
                    }
                )
            return _Response(payload={"data": {"items": []}})
        raise AssertionError(f"Unexpected GET {url} {params}")

    def post(self, url, *, json=None, headers=None):
        del headers
        if "/task-details/102/complete" in url:
            self.completion_payload = dict(json or {})
            self.pick_completed = True
            return _Response(
                payload={
                    "data": {
                        "short_reallocated": True,
                        "short_reallocation_message": "Continue at A-02.",
                    }
                }
            )
        if url.endswith("/equipment/TROLLEY-1/logoff"):
            return _Response()
        raise AssertionError(f"Unexpected POST {url} {json}")


class _Config:
    values = {
        "enable_scan_location": False,
        "enable_scan_item": False,
        "confirm_tote_with_scan": False,
        "generate_cycle_count_on_shortage": False,
        "accept_short_as_fulfilment": False,
        "reallocate_short": True,
        "reallocate_short_area_id": "PICK-FACE",
        "staging_location_id": "",
        "require_staging_location_scan": True,
    }

    async def get(self, key, *, default=None, **kwargs):
        del kwargs
        return self.values.get(key, default)


class _Client:
    handset_token = "token"

    def __init__(self):
        self.alerts = []

    async def title(self, value):
        del value

    async def alert(self, message, **request_fields):
        self.alerts.append(message)

    async def refresh_desktop_ui(self):
        return None

    async def handset_input(self, prompt, **kwargs):
        del kwargs
        if prompt.startswith("Go To Location"):
            return "Next"
        if "Confirm quantity" in prompt:
            return "2"
        if prompt == "Please select reason for short pick":
            return "Not Enough"
        raise AssertionError(f"Unexpected handset prompt: {prompt}")


class ContainerPickingInlineReallocationTest(unittest.TestCase):
    def test_walk_order_precedes_appended_task_sequence(self):
        existing_later_location = {
            "id": 1,
            "sequence": 2,
            "effective_from_sort_sequence": 30,
        }
        appended_nearer_location = {
            "id": 2,
            "sequence": 99,
            "effective_from_sort_sequence": 20,
        }
        missing_walk_sequence = {"id": 3, "sequence": 1}

        ordered = sorted(
            [existing_later_location, missing_walk_sequence, appended_nearer_location],
            key=container_picking._detail_walk_sort_key,
        )

        self.assertEqual([detail["id"] for detail in ordered], [2, 1, 3])


class ContainerPickingPayloadTest(unittest.IsolatedAsyncioTestCase):
    async def test_no_work_exit_does_not_show_a_second_exit_alert(self):
        session = _Session()
        client = _Client()

        with patch.object(
            container_picking.aiohttp,
            "ClientSession",
            return_value=session,
        ), patch.object(
            container_picking,
            "call_trolley_scan_and_link_containers",
            new=AsyncMock(
                return_value={
                    "status": "cancel",
                    "outputs": {},
                    "reason": "no_work",
                }
            ),
        ):
            result = await container_picking.start(client, {"id": 7}, _Config())

        self.assertEqual(result["status"], "cancel")
        self.assertEqual(client.alerts, [])

    async def test_short_pick_sends_area_and_continues_inline_after_reallocation(self):
        session = _Session()
        client = _Client()

        with patch.object(
            container_picking.aiohttp,
            "ClientSession",
            return_value=session,
        ), patch.object(
            container_picking,
            "call_trolley_scan_and_link_containers",
            new=AsyncMock(
                return_value={
                    "status": "ok",
                    "outputs": {"equipment_id": "TROLLEY-1"},
                }
            ),
        ):
            result = await container_picking.start(client, {"id": 7}, _Config())

        self.assertEqual(result["status"], "ok")
        self.assertTrue(session.completion_payload["reallocate_short"])
        self.assertEqual(
            session.completion_payload["reallocate_short_area_id"],
            "PICK-FACE",
        )
        self.assertNotIn("reallocate_short_zone_id", session.completion_payload)
        self.assertIn("Continue at A-02.", client.alerts)


if __name__ == "__main__":
    unittest.main()


class ContainerPickingStagingRecoveryTest(unittest.IsolatedAsyncioTestCase):
    async def _run(self, quantity, staging_scans):
        class Config(_Config):
            values = {**_Config.values, "staging_location_id": "STAGE", "reallocate_short": False}

        class Client(_Client):
            async def handset_input(self, prompt, **kwargs):
                if "Confirm quantity" in prompt:
                    return str(quantity)
                if prompt.startswith("Drop "):
                    return staging_scans.pop(0)
                return await super().handset_input(prompt, **kwargs)

        session, client = _Session(), Client()
        with patch.object(container_picking.aiohttp, "ClientSession", return_value=session), patch.object(
            container_picking, "call_trolley_scan_and_link_containers", new=AsyncMock(return_value={
                "status": "ok", "outputs": {"equipment_id": "TROLLEY-1"},
            }),
        ), patch.object(container_picking, "move_container_to_staging", new=AsyncMock()) as stage:
            result = await container_picking.start(client, {"id": 7}, Config())
        return result, client, stage

    async def test_zero_pick_finishes_without_moving_an_empty_tote(self):
        result, _client, stage = await self._run(0, [])
        self.assertEqual(result["status"], "ok")
        stage.assert_not_awaited()

    async def test_wrong_stage_scan_can_be_corrected_in_the_same_process(self):
        result, client, stage = await self._run(5, ["WRONG", "STAGE"])
        self.assertEqual(result["status"], "ok")
        self.assertTrue(any("Wrong staging location" in message for message in client.alerts))
        stage.assert_awaited_once()

    async def test_resumed_partial_pick_asks_only_for_remainder_and_rejects_negative_quantity(self):
        class Session(_Session):
            def get(self, *args, **kwargs):
                response = super().get(*args, **kwargs)
                for task in response.payload.get("data", {}).get("items", []):
                    for detail in task.get("details", []):
                        detail["actual_quantity"] = "2"
                return response

        class Client(_Client):
            quantities = ["-1", "4", "3"]

            async def handset_input(self, prompt, **kwargs):
                if "Confirm quantity" in prompt:
                    self.prompts.append(prompt)
                    return self.quantities.pop(0)
                if prompt == "Please select reason for short pick":
                    raise AssertionError("Picking the remaining quantity must not ask for a shortage reason")
                return await super().handset_input(prompt, **kwargs)

        session, client = Session(), Client()
        client.prompts = []
        with patch.object(container_picking.aiohttp, "ClientSession", return_value=session), patch.object(
            container_picking, "call_trolley_scan_and_link_containers", new=AsyncMock(return_value={
                "status": "ok", "outputs": {"equipment_id": "TROLLEY-1"},
            }),
        ):
            result = await container_picking.start(client, {"id": 7}, _Config())
        self.assertEqual(result["status"], "ok")
        self.assertTrue(all("Pick 3 units" in prompt for prompt in client.prompts))
        self.assertIn("Quantity must be zero or more", client.alerts)
        self.assertIn("Cannot Overpick - Please check quantity", client.alerts)
        self.assertEqual(session.completion_payload["actual_qty"], "3")
        self.assertEqual(session.completion_payload["expected_actual_quantity"], "2")
        self.assertNotIn("reason_code", session.completion_payload)
