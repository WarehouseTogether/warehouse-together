import unittest
from unittest.mock import Mock, patch

from Scheduler.tasks.generate_replenishments_task import generate_replenishments


class GenerateReplenishmentsTaskTest(unittest.TestCase):
    @patch("Scheduler.tasks.generate_replenishments_task.make_api_post_request")
    def test_uses_released_status_by_default(self, make_request):
        generate_replenishments()

        make_request.assert_called_once_with(
            api_path="/api/replenishments/generate-min-max",
            task_name_for_logging="Generate Replenishments Task",
            success_return_message_prefix="Replenishments API call successful",
            timeout=300,
            payload={
                "task_header_status": "RELEASED",
                "task_detail_status": "RELEASED",
            },
        )

    @patch("Scheduler.tasks.generate_replenishments_task.make_api_post_request")
    def test_passes_configured_task_statuses(self, make_request):
        config = Mock()
        config.get.side_effect = ["planned", "released", 0]

        generate_replenishments(config=config)

        self.assertEqual(config.get.call_count, 3)
        make_request.assert_called_once_with(
            api_path="/api/replenishments/generate-min-max",
            task_name_for_logging="Generate Replenishments Task",
            success_return_message_prefix="Replenishments API call successful",
            timeout=300,
            payload={
                "task_header_status": "PLANNED",
                "task_detail_status": "RELEASED",
            },
        )

    @patch("Scheduler.tasks.generate_replenishments_task.make_api_post_request")
    def test_passes_configured_allocation_template(self, make_request):
        config = Mock()
        config.get.side_effect = ["released", "released", 7]

        generate_replenishments(config=config)

        make_request.assert_called_once_with(
            api_path="/api/replenishments/generate-min-max",
            task_name_for_logging="Generate Replenishments Task",
            success_return_message_prefix="Replenishments API call successful",
            timeout=300,
            payload={
                "task_header_status": "RELEASED",
                "task_detail_status": "RELEASED",
                "allocation_template_id": 7,
            },
        )


if __name__ == "__main__":
    unittest.main()
