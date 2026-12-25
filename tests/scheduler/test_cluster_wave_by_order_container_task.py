import unittest
from unittest.mock import patch

from Scheduler.tasks import cluster_wave_by_order_container_task as task_module


class FakeConfig:
    def __init__(self, values=None):
        self.values = values or {}

    def get(self, key, default=None, description=None, type=None):
        return self.values.get(key, default)


class ClusterWaveByOrderContainerTaskTest(unittest.TestCase):
    def test_normalize_task_type_falls_back_to_pick(self):
        self.assertEqual(task_module._normalize_task_type(None), "PICK")
        self.assertEqual(task_module._normalize_task_type("  "), "PICK")
        self.assertEqual(task_module._normalize_task_type("move"), "MOVE")

    def test_clustering_is_one_engine_call_through_the_api(self):
        calls = []

        def fake_api_request(method, path, payload=None, params=None, timeout=60):
            calls.append((method, path, payload))
            return {"data": {"success": True, "wave_id": 7, "containers_created": 2, "task_headers_created": 2,
                             "task_details_created": 3, "allocations_split": 1, "total_volume_packed": 9, "errors": []}}

        with patch.object(task_module, "_api_request", side_effect=fake_api_request):
            result = task_module._cluster_wave_by_order_container(
                wave={"id": 7}, allowed_containers="TOTE", created_task_type=" move ",
                task_header_status="PLANNED", task_detail_status="RELEASED",
            )

        self.assertEqual(calls, [("POST", "/api/waves/7/cluster", {
            "allowed_containers": "TOTE", "created_task_type": "MOVE",
            "task_header_status": "PLANNED", "task_detail_status": "RELEASED",
        })])
        self.assertTrue(result["success"])
        self.assertEqual(result["task_details_created"], 3)

    def test_an_api_failure_is_reported_not_raised(self):
        with patch.object(task_module, "_api_request", side_effect=task_module.SchedulerApiError("boom")):
            result = task_module._cluster_wave_by_order_container(wave={"id": 7}, allowed_containers="TOTE")
        self.assertFalse(result["success"])
        self.assertIn("boom", result["errors"][0])

    def test_scheduler_reads_created_task_type_setting(self):
        config = FakeConfig(
            {
                "allowed_containers": "TOTE",
                "created_task_type": "move",
                "batch_size": 1,
            }
        )

        with patch.object(task_module, "_discover_waves", return_value=[{"id": 11, "name": "Wave 11"}]), patch.object(
            task_module,
            "_cluster_wave_by_order_container",
            return_value={
                "success": True,
                "containers_created": 1,
                "task_headers_created": 1,
                "task_details_created": 1,
                "allocations_split": 0,
            },
        ) as cluster_mock:
            result = task_module.cluster_wave_by_order_container(config)

        self.assertTrue(result["success"])
        self.assertEqual(result["waves_processed"], 1)
        self.assertEqual(cluster_mock.call_args.kwargs["created_task_type"], "MOVE")

    def test_subtypes_reach_the_api_when_set(self):
        config = FakeConfig({
            "allowed_containers": "CAGE", "created_task_subtype": "store_pick", "full_pallet_subtype": "FULL_PALLET",
        })
        with patch.object(task_module, "_discover_waves", return_value=[{"id": 11, "name": "Stores"}]), patch.object(
            task_module, "_api_request", return_value={"data": {"success": True, "containers_created": 1}},
        ) as api:
            self.assertTrue(task_module.cluster_wave_by_order_container(config)["success"])
        payload = api.call_args.kwargs.get("payload") or api.call_args.args[2]
        self.assertEqual(payload["created_task_subtype"], "STORE_PICK")
        self.assertEqual(payload["full_pallet_subtype"], "FULL_PALLET")

    def test_discover_waves_uses_pending_clustering_marker(self):
        captured_params = {}

        def fake_api_request(method, path, payload=None, params=None, timeout=60):
            captured_params.update(params or {})
            return {"data": [{"id": 7}]}

        with patch.object(task_module, "_api_request", side_effect=fake_api_request):
            waves = task_module._discover_waves(strategy_ids=["single"], limit=5)

        self.assertEqual(waves, [{"id": 7}])
        self.assertEqual(captured_params["filter[clustering_requested]"], "true")
        self.assertNotIn("filter[status]", captured_params)
        self.assertEqual(captured_params["filter[wave_strategy_id]"], "single")


if __name__ == "__main__":
    unittest.main()
