import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from Scheduler.tasks.allocation_queue_processor_task import allocation_queue_processor
from Web.api.allocations import AllocationExecutionSchema


class AllocationQueueProcessorTaskTest(unittest.TestCase):
    @patch("Scheduler.tasks.allocation_queue_processor_task.make_api_post_request")
    def test_shipped_job_settings_produce_a_valid_execution_request(self, make_request):
        manifest = Path(__file__).resolve().parents[2] / "deployment/engine_setup/manifest.json"
        job = next(
            job for job in json.loads(manifest.read_text())["scheduled_jobs"]
            if job["id"] == "Allocation Queue Processor"
        )
        config = Mock()
        config.get.return_value = job["settings"]["batch_size"]["value"]

        allocation_queue_processor(config)

        request = make_request.call_args.kwargs
        self.assertEqual(request["api_path"], "/api/allocations/executions")
        payload = AllocationExecutionSchema().load(request["payload"])
        self.assertLessEqual(payload["batch_size"], job["settings"]["batch_size"]["value"])
        self.assertEqual(payload["max_batches"], 20)
        self.assertFalse(payload["retry_failed"])
        make_request.assert_called_once()

    @patch("Scheduler.tasks.allocation_queue_processor_task.make_api_post_request")
    def test_legacy_oversized_batch_is_bounded_and_logged(self, make_request):
        config = Mock()
        config.get.return_value = 1000

        with self.assertLogs("Scheduler.tasks.allocation_queue_processor_task", level="WARNING") as logs:
            allocation_queue_processor(config)

        payload = AllocationExecutionSchema().load(make_request.call_args.kwargs["payload"])
        self.assertEqual(payload["batch_size"], 500)
        self.assertIn("batch_size=1000", logs.output[0])
        self.assertIn("using 500", logs.output[0])

    @patch("Scheduler.tasks.allocation_queue_processor_task.make_api_post_request")
    def test_existing_settings_stay_within_execution_contract(self, make_request):
        for configured, expected in ((None, 100), (0, 100), (1, 1), (100, 100), (500, 500), (1000, 500), (-5, 1)):
            with self.subTest(configured=configured):
                config = Mock()
                config.get.return_value = configured
                make_request.reset_mock()

                allocation_queue_processor(config)

                make_request.assert_called_once()
                payload = AllocationExecutionSchema().load(make_request.call_args.kwargs["payload"])
                self.assertEqual(payload["batch_size"], expected)

    @patch("Scheduler.tasks.allocation_queue_processor_task.make_api_post_request")
    def test_the_sweep_age_is_the_jobs_own_interval(self, make_request):
        for seconds, minutes in ((60, 1), (300, 5), (3600, 60), (90, 2), (None, 60)):
            with self.subTest(seconds=seconds):
                config = Mock()
                config.get.return_value = 100
                config.interval_seconds = seconds
                make_request.reset_mock()

                allocation_queue_processor(config)

                payload = AllocationExecutionSchema().load(make_request.call_args.kwargs["payload"])
                self.assertEqual(payload["sweep_max_age_minutes"], minutes)
                self.assertEqual(payload["sweep_max_groups"], 100)


if __name__ == "__main__":
    unittest.main()
