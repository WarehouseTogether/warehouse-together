"""Write-offs and found stock ask for serials for IN_OUT and FULL products."""
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Processes.Stock import inventory_adjustment as adjustment


class _FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []
        self.alerts = []
        self.handset_token = "token"
        self.title = AsyncMock()
        self.refresh_desktop_ui = AsyncMock()

    async def handset_input(self, prompt, type="input", options=None, **fields):
        self.prompts.append(prompt)
        return self.responses.pop(0)

    async def alert(self, message, **fields):
        self.alerts.append(str(message))


class _Config:
    def __init__(self, **values):
        self.values = values

    async def get(self, name, default=None, **kwargs):
        return self.values.get(name, default)


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class NeedsSerialsTest(unittest.TestCase):
    def test_direct_write_offs_and_found_stock_need_serials(self):
        def needs(mode, change=-1, reconciliation="DIRECT", location=None):
            return adjustment._needs_serials(
                {"serial_capture": mode},
                quantity_change=change,
                reconciliation_mode=reconciliation,
                location=location if location is not None else {"id": "A1", "is_suspense": False},
            )

        self.assertTrue(needs("IN_OUT"))
        self.assertTrue(needs("FULL", change=3))
        for mode in ("NONE", "IN", "OUT"):
            self.assertFalse(needs(mode))
        self.assertFalse(needs("IN_OUT", reconciliation="SUSPEND"))
        self.assertFalse(needs("IN_OUT", change=0))
        # Stock reaches suspense without serials, so writing it off names none.
        self.assertFalse(needs("IN_OUT", location={"id": "SUSP", "is_suspense": True}))
        # Locations from an older server have no flag: ask for serials.
        self.assertTrue(needs("IN_OUT", location={"id": "A1"}))


class _AdjustmentHarness:
    async def _run(self, mode, quantity_change, responses, post_effect, *, is_suspense=False, **config):
        client = _FakeClient(responses)
        product = {"id": "SKU-1", "description": "Scanner", "serial_capture": mode}
        post = AsyncMock(side_effect=post_effect)
        with (
            patch.object(adjustment, "handset_session", return_value=_Session()),
            patch.object(adjustment, "_list_reason_codes_for_type", AsyncMock(return_value=["DAMAGE"])),
            patch.object(adjustment, "scan_location", AsyncMock(side_effect=[
                {"status": "ok", "outputs": {"location_id": "A1", "location": {"id": "A1", "is_suspense": is_suspense}}},
                {"status": "cancel", "outputs": {}},
            ])),
            patch.object(adjustment, "get_location", AsyncMock(return_value=(None, "Not found"))),
            patch.object(adjustment, "scan_product", AsyncMock(return_value={
                "status": "ok", "outputs": {"product": product, "product_id": "SKU-1"},
            })),
            patch.object(adjustment, "_resolve_owner", AsyncMock(return_value={"status": "ok", "owner_id": "OWN"})),
            patch.object(adjustment, "_capture_traceability", AsyncMock(return_value={"status": "ok", "outputs": {}})),
            patch.object(adjustment, "_load_inventory_scope", AsyncMock(return_value=config.pop("scope", {
                "rows": [], "on_hand": 5, "allocated": 0, "unallocated": 5,
            }))),
            patch.object(adjustment, "_resolve_quantity_change", AsyncMock(return_value={
                "status": "ok", "quantity_change": quantity_change, "counted_quantity": None,
            })),
            patch.object(adjustment, "_post_adjustment", post),
        ):
            await adjustment.start(
                client, {"id": 1}, _Config(container_scope_mode="loose_only", shortage_mode="never_suspend", **config),
            )
        return client, post


class AdjustmentSerialFlowTest(_AdjustmentHarness, unittest.IsolatedAsyncioTestCase):
    async def test_write_off_scans_serials_and_rescans_a_rejected_one(self):
        client, post = await self._run(
            "IN_OUT",
            -2,
            ["S1", "s1", "S2", "Confirm", "S3", "Confirm"],
            [ValueError("Serial S2 is allocated; release its allocation first"), {"operation_type": "ADJUSTMENT"}],
        )

        self.assertEqual(post.await_count, 2)
        self.assertEqual(post.await_args_list[0].kwargs["payload"]["serial_numbers"], ["S1", "S2"])
        self.assertEqual(post.await_args_list[1].kwargs["payload"]["serial_numbers"], ["S1", "S3"])
        self.assertTrue(client.prompts[0].startswith("Scan serial 1 of 2 removed"))
        self.assertIn("Serials: 2 scanned", client.prompts[3])
        self.assertIn("Serial s1 has already been scanned.", client.alerts)

    async def test_found_stock_scans_serials(self):
        client, post = await self._run(
            "FULL", 1, ["N1", "Confirm"], [{"operation_type": "ADJUSTMENT"}], surplus_mode="direct_adjustment",
        )

        self.assertEqual(post.await_args.kwargs["payload"]["serial_numbers"], ["N1"])
        self.assertTrue(client.prompts[0].startswith("Scan serial 1 of 1 found"))

    async def test_suspense_write_off_and_other_modes_send_no_serials(self):
        _, post = await self._run(
            "IN_OUT", -1, ["Confirm"], [{"operation_type": "ADJUSTMENT"}], is_suspense=True,
            # A setting saved by the earlier version is ignored.
            suspense_location_id="OTHER",
        )
        self.assertNotIn("serial_numbers", post.await_args.kwargs["payload"])

        _, post = await self._run("OUT", -1, ["Confirm"], [{"operation_type": "ADJUSTMENT"}])
        self.assertNotIn("serial_numbers", post.await_args.kwargs["payload"])

    async def test_back_from_confirm_returns_to_kept_serials(self):
        client, post = await self._run(
            "IN_OUT", -1, ["S1", "back", "Keep serials", "Confirm"], [{"operation_type": "ADJUSTMENT"}],
        )

        self.assertEqual(post.await_args.kwargs["payload"]["serial_numbers"], ["S1"])
        self.assertTrue(client.prompts[2].startswith("1 of 1 serials scanned"))


if __name__ == "__main__":
    unittest.main()


class StructuredAdjustmentErrorTest(_AdjustmentHarness, unittest.IsolatedAsyncioTestCase):
    async def test_indexed_entry_rescans_and_whole_request_entry_rescans_all(self):
        from Handset.Common.Flows._api import ApiError

        def rejection(entries):
            return ApiError("Serial rejected", status=400, payload={"errors": {"serial_numbers": entries}})

        client, post = await self._run(
            "IN_OUT",
            -2,
            ["S1", "S2", "Confirm", "S3", "Confirm", "T1", "T2", "Confirm"],
            [
                rejection([{"index": 0, "serial": "S1", "message": "Serial S1 is allocated"}]),
                rejection([{"index": None, "serial": None, "message": "Name one serial per unit adjusted"}]),
                {"operation_type": "ADJUSTMENT"},
            ],
        )
        self.assertEqual(
            [call.kwargs["payload"]["serial_numbers"] for call in post.await_args_list],
            [["S1", "S2"], ["S3", "S2"], ["T1", "T2"]],
        )


class AdjustmentHeldStockTest(_AdjustmentHarness, unittest.IsolatedAsyncioTestCase):
    async def test_decrease_may_reach_held_and_allocated_units(self):
        # 5 on hand, none free: the server releases holds and reallocates.
        _, post = await self._run(
            "NONE", -3, ["Confirm"], [{"operation_type": "ADJUSTMENT"}],
            scope={"rows": [], "on_hand": 5, "allocated": 2, "unallocated": 0},
        )
        self.assertEqual(post.await_args.kwargs["payload"]["quantity_change"], -3)
