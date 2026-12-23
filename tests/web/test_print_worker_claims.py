import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import requests
import pytest


PRINT_WORKER_ROOT = Path(__file__).resolve().parents[2] / "print_worker"
if str(PRINT_WORKER_ROOT) not in sys.path:
    sys.path.insert(0, str(PRINT_WORKER_ROOT))

from job_processor import JobProcessor


class _Response:
    def __init__(self, *, error=None):
        self.error = error

    def raise_for_status(self):
        if self.error:
            raise self.error


class PrintWorkerClaimTest(unittest.TestCase):
    def test_processing_transition_includes_expected_queued_status(self):
        session = MagicMock()
        session.patch.return_value = _Response()
        processor = JobProcessor(session, "http://wms.test", None)

        claimed = processor._update_job_status(42, "processing", expected_status="queued")

        self.assertTrue(claimed)
        payload = session.patch.call_args.kwargs["json"]
        self.assertEqual(payload["status"], "processing")
        self.assertEqual(payload["expected_status"], "queued")

    def test_job_is_not_printed_when_claim_loses_race(self):
        session = MagicMock()
        session.patch.return_value = _Response(error=requests.HTTPError("409 Conflict"))
        processor = JobProcessor(session, "http://wms.test", None)
        processor.printer_comm = MagicMock()

        result = processor.process_job({"id": 42, "printer_id": 7, "job_type": "raw", "raw_content": "^XA^XZ"})

        self.assertIsNone(result)
        session.get.assert_not_called()
        processor.printer_comm.send_to_printer.assert_not_called()


if __name__ == "__main__":
    unittest.main()


@pytest.fixture
def processor():
    session = MagicMock()
    session.patch.return_value = _Response()
    processor = JobProcessor(session, "http://wms.test", max_retries=2)
    processor._get_printer = MagicMock(return_value={
        "name": "Labels", "connection_type": "network", "host": "printer.test",
    })
    processor._get_job = MagicMock(return_value={"status": "processing"})
    processor.printer_comm = MagicMock()
    processor.printer_comm.send_to_printer.return_value = True
    return processor


PRINT_JOB = {"id": 42, "printer_id": 7, "job_type": "raw", "raw_content": "^XA^XZ"}


def test_completion_retry_does_not_resend_print_data(processor):
    processor.session.patch.side_effect = [
        _Response(), _Response(error=requests.Timeout("lost response")), _Response(),
    ]

    assert processor.process_job(PRINT_JOB) is True
    processor.printer_comm.send_to_printer.assert_called_once()
    payloads = [call.kwargs['json'] for call in processor.session.patch.call_args_list]
    assert [payload['status'] for payload in payloads] == ['processing', 'completed', 'completed']
    assert all(payload['expected_status'] == 'processing' for payload in payloads[1:])


def test_lost_completion_response_is_confirmed_by_reading_job(processor):
    processor.session.patch.side_effect = [_Response(), _Response(error=requests.Timeout())]
    processor._get_job.return_value = {"status": "completed"}

    assert processor.process_job(PRINT_JOB) is True
    processor.printer_comm.send_to_printer.assert_called_once()
    assert processor.session.patch.call_count == 2


@pytest.mark.parametrize('current_job', [{"status": "processing"}, None])
def test_unconfirmed_completion_is_not_reported_as_success_or_marked_failed(processor, current_job, caplog):
    processor.session.patch.side_effect = [_Response()] + [_Response(error=requests.Timeout())] * 3
    processor._get_job.return_value = current_job

    assert processor.process_job(PRINT_JOB) is False
    processor.printer_comm.send_to_printer.assert_called_once()
    assert [call.kwargs['json']['status'] for call in processor.session.patch.call_args_list] == [
        'processing', 'completed', 'completed', 'completed',
    ]
    assert 'was sent to the printer, but completion could not be confirmed' in caplog.text


def test_completion_does_not_overwrite_a_cancelled_job(processor):
    processor.session.patch.side_effect = [_Response(), _Response(error=requests.HTTPError('409 Conflict'))]
    processor._get_job.return_value = {"status": "cancelled"}

    assert processor.process_job(PRINT_JOB) is False
    assert processor.session.patch.call_count == 2
    processor.printer_comm.send_to_printer.assert_called_once()


def test_send_failure_still_records_failed_status(processor):
    processor.printer_comm.send_to_printer.return_value = False

    assert processor.process_job(PRINT_JOB) is False
    assert [call.kwargs['json']['status'] for call in processor.session.patch.call_args_list] == [
        'processing', 'failed',
    ]
