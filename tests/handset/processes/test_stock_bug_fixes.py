"""Handset regressions for count, adjustment and move fixes (no network)."""
import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp

HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[3] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Processes.Move import Move_Loose_Stock as loose
from Handset.Processes.Move import bin_to_bin_move as bin_move
from Handset.Processes.Move import move_lp
from Handset.Processes.Stock import inventory_adjustment as adjustment
from Handset.Processes.Stock import location_count


class _Client:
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


# --- 1. Count-mode adjustments send their snapshot and recount when stale ----

class CountAdjustmentSnapshotTest(unittest.IsolatedAsyncioTestCase):
    async def test_stale_count_is_recounted_against_fresh_stock(self):
        client = _Client(["Confirm", "Confirm"])
        product = {"id": "SKU-1", "description": "Widget", "serial_capture": "NONE"}
        post = AsyncMock(side_effect=[
            ValueError("Stock changed since it was counted: expected 10 on hand, now 8; recount and try again"),
            {"operation_type": "ADJUSTMENT"},
        ])
        scopes = [
            {"rows": [], "on_hand": 10, "allocated": 0, "unallocated": 10},
            {"rows": [], "on_hand": 8, "allocated": 0, "unallocated": 8},
        ]
        quantities = [
            {"status": "ok", "quantity_change": -2, "counted_quantity": 8},
            {"status": "ok", "quantity_change": -2, "counted_quantity": 6},
        ]
        with (
            patch.object(adjustment, "handset_session", return_value=_Session()),
            patch.object(adjustment, "_list_reason_codes_for_type", AsyncMock(return_value=["COUNT"])),
            patch.object(adjustment, "scan_location", AsyncMock(side_effect=[
                {"status": "ok", "outputs": {"location_id": "A1", "location": {"id": "A1"}}},
                {"status": "cancel", "outputs": {}},
            ])),
            patch.object(adjustment, "get_location", AsyncMock(return_value=(None, "Not found"))),
            patch.object(adjustment, "scan_product", AsyncMock(return_value={
                "status": "ok", "outputs": {"product": product, "product_id": "SKU-1"},
            })),
            patch.object(adjustment, "_resolve_owner", AsyncMock(return_value={"status": "ok", "owner_id": "OWN"})),
            patch.object(adjustment, "_capture_traceability", AsyncMock(return_value={"status": "ok", "outputs": {}})),
            patch.object(adjustment, "_load_inventory_scope", AsyncMock(side_effect=scopes)),
            patch.object(adjustment, "_resolve_quantity_change", AsyncMock(side_effect=quantities)),
            patch.object(adjustment, "_post_adjustment", post),
        ):
            await adjustment.start(
                client, {"id": 1},
                _Config(container_scope_mode="loose_only", shortage_mode="never_suspend", entry_mode="counted_quantity"),
            )

        self.assertEqual(post.await_count, 2)
        self.assertEqual(post.await_args_list[0].kwargs["payload"]["expected_scope_quantity"], 10)
        self.assertEqual(post.await_args_list[1].kwargs["payload"]["expected_scope_quantity"], 8)
        self.assertTrue(any("Count it again" in alert for alert in client.alerts))


# --- 2 and 6. Location count keeps lines on rejection; warns on write-off ----

class LocationCountSubmitTest(unittest.IsolatedAsyncioTestCase):
    async def _run(self, responses, submit, uncounted=None, mode="COUNT"):
        client = _Client(responses)
        release = AsyncMock()
        with (
            patch.object(location_count, "handset_session", return_value=_Session()),
            patch.object(location_count, "scan_location", AsyncMock(return_value={
                "status": "ok", "outputs": {"location_id": "A"},
            })),
            patch.object(location_count, "_stock_revision", AsyncMock(return_value="a" * 64)),
            patch.object(location_count, "_submit_location_count", submit),
            patch.object(location_count, "_uncounted_stock", AsyncMock(return_value=uncounted or [])),
            patch.object(location_count, "_release_task", release),
        ):
            await location_count.start(client, {"id": 7}, _Config(count_mode=mode, reason_code="COUNT"))
        return client, release

    async def test_rejected_submission_keeps_count_for_retry(self):
        submit = AsyncMock(side_effect=[
            ValueError("Stock is being changed by another operation; retry"),
            {"summary": {}, "count_mode": "COUNT", "posted": True},
        ])
        client, _ = await self._run(["Finish", "Submit", "Finish", "Submit"], submit)
        self.assertEqual(submit.await_count, 2)
        keys = [call.args[1]["Idempotency-Key"] for call in submit.await_args_list]
        self.assertEqual(keys[0], keys[1])
        self.assertTrue(any("Your counted lines are kept" in alert for alert in client.alerts))
        self.assertTrue(any("Location count submitted for A" in alert for alert in client.alerts))

    async def test_confirmation_warns_about_uncounted_write_off(self):
        submit = AsyncMock(return_value={"summary": {}, "count_mode": "COUNT", "posted": True})
        client, _ = await self._run(
            ["Finish", "Submit"], submit, uncounted=[("SKU-1", None, 12), ("SKU-2", "TOTE", 3)],
        )
        prompt = client.prompts[1]
        self.assertIn("WARNING: 15 unit(s) of 2 item(s) not counted will be written off", prompt)
        self.assertIn("SKU-2 in TOTE: -3", prompt)

    async def test_check_count_does_not_warn(self):
        submit = AsyncMock(return_value={"summary": {}, "count_mode": "COUNT_CHECK", "posted": False})
        client, _ = await self._run(["Finish", "Submit"], submit, uncounted=[("SKU-1", None, 12)], mode="COUNT_CHECK")
        self.assertEqual(client.prompts[1], "Submit COUNT_CHECK for A?")

    def test_uncounted_stock_ignores_captured_products_and_zero_rows(self):
        rows = [
            {"product_id": "SKU-1", "container_id": None, "quantity": 5},
            {"product_id": "SKU-2", "container_id": None, "quantity": 4},
            {"product_id": "SKU-3", "container_id": None, "quantity": 0},
        ]
        response = MagicMock(status=200)
        response.json = AsyncMock(return_value={"data": rows, "meta": {"page": {"total_pages": 1}}})
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=response)
        context.__aexit__ = AsyncMock(return_value=False)
        session = MagicMock()
        session.get = MagicMock(return_value=context)
        lines = {("SKU-1",): {"product_id": "SKU-1", "container_id": None}}
        result = asyncio.run(location_count._uncounted_stock(session, {}, location_id="A", lines_by_key=lines))
        self.assertEqual(result, [("SKU-2", None, 4)])


# --- 3. Bin-to-bin move describes what happens to allocated stock ------------

class BinMovePolicyTest(unittest.TestCase):
    def test_confirm_prompt_per_policy(self):
        self.assertEqual(bin_move._confirm_prompt("A", "B", 0, "BLOCK"), "Move all from A to B?")
        self.assertIsNone(bin_move._confirm_prompt("A", "B", 3, "BLOCK"))
        self.assertIn("move with their allocations", bin_move._confirm_prompt("A", "B", 3, "MOVE"))
        self.assertIn("will be deallocated", bin_move._confirm_prompt("A", "B", 3, "DEALLOCATE"))
        self.assertIn("must stay in A", bin_move._confirm_prompt("A", "B", 3, "UNALLOCATED_ONLY"))

    def test_result_message_reports_stock_left_behind(self):
        message = bin_move._move_result_message({"moved_quantity": 3, "left_allocated_quantity": 10})
        self.assertIn("3 unit(s) moved", message)
        self.assertIn("Allocated left behind: 10", message)


# --- 4 and 8. Move Loose Stock picks a loose layer ----------------------------

class MoveLooseLayerTest(unittest.TestCase):
    def test_layers_group_free_loose_stock_and_skip_containers(self):
        layers = loose._group_loose_layers([
            {"id": 1, "owner_id": "O", "lot_id": 5, "lot_code": "A", "condition_code": "GOOD", "unallocated_quantity": 4},
            {"id": 2, "owner_id": "O", "lot_id": 5, "lot_code": "A", "condition_code": "GOOD", "unallocated_quantity": 2},
            {"id": 3, "owner_id": "O", "lot_id": 6, "lot_code": "B", "condition_code": "GOOD", "unallocated_quantity": 3},
            {"id": 4, "owner_id": "O", "lot_id": 6, "lot_code": "B", "container_id": "TOTE", "unallocated_quantity": 9},
            {"id": 5, "owner_id": "O", "lot_id": 7, "lot_code": "C", "unallocated_quantity": 0},
        ])
        self.assertEqual([(layer["lot_code"], layer["free"], layer["inventory_id"]) for layer in layers],
                         [("A", 6, 1), ("B", 3, 3)])
        self.assertEqual(
            loose._layer_payload(layers[1]),
            {"match_layer": True, "lot_id": 6, "expiry_date": None, "condition_code": "GOOD", "owner_id": "O"},
        )


# --- 7. LP move never reports a network error as success ---------------------

class MoveLpNetworkErrorTest(unittest.TestCase):
    def test_network_error_raises(self):
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientConnectionError("connection reset"))
        with patch.object(move_lp, "handset_session", return_value=_SessionWith(session)):
            with self.assertRaisesRegex(ValueError, "The move was not confirmed"):
                asyncio.run(move_lp.post_move("LP1", "B1", "token"))


class _SessionWith:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *args):
        return False


if __name__ == "__main__":
    unittest.main()
