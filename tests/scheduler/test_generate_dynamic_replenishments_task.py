import unittest
from unittest.mock import patch

from Scheduler.tasks.generate_dynamic_replenishments_task import generate_dynamic_replenishments


class _Config:
    def __init__(self, values=None):
        self.values = values or {}
        self.calls = []

    def get(self, key, default=None, **metadata):
        self.calls.append((key, default, metadata))
        return self.values.get(key, default)


class GenerateDynamicReplenishmentsTaskTest(unittest.TestCase):
    @patch("Scheduler.tasks.generate_dynamic_replenishments_task.make_api_post_request")
    def test_uses_waved_dynamic_defaults(self, make_request):
        generate_dynamic_replenishments()

        make_request.assert_called_once_with(
            api_path="/api/replenishments/generate-dynamic",
            task_name_for_logging="Generate Dynamic Replenishments Task",
            success_return_message_prefix="Dynamic replenishments API call successful",
            timeout=300,
            payload={
                "task_header_status": "RELEASED",
                "task_detail_status": "RELEASED",
                "order_statuses_to_consider": "",
                "only_consider_orders_in_waves": True,
                "wave_statuses_to_consider": "",
                "area_id": None,
                "max_skus_per_location": 1,
                "destination_strategy": "TOP_UP_FIRST",
                "batch_size": 500,
            },
        )

    @patch("Scheduler.tasks.generate_dynamic_replenishments_task.make_api_post_request")
    def test_passes_configured_dynamic_settings(self, make_request):
        config = _Config({
            "task_header_status": "planned",
            "task_detail_status": "released",
            "allocation_template_id": 9,
            "order_statuses_to_consider": "released, ready",
            "only_consider_orders_in_waves": False,
            "wave_statuses_to_consider": "released",
            "area_id": "GROUND",
            "max_skus_per_location": 3,
            "destination_strategy": "empty_first",
            "batch_size": 25,
        })

        generate_dynamic_replenishments(config=config)

        make_request.assert_called_once_with(
            api_path="/api/replenishments/generate-dynamic",
            task_name_for_logging="Generate Dynamic Replenishments Task",
            success_return_message_prefix="Dynamic replenishments API call successful",
            timeout=300,
            payload={
                "task_header_status": "PLANNED",
                "task_detail_status": "RELEASED",
                "order_statuses_to_consider": "released, ready",
                "only_consider_orders_in_waves": False,
                "wave_statuses_to_consider": "released",
                "area_id": "GROUND",
                "max_skus_per_location": 3,
                "destination_strategy": "EMPTY_FIRST",
                "batch_size": 25,
                "allocation_template_id": 9,
            },
        )

        destination_call = next(call for call in config.calls if call[0] == "destination_strategy")
        self.assertEqual(destination_call[2]["options"], ["TOP_UP_FIRST", "EMPTY_FIRST", "SORT_SEQUENCE"])


if __name__ == "__main__":
    unittest.main()
