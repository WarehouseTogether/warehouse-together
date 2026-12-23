"""
Job Processor

Handles individual print job processing including:
- Raw data handling
- Status updates
- Retry logic
"""

import base64
import logging
from typing import Optional, Dict, Any

import requests

from printer_comm import PrinterCommunicator


logger = logging.getLogger(__name__)


class JobProcessor:
    """Processes individual print jobs."""

    def __init__(
        self,
        session: requests.Session,
        api_base_url: str,
        api_key: Optional[str] = None,
        max_retries: int = 3
    ):
        """Initialize job processor.

        Args:
            session: HTTP session for API calls
            api_base_url: Base URL for web app API
            api_key: Optional API key for authentication
            max_retries: Retries for recording completion, without resending print data
        """
        self.session = session
        self.api_base_url = api_base_url
        self.api_key = api_key
        self.max_retries = max_retries
        self.printer_comm = PrinterCommunicator()

    def process_job(self, job: Dict[str, Any]) -> Optional[bool]:
        """Process a single print job.

        Args:
            job: Job dictionary from API

        Returns:
            True if printing and completion recording succeed, False on failure
            (including unconfirmed completion), or None if the claim fails.
        """
        job_id = job['id']

        try:
            # Claim the job before doing any irreversible printer I/O. The API
            # only accepts this transition while the row is still queued.
            if not self._update_job_status(job_id, 'processing', expected_status='queued'):
                logger.info("Skipping job #%s because it is no longer queued", job_id)
                return None

            if job.get('job_type') == 'raw' and not (job.get('raw_content') or job.get('raw_content_base64')):
                detailed_job = self._get_job(job_id)
                if detailed_job:
                    job = detailed_job

            # Get print data (render template or use raw content)
            print_data = self._get_print_data(job)

            if not print_data:
                raise ValueError("No print data generated")

            # Get printer info
            printer = self._get_printer(job['printer_id'])

            if not printer:
                raise ValueError(f"Printer {job['printer_id']} not found")

            # Send to printer based on connection type
            connection_type = printer.get('connection_type', 'network')
            logger.info(f"Sending {len(print_data)} bytes to printer {printer['name']} via {connection_type}")

            if connection_type == 'network':
                if not printer.get('host'):
                    raise ValueError(f"Network printer {printer['name']} has no host configured")

                success = self.printer_comm.send_to_printer(
                    print_data=print_data,
                    printer_host=printer['host'],
                    printer_port=printer.get('port', 9100),
                    copies=job.get('copies', 1)
                )

            elif connection_type == 'cups':
                queue_name = printer.get('queue_name')
                if not queue_name:
                    raise ValueError(f"CUPS printer {printer['name']} has no queue_name configured")

                success = self.printer_comm.send_to_cups_printer(
                    print_data=print_data,
                    printer_name=queue_name,
                    copies=job.get('copies', 1)
                )

            elif connection_type == 'usb':
                # USB printing not yet implemented
                logger.error("USB printing not yet implemented")
                raise NotImplementedError("USB printing is not yet supported")

            else:
                raise ValueError(f"Unsupported connection type: {connection_type}")

            if not success:
                raise Exception("Failed to send data to printer")

        except Exception as e:
            logger.error(f"Job #{job_id} failed: {e}")

            # Update status to failed
            self._update_job_status(
                job_id,
                'failed',
                expected_status='processing',
                error_message=str(e)
            )

            return False

        # Printer I/O has succeeded. Retrying the job or marking it failed here
        # could cause duplicate labels; only retry the completion acknowledgement.
        for _ in range(max(0, self.max_retries) + 1):
            if self._update_job_status(job_id, 'completed', expected_status='processing'):
                return True
            current_job = self._get_job(job_id)
            if current_job and current_job.get('status') == 'completed':
                # The PATCH may have committed even if its response was lost.
                return True
            if current_job and current_job.get('status') != 'processing':
                break

        logger.error(
            "Job #%s was sent to the printer, but completion could not be confirmed. "
            "Print data will not be resent. Check the job status and physical output "
            "before manually retrying.",
            job_id,
        )
        return False

    def _get_print_data(self, job: Dict[str, Any]) -> Optional[bytes]:
        """Get raw print data for a job.

        Args:
            job: Job dictionary

        Returns:
            Print data as bytes, or None if failed
        """
        job_type = job.get('job_type', 'raw')

        if job_type == 'raw' and (job.get('raw_content') or job.get('raw_content_base64')):
            # Use raw content directly
            logger.debug("Using raw print content")
            if job.get('raw_content_base64'):
                return base64.b64decode(job['raw_content_base64'])
            return job['raw_content'].encode('utf-8')

        else:
            logger.error(f"Invalid job type or missing raw content: {job_type}")
            return None

    def _get_printer(self, printer_id: int) -> Optional[Dict[str, Any]]:
        """Fetch printer details from API.

        Args:
            printer_id: Printer ID

        Returns:
            Printer dictionary, or None if not found
        """
        try:
            url = f"{self.api_base_url}/api/printing/printers/{printer_id}"

            response = self.session.get(url, timeout=10)
            response.raise_for_status()

            return response.json()

        except requests.RequestException as e:
            logger.error(f"Failed to fetch printer {printer_id}: {e}")
            return None

    def _get_job(self, job_id: int) -> Optional[Dict[str, Any]]:
        """Fetch full job details from API."""
        try:
            url = f"{self.api_base_url}/api/printing/jobs/{job_id}"

            response = self.session.get(url, timeout=10)
            response.raise_for_status()

            return response.json()

        except requests.RequestException as e:
            logger.error(f"Failed to fetch job {job_id}: {e}")
            return None

    def _update_job_status(
        self,
        job_id: int,
        status: str,
        error_message: Optional[str] = None,
        expected_status: Optional[str] = None,
    ) -> bool:
        """Update job status via API.

        Args:
            job_id: Job ID
            status: New status ('processing', 'completed', 'failed')
            error_message: Optional error message for failed jobs
        """
        try:
            url = f"{self.api_base_url}/api/printing/jobs/{job_id}"

            payload = {'status': status}

            if status == 'processing':
                payload['started_at'] = self._get_timestamp()
            elif status in ['completed', 'failed']:
                payload['completed_at'] = self._get_timestamp()

            if error_message:
                payload['error_message'] = error_message
            if expected_status is not None:
                payload['expected_status'] = expected_status

            # Use PATCH to update specific fields
            response = self.session.patch(
                url,
                json=payload,
                timeout=10
            )
            response.raise_for_status()

            logger.debug(f"Updated job #{job_id} status to '{status}'")
            return True

        except requests.RequestException as e:
            logger.warning(f"Failed to update job #{job_id} status: {e}")
            return False

    def _get_timestamp(self) -> str:
        """Get current timestamp in ISO format."""
        from datetime import datetime
        return datetime.utcnow().isoformat()
