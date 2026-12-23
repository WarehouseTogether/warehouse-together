import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


HANDSET_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))

from Handset.Processes.Picking import bulk_picking


class BulkPickingGroupingTest(unittest.TestCase):
    def test_build_group_requires_exact_traceability_match(self):
        task = {"id": 10, "container_id": "BULK-1"}
        anchor = {
            "id": 1,
            "sequence": 1,
            "status": "IN_PROGRESS",
            "product_id": "SKU-1",
            "planned_quantity": "5",
            "actual_quantity": "0",
            "effective_from_location_id": "A-01-01",
            "effective_from_container_id": "LPN-1",
            "source_owner_id": "OWNER-1",
            "source_lot_id": 100,
            "source_lot_code": "LOT-1",
            "source_expiry_date": "2026-09-01",
            "source_attributes": {"grade": "A"},
            "to_container_id": "BULK-1",
        }
        same = {**anchor, "id": 2, "sequence": 2, "planned_quantity": "3"}
        different_lot = {**anchor, "id": 3, "sequence": 3, "source_lot_code": "LOT-2"}

        group = bulk_picking._build_group(
            task,
            [different_lot, same, anchor],
            anchor,
            "TROLLEY-LOC",
        )

        self.assertEqual([detail["id"] for detail in group], [1, 2])



class BulkPickingEquipmentTest(unittest.IsolatedAsyncioTestCase):
    async def test_claim_equipment_resumes_when_already_logged_on_to_user(self):
        class NoRequestSession:
            def request(self, *args, **kwargs):
                raise AssertionError("same-user equipment resume should not call logon")

        equipment = {
            "id": "TROLLEY-1",
            "equipment_type_id": "TROLLEY",
            "current_user_id": 7,
        }

        claimed = await bulk_picking._claim_equipment(
            NoRequestSession(),
            {},
            "TROLLEY-1",
            "7",
            equipment=equipment,
        )

        self.assertIs(claimed, equipment)

    async def test_claim_equipment_rejects_other_logged_on_user(self):
        equipment = {
            "id": "TROLLEY-1",
            "equipment_type_id": "TROLLEY",
            "current_user_id": 8,
        }

        with self.assertRaisesRegex(RuntimeError, "already in use"):
            await bulk_picking._claim_equipment(None, {}, "TROLLEY-1", 7, equipment=equipment)

    async def test_cleanup_logs_off_claimed_equipment(self):
        with patch.object(bulk_picking, "_logoff_equipment", new=AsyncMock()) as logoff:
            cleaned = await bulk_picking._cleanup_equipment(None, {}, "TROLLEY-1", 7)

        self.assertTrue(cleaned)
        logoff.assert_awaited_once_with(None, {}, "TROLLEY-1", 7)

    async def test_cleanup_does_not_hide_logoff_failure(self):
        with patch.object(
            bulk_picking,
            "_logoff_equipment",
            new=AsyncMock(side_effect=RuntimeError("already logged off")),
        ):
            cleaned = await bulk_picking._cleanup_equipment(None, {}, "TROLLEY-1", 7)

        self.assertFalse(cleaned)

    async def test_process_cleanup_releases_unfinished_task_and_equipment(self):
        task = {"id": 44, "status": "IN_PROGRESS"}
        with patch.object(bulk_picking, "_release_task", new=AsyncMock()) as release, patch.object(
            bulk_picking,
            "_cleanup_equipment",
            new=AsyncMock(return_value=True),
        ) as equipment_cleanup:
            cleaned = await bulk_picking._cleanup_process(
                None,
                {},
                task=task,
                process_succeeded=False,
                task_status_on_exit="RELEASED",
                clear_assignment_on_exit=True,
                equipment_id="TROLLEY-1",
                user_id=7,
            )

        self.assertTrue(cleaned)
        release.assert_awaited_once_with(None, {}, task, "RELEASED", True)
        equipment_cleanup.assert_awaited_once_with(None, {}, "TROLLEY-1", 7)

    async def test_fetch_equipment_raises_not_found_for_missing_equipment(self):
        class FakeResponse:
            status = 404

            async def json(self):
                return {"message": "Equipment not found"}

            async def text(self):
                return ""

        class FakeContext:
            async def __aenter__(self):
                return FakeResponse()

            async def __aexit__(self, exc_type, exc, tb):
                return False

        class FakeSession:
            def get(self, *args, **kwargs):
                return FakeContext()

        with self.assertRaisesRegex(RuntimeError, "Equipment not found"):
            await bulk_picking._fetch_equipment(FakeSession(), {}, "MISSING-TROLLEY")

    async def test_process_cleanup_keeps_completed_task_terminal(self):
        task = {"id": 44, "status": "COMPLETE"}
        with patch.object(bulk_picking, "_release_task", new=AsyncMock()) as release, patch.object(
            bulk_picking,
            "_cleanup_equipment",
            new=AsyncMock(return_value=True),
        ):
            await bulk_picking._cleanup_process(
                None,
                {},
                task=task,
                process_succeeded=True,
                task_status_on_exit="RELEASED",
                clear_assignment_on_exit=True,
                equipment_id="TROLLEY-1",
                user_id=7,
            )

        release.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()


class BulkPickingRecoveryTest(unittest.IsolatedAsyncioTestCase):
    async def test_completed_wave_owned_task_stages_without_forcing_wave_status(self):
        class Config:
            async def get(self, key, *, default=None, **_kwargs):
                return {"require_equipment_scan": False, "staging_location_id": "PACK_IN"}.get(key, default)

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

        client = AsyncMock()
        client.handset_input.return_value = "PACK_IN"
        task = {"id": 12, "wave_id": 128, "status": "COMPLETE", "container_id": "BULK-1"}
        with patch.object(bulk_picking, "handset_session", return_value=Session()), patch.object(
            bulk_picking, "_find_task", new=AsyncMock(return_value=task),
        ), patch.object(bulk_picking, "_fetch_task_details", new=AsyncMock(return_value=[{
            "status": "COMPLETE", "planned_quantity": 4, "actual_quantity": 4,
        }])), patch.object(bulk_picking, "_request_json", new=AsyncMock(return_value={})) as request:
            result = await bulk_picking.start(client, {"id": 7}, Config())
        self.assertEqual(result["status"], "ok")
        self.assertEqual(request.await_count, 1)
        self.assertEqual(request.call_args.args[1:3], ("POST", f"{bulk_picking.API_BASE_URL}/containers/movements"))

    async def test_completed_task_waiting_on_equipment_resumes_staging(self):
        task = {"id": 12, "status": "COMPLETE", "container_id": "BULK-1"}
        with patch.object(bulk_picking, "_fetch_tasks", new=AsyncMock(side_effect=[[], [task]])), patch.object(
            bulk_picking, "_fetch_equipment", new=AsyncMock(return_value={"location_id": "TROLLEY-LOC"}),
        ), patch.object(bulk_picking, "_request_json", new=AsyncMock(return_value={
            "items": [{"container_id": "BULK-1", "quantity": 4}],
        })):
            result = await bulk_picking._find_task(None, {}, work_selection_mode="AUTO_NEXT",
                task_type_filter=["PICK"], task_subtype_filter=["BULK_PICK"], task_status_to_pick="RELEASED",
                user_id=7, equipment_id="TROLLEY-1", client=None)
        self.assertEqual(result, task)
        with patch.object(bulk_picking, "_request_json", new=AsyncMock()) as request:
            await bulk_picking._claim_task(None, {}, task, 7, "TROLLEY-1", "IN_PROGRESS")
        request.assert_not_awaited()

    async def test_exiting_preserves_tote_and_equipment_for_resume(self):
        with patch.object(bulk_picking, "_request_json", new=AsyncMock()) as request:
            await bulk_picking._release_task(None, {}, {"id": 12}, "RELEASED", True)
        self.assertEqual(request.call_args.kwargs["json"]["clear"], ["user_id"])
