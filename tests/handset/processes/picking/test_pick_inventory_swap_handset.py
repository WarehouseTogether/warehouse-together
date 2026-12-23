"""Handset pick flows pass the LP actually picked when inventory swaps are on."""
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
    """One task with one detail allocated against LP-A."""

    def __init__(self, completion_statuses=(200,)):
        self.completion_statuses = list(completion_statuses)
        self.completion_payloads = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def get(self, url, *, params=None, headers=None):
        if "/equipment" in url:
            return _Response(payload={"data": {"location_id": "TROLLEY-LOC"}})
        if "/products" in url:
            return _Response(payload={"data": {"description": "Test product"}})
        if url.endswith("/tasks"):
            status = (params or {}).get("filter[status]")
            if status == "IN_PROGRESS" and self.completion_statuses:
                return _Response(payload={"data": {"items": [{
                    "id": 101,
                    "container_id": "TOTE-1",
                    "details": [{
                        "id": 102,
                        "sequence": 1,
                        "status": "RELEASED",
                        "product_id": "SKU-1",
                        "planned_quantity": "5",
                        "from_location_id": "A-01",
                        "effective_from_container_id": "LP-A",
                        "to_container_id": "TOTE-1",
                    }],
                }]}})
            return _Response(payload={"data": {"items": []}})
        raise AssertionError(f"Unexpected GET {url} {params}")

    def post(self, url, *, json=None, headers=None):
        if "/task-details/102/complete" in url:
            self.completion_payloads.append(dict(json or {}))
            status = self.completion_statuses.pop(0)
            return _Response(status=status, text="" if status == 200 else "Picked stock does not match")
        if url.endswith("/logoff"):
            return _Response()
        raise AssertionError(f"Unexpected POST {url} {json}")


def _config(allow_inventory_swap):
    class Config:
        values = {
            "enable_scan_location": False,
            "enable_scan_item": False,
            "confirm_tote_with_scan": False,
            "allow_inventory_swap": allow_inventory_swap,
        }

        async def get(self, key, *, default=None, **kwargs):
            return self.values.get(key, default)

    return Config()


class _Client:
    handset_token = "token"

    def __init__(self, lp_scans=()):
        self.lp_scans = list(lp_scans)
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
        if prompt.startswith("Scan LP picked"):
            return self.lp_scans.pop(0)
        if "Confirm quantity" in prompt:
            return "5"
        raise AssertionError(f"Unexpected handset prompt: {prompt}")


async def _run_container_picking(session, client, allow):
    with patch.object(container_picking.aiohttp, "ClientSession", return_value=session), patch.object(
        container_picking, "call_trolley_scan_and_link_containers",
        new=AsyncMock(return_value={"status": "ok", "outputs": {"equipment_id": "TROLLEY-1"}}),
    ):
        return await container_picking.start(client, {"id": 7}, _config(allow))


class ContainerPickingInventorySwapTest(unittest.IsolatedAsyncioTestCase):
    async def test_setting_off_never_asks_for_the_lp(self):
        session, client = _Session(), _Client()
        result = await _run_container_picking(session, client, allow=False)
        self.assertEqual(result["status"], "ok")
        self.assertFalse(any(p.startswith("Scan LP picked") for p in client.prompts))
        self.assertNotIn("picked_container_id", session.completion_payloads[0])
        self.assertNotIn("allow_inventory_swap", session.completion_payloads[0])

    async def test_scanning_the_allocated_lp_sends_no_swap(self):
        session, client = _Session(), _Client(lp_scans=["lp-a"])
        await _run_container_picking(session, client, allow=True)
        self.assertIn("Scan LP picked\nAllocated LP LP-A", client.prompts)
        self.assertNotIn("picked_container_id", session.completion_payloads[0])

    async def test_scanning_another_lp_sends_it_with_the_setting(self):
        session, client = _Session(), _Client(lp_scans=["LP-B"])
        await _run_container_picking(session, client, allow=True)
        payload = session.completion_payloads[0]
        self.assertEqual(payload["picked_container_id"], "LP-B")
        self.assertIs(payload["allow_inventory_swap"], True)

    async def test_refused_swap_asks_for_the_lp_again(self):
        session, client = _Session(completion_statuses=[422, 200]), _Client(lp_scans=["LP-B", "LP-A"])
        await _run_container_picking(session, client, allow=True)
        self.assertEqual(session.completion_payloads[0]["picked_container_id"], "LP-B")
        self.assertNotIn("picked_container_id", session.completion_payloads[1])
        self.assertTrue(any("Picked stock does not match" in alert for alert in client.alerts))


class BulkPickingInventorySwapTest(unittest.IsolatedAsyncioTestCase):
    async def _payload(self, picked_container_id):
        with patch.object(bulk_picking, "_request_json", new=AsyncMock(return_value={})) as request:
            await bulk_picking._complete_group(
                None, {}, group=[{"id": 1}, {"id": 2}], user_id=7, quantity=10, source_location_id="A-01",
                scanned_product_id=None, destination_location_id="TROLLEY", destination_container_id="BULK-1",
                reason_code=None, generate_cycle_count_on_shortage=False, accept_short_as_fulfilment=False,
                picked_container_id=picked_container_id,
            )
        return request.call_args.kwargs["json"]

    async def test_group_completion_sends_the_picked_lp(self):
        payload = await self._payload("LP-B")
        self.assertEqual(payload["picked_container_id"], "LP-B")
        self.assertIs(payload["allow_inventory_swap"], True)

    async def test_group_completion_without_swap_is_unchanged(self):
        payload = await self._payload(None)
        self.assertNotIn("picked_container_id", payload)
        self.assertNotIn("allow_inventory_swap", payload)


if __name__ == "__main__":
    unittest.main()
