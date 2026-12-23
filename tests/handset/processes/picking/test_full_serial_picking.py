"""FULL products: the picker scans one serial per unit and sends picked_serials."""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Processes.Picking import Container_Picking as container_picking
from Handset.Processes.Picking import bulk_picking


class _Response:
    def __init__(self, status=200, payload=None):
        self.status = status
        self.payload = payload if payload is not None else {"data": {}}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        return self.payload

    async def text(self):
        return str(self.payload)


class _Session:
    """One task with one detail for two units of a product."""

    def __init__(self, mode="FULL", completions=((200, None),), planned="2"):
        self.mode = mode
        self.completions = list(completions)
        self.planned = planned
        self.completion_payloads = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def get(self, url, *, params=None, headers=None):
        if "/equipment" in url:
            return _Response(payload={"data": {"location_id": "TROLLEY-LOC"}})
        if "/products" in url:
            return _Response(payload={"data": {"description": "Scanner", "serial_capture": self.mode}})
        if "/serials/" in url:
            return _Response(payload={"data": {"status": "ON_HAND"}})
        if url.endswith("/tasks"):
            if (params or {}).get("filter[status]") == "IN_PROGRESS" and self.completions:
                return _Response(payload={"data": {"items": [{
                    "id": 101,
                    "container_id": "TOTE-1",
                    "details": [{
                        "id": 102, "sequence": 1, "status": "RELEASED", "product_id": "SKU-1",
                        "planned_quantity": self.planned, "from_location_id": "A-01", "to_container_id": "TOTE-1",
                    }],
                }]}})
            return _Response(payload={"data": {"items": []}})
        raise AssertionError(f"Unexpected GET {url} {params}")

    def post(self, url, *, json=None, headers=None):
        if "/task-details/102/complete" in url:
            self.completion_payloads.append(dict(json or {}))
            status, message = self.completions.pop(0)
            if isinstance(message, dict):
                return _Response(status=status, payload=message)
            return _Response(status=status, payload={"data": {}} if status == 200 else {"message": message})
        if url.endswith("/logoff"):
            return _Response()
        raise AssertionError(f"Unexpected POST {url} {json}")


class _Config:
    def __init__(self, **values):
        self.values = {
            "enable_scan_location": False, "enable_scan_item": False, "confirm_tote_with_scan": False, **values,
        }

    async def get(self, key, *, default=None, **kwargs):
        return self.values.get(key, default)


class _Client:
    handset_token = "token"

    def __init__(self, quantity="2", serials=(), short_reason="Not Enough"):
        self.quantity = quantity
        self.serials = list(serials)
        self.short_reason = short_reason
        self.prompts = []
        self.alerts = []

    async def title(self, value):
        return None

    async def alert(self, message, **kwargs):
        self.alerts.append(message)

    async def refresh_desktop_ui(self):
        return None

    async def handset_input(self, prompt, **kwargs):
        self.prompts.append(prompt)
        if prompt.startswith("Go To Location"):
            return "Next"
        if "Confirm quantity" in prompt:
            return self.quantity
        if prompt.startswith("Please select reason"):
            return self.short_reason
        if prompt.startswith(("Scan serial", "Rescan serial")) or "serials scanned" in prompt:
            # With flag_scans the UI reports each answer as scanned text.
            self.last_input_was_option = False if getattr(self, "flag_scans", False) else None
            return self.serials.pop(0)
        raise AssertionError(f"Unexpected handset prompt: {prompt}")


async def _run(session, client, **config):
    with patch.object(container_picking.aiohttp, "ClientSession", return_value=session), patch.object(
        container_picking, "call_trolley_scan_and_link_containers",
        new=AsyncMock(return_value={"status": "ok", "outputs": {"equipment_id": "TROLLEY-1"}}),
    ):
        return await container_picking.start(client, {"id": 7}, _Config(**config))


class ContainerPickingSerialTest(unittest.IsolatedAsyncioTestCase):
    async def test_full_product_scans_one_serial_per_unit(self):
        session, client = _Session(), _Client(serials=["S1", "S2"])

        result = await _run(session, client)

        self.assertEqual(result["status"], "ok")
        payload = session.completion_payloads[0]
        self.assertEqual(payload["picked_serials"], ["S1", "S2"])
        self.assertIs(payload["allow_inventory_swap"], False)
        self.assertTrue(any(p.startswith("Scan serial 1 of 2 picked") for p in client.prompts))

    async def test_exchange_follows_the_install_setting(self):
        session, client = _Session(), _Client(serials=["S1", "S2"])
        await _run(session, client, allow_inventory_swap=True)
        self.assertIs(session.completion_payloads[0]["allow_inventory_swap"], True)

    async def test_other_modes_pick_by_quantity(self):
        for mode in ("NONE", "IN_OUT"):
            session, client = _Session(mode=mode), _Client()
            await _run(session, client)
            self.assertNotIn("picked_serials", session.completion_payloads[0])
            self.assertFalse(any(p.startswith("Scan serial") for p in client.prompts))

    async def test_short_pick_scans_only_the_units_picked(self):
        session, client = _Session(planned="3"), _Client(quantity="1", serials=["S1"])
        await _run(session, client)
        payload = session.completion_payloads[0]
        self.assertEqual(payload["picked_serials"], ["S1"])
        self.assertEqual(payload["reason_code"], "SHORT: Not Enough")

    async def test_zero_pick_scans_nothing(self):
        session, client = _Session(planned="2"), _Client(quantity="0")
        await _run(session, client)
        self.assertNotIn("picked_serials", session.completion_payloads[0])

    async def test_rejected_serial_is_rescanned_and_the_pick_resubmitted(self):
        session = _Session(completions=[
            (422, "Serial S2 is not on hand; this pick is for serial K2"), (200, None),
        ])
        client = _Client(serials=["S1", "S2", "K2"])

        await _run(session, client)

        self.assertEqual([p["picked_serials"] for p in session.completion_payloads], [["S1", "S2"], ["S1", "K2"]])
        self.assertIn("Serial S2 is not on hand; this pick is for serial K2", client.alerts)
        self.assertTrue(any(p.startswith("Rescan serial 2 of 2") for p in client.prompts))
        self.assertFalse(any("Error completing task" in alert for alert in client.alerts))

    async def test_structured_entry_picks_the_scan_to_redo(self):
        body = {"code": 422, "message": "Serial S1 is not on hand", "errors": {"serial_numbers": [
            {"index": 1, "serial": "S2", "message": "Serial S2 is not the allocated stock"},
        ]}}
        session = _Session(completions=[(422, body), (200, None)])
        client = _Client(serials=["S1", "S2", "S5"])

        await _run(session, client)

        self.assertEqual(session.completion_payloads[1]["picked_serials"], ["S1", "S5"])

    async def test_whole_request_entry_scans_the_pick_again(self):
        body = {"code": 422, "message": "picked_serials must be a list with one serial per unit", "errors": {
            "serial_numbers": [{"index": None, "serial": None, "message": "one serial per unit"}],
        }}
        session = _Session(completions=[(422, body), (200, None)])
        client = _Client(serials=["S1", "S2", "T1", "T2"])

        await _run(session, client)

        self.assertEqual(session.completion_payloads[1]["picked_serials"], ["T1", "T2"])

    async def test_undo_last_removes_the_previous_scan(self):
        session, client = _Session(), _Client(serials=["S1", "Undo last", "S2", "S3"])
        await _run(session, client)
        self.assertEqual(session.completion_payloads[0]["picked_serials"], ["S2", "S3"])

    async def test_back_returns_to_quantity_and_keeps_the_scans(self):
        session, client = _Session(), _Client(serials=["S1", "back", "S2"])
        await _run(session, client)
        self.assertEqual(session.completion_payloads[0]["picked_serials"], ["S1", "S2"])
        self.assertEqual(sum("Confirm quantity" in p for p in client.prompts), 2)
        self.assertTrue(any(p.startswith("Scan serial 2 of 2") for p in client.prompts))

    async def test_scanned_serials_that_read_like_commands_are_picked(self):
        session, client = _Session(), _Client(serials=["back", "Undo last"])
        client.flag_scans = True
        await _run(session, client)
        self.assertEqual(session.completion_payloads[0]["picked_serials"], ["back", "Undo last"])

    async def test_errors_not_about_a_scan_keep_the_existing_handling(self):
        session = _Session(completions=[(400, "Location is locked"), (200, None)])
        client = _Client(serials=["S1", "S2", "Keep serials"])

        await _run(session, client)

        self.assertTrue(any("Error completing task" in alert for alert in client.alerts))
        # Back to quantity; the scans are kept and offered again.
        self.assertEqual(session.completion_payloads[1]["picked_serials"], ["S1", "S2"])


class BulkPickingSerialTest(unittest.IsolatedAsyncioTestCase):
    async def test_group_completion_sends_serials_with_the_setting(self):
        with patch.object(bulk_picking, "_request_json", new=AsyncMock(return_value={})) as request:
            await bulk_picking._complete_group(
                None, {}, group=[{"id": 1}, {"id": 2}], user_id=7, quantity=2, source_location_id="A-01",
                scanned_product_id=None, destination_location_id="TROLLEY", destination_container_id="BULK-1",
                reason_code=None, generate_cycle_count_on_shortage=False, accept_short_as_fulfilment=False,
                picked_serials=["S1", "S2"], allow_inventory_swap=False,
            )
        payload = request.call_args.kwargs["json"]
        self.assertEqual(payload["picked_serials"], ["S1", "S2"])
        self.assertIs(payload["allow_inventory_swap"], False)

    async def _run_bulk(self, mode, responses, complete_effect):
        class Config:
            async def get(self, key, *, default=None, **_kwargs):
                return {
                    "require_equipment_scan": False, "staging_location_id": "PACK_IN",
                    "enable_scan_location": False, "enable_scan_product": False,
                    "confirm_destination_container_each_group": False,
                    "require_staging_location_scan": False,
                }.get(key, default)

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

        prompts = []

        async def handset_input(prompt, **kwargs):
            prompts.append(prompt)
            return responses.pop(0)

        client = AsyncMock()
        client.handset_input.side_effect = handset_input
        detail = {
            "id": 5, "sequence": 1, "status": "RELEASED", "product_id": "SKU-1", "planned_quantity": 2,
            "actual_quantity": 0, "from_location_id": "A-01", "to_location_id": "TROLLEY-LOC",
        }
        task = {"id": 12, "status": "IN_PROGRESS", "container_id": "BULK-1"}
        complete = AsyncMock(side_effect=complete_effect)
        with patch.object(bulk_picking, "handset_session", return_value=Session()), \
             patch.object(bulk_picking, "_find_task", new=AsyncMock(return_value=task)), \
             patch.object(bulk_picking, "_claim_task", new=AsyncMock(return_value=task)), \
             patch.object(bulk_picking, "_fetch_task_details", new=AsyncMock(side_effect=[
                 [detail], [], [{**detail, "status": "COMPLETE", "actual_quantity": 2}],
             ])), \
             patch.object(bulk_picking, "_fetch_product", new=AsyncMock(return_value={
                 "description": "Scanner", "serial_capture": mode,
             })), \
             patch.object(bulk_picking, "_complete_group", new=complete), \
             patch.object(bulk_picking, "_move_container_to_staging", new=AsyncMock()), \
             patch.object(bulk_picking, "_cleanup_process", new=AsyncMock(return_value=False)):
            result = await bulk_picking.start(client, {"id": 7}, Config())
        return result, complete, prompts, client

    async def test_full_group_scans_serials_and_rescans_a_rejected_one(self):
        result, complete, prompts, client = await self._run_bulk(
            "FULL",
            ["Next", "2", "S1", "S2", "S9", "Next"],
            [RuntimeError("Serial S2 is not the allocated stock; a swap cannot be combined with a short pick"), None],
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(
            [call.kwargs["picked_serials"] for call in complete.await_args_list], [["S1", "S2"], ["S1", "S9"]],
        )
        self.assertTrue(any(p.startswith("Scan serial 1 of 2 picked") for p in prompts))
        self.assertTrue(any(p.startswith("Rescan serial 2 of 2") for p in prompts))

    async def test_whole_request_entry_rescans_the_group(self):
        from Handset.Common.Flows._api import ApiError
        error = ApiError("More serials were scanned than units are being picked", status=422, payload={
            "errors": {"serial_numbers": [{"index": None, "serial": None, "message": "too many"}]},
        })
        result, complete, prompts, _ = await self._run_bulk(
            "FULL", ["Next", "2", "S1", "S2", "T1", "T2", "Next"], [error, None],
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(complete.await_args.kwargs["picked_serials"], ["T1", "T2"])

    async def test_other_modes_complete_by_quantity(self):
        result, complete, prompts, _ = await self._run_bulk("OUT", ["Next", "2", "Next"], [None])
        self.assertEqual(result["status"], "ok")
        self.assertIsNone(complete.await_args.kwargs["picked_serials"])


if __name__ == "__main__":
    unittest.main()
