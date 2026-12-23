import unittest
from unittest.mock import patch

from Scheduler.tasks import cluster_wave_by_bulk_container_task as task_module


class FakeConfig:
    def __init__(self, values=None):
        self.values = values or {}

    def get(self, key, default=None, description=None, type=None):
        return self.values.get(key, default)


class ClusterWaveByBulkContainerTaskTest(unittest.TestCase):
    def test_normalize_task_type_and_subtype_defaults(self):
        self.assertEqual(task_module._normalize_task_type(None), "PICK")
        self.assertEqual(task_module._normalize_task_type(" move "), "MOVE")
        self.assertEqual(task_module._normalize_task_subtype(None), "BULK_PICK")
        self.assertEqual(task_module._normalize_task_subtype(" bulk pick "), "BULK PICK")

    def test_create_task_for_container_uses_configured_type_and_subtype(self):
        captured_payload = {}

        def fake_api_request(method, path, payload=None, params=None, timeout=60):
            captured_payload.update(payload or {})
            return {"data": {"id": 456}}

        with patch.object(task_module, "_api_request", side_effect=fake_api_request):
            task_id = task_module._create_pick_task_for_container(
                wave_id=7,
                wave_priority=80,
                container_lpn="W7_C001",
                container_type_id="TOTE",
                allocation_ids=[101, 102],
                task_type=" move ",
                task_subtype=" bulk_pick ",
                task_header_status="PLANNED",
                task_detail_status="RELEASED",
            )

        self.assertEqual(task_id, 456)
        self.assertEqual(captured_payload["task_type"], "MOVE")
        self.assertEqual(captured_payload["wave_id"], 7)
        self.assertEqual(captured_payload["task_subtype"], "BULK_PICK")
        self.assertEqual(captured_payload["details"][0]["status"], "RELEASED")

    def test_scheduler_reads_created_task_type_and_subtype_settings(self):
        config = FakeConfig(
            {
                "allowed_containers": "TOTE",
                "created_task_type": "move",
                "created_task_subtype": "bulk_move",
                "batch_size": 1,
            }
        )

        with patch.object(task_module, "_discover_waves", return_value=[{"id": 11, "name": "Wave 11"}]), patch.object(
            task_module,
            "_cluster_wave_by_bulk_container",
            return_value={
                "success": True,
                "containers_created": 1,
                "task_headers_created": 1,
                "task_details_created": 1,
                "allocations_split": 0,
                "total_volume_packed": 0,
                "created_task_ids": [456],
            },
        ) as cluster_mock:
            result = task_module.cluster_wave_by_bulk_container(config)

        self.assertTrue(result["success"])
        self.assertEqual(result["waves_processed"], 1)
        self.assertEqual(cluster_mock.call_args.kwargs["created_task_type"], "MOVE")
        self.assertEqual(cluster_mock.call_args.kwargs["created_task_subtype"], "BULK_MOVE")
        self.assertEqual(cluster_mock.call_args.kwargs["task_header_status"], "PLANNED")
        self.assertEqual(cluster_mock.call_args.kwargs["task_detail_status"], "PLANNED")

    def test_discover_waves_uses_pending_clustering_marker(self):
        captured_params = {}

        def fake_api_request(method, path, payload=None, params=None, timeout=60):
            captured_params.update(params or {})
            return {"data": [{"id": 7}]}

        with patch.object(task_module, "_api_request", side_effect=fake_api_request):
            waves = task_module._discover_waves(strategy_ids=["bulk"], limit=5)

        self.assertEqual(waves, [{"id": 7}])
        self.assertEqual(captured_params["filter[clustering_requested]"], "true")
        self.assertNotIn("filter[status]", captured_params)
        self.assertEqual(captured_params["filter[wave_strategy_id]"], "bulk")

    def test_no_uncovered_allocations_clears_request_without_duplicates(self):
        with patch.object(task_module, "_wave_ready_for_clustering", return_value=True), patch.object(
            task_module, "_load_container_types", return_value=[{"id": "TOTE", "cube": 10}]
        ), patch.object(task_module, "_get_wave_allocations", return_value=[]), patch.object(
            task_module, "_update_wave_status"
        ) as update_mock, patch.object(task_module, "_create_pick_task_for_container") as create_mock:
            result = task_module._cluster_wave_by_bulk_container(
                wave={"id": 7, "status": "CLUSTERING", "priority": 50},
                allowed_containers="TOTE",
            )

        self.assertTrue(result["success"])
        create_mock.assert_not_called()
        update_mock.assert_called_once_with(
            wave_id=7,
            new_status="READY",
            expected_status=None,
        )


if __name__ == "__main__":
    unittest.main()


def test_supplemental_work_in_released_wave_creates_released_tasks():
    allocations = [{"allocation_id": 123, "allocation_quantity": 2,
                    "order_id": "ORDER", "product_cube": 1, "allocation_volume": 2}]
    with patch.object(task_module, "_wave_ready_for_clustering", return_value=True), \
         patch.object(task_module, "_load_container_types", return_value=[{"id": "TOTE", "cube": 10}]), \
         patch.object(task_module, "_get_wave_allocations", return_value=allocations), \
         patch.object(task_module, "_update_wave_status"), \
         patch.object(task_module, "_create_pick_task_for_container", return_value=321) as create:
        result = task_module._cluster_wave_by_bulk_container(
            wave={"id": 7, "released_at": "2026-10-18T10:00:00Z"}, allowed_containers="TOTE")
    assert result["success"], result
    assert result["task_details_created"] == 1
    assert create.call_args.kwargs["task_header_status"] == "RELEASED"
    assert create.call_args.kwargs["task_detail_status"] == "RELEASED"
    assert create.call_args.kwargs["container_lpn"] == "W7_A123_C001"


def test_allocation_fetch_requests_only_uncovered_work():
    with patch.object(task_module, "_api_request", return_value={"allocations": []}) as request:
        assert task_module._get_wave_allocations(7) == []
    assert request.call_args.kwargs["params"]["uncovered_only"] == "true"
