#!/usr/bin/env python3
"""
Print Worker Service

Standalone daemon that processes print jobs from the queue.
Can run on a different server than the web app for cloud printing.

Usage:
    python worker.py [--config config.yaml] [--debug]
"""

import argparse
import logging
import sys
import time
import signal
from pathlib import Path
from typing import Optional

import yaml
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from job_processor import JobProcessor


# Global flag for graceful shutdown
shutdown_requested = False


def signal_handler(signum, frame):
    """Handle shutdown signals gracefully."""
    global shutdown_requested
    logging.info(f"Received signal {signum}, shutting down gracefully...")
    shutdown_requested = True


class PrintWorker:
    """Main print worker service."""

    def __init__(
        self,
        config_path: str = 'config.yaml',
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        debug: bool = False,
    ):
        """Initialize worker with configuration.

        Args:
            config_path: Path to YAML configuration file
            api_url: Optional API URL override (overrides config file)
            api_key: Optional API key override (overrides config file)
            debug: Force debug logging
        """
        self.config_path = Path(config_path).expanduser().resolve()
        self.config = self._load_config(self.config_path)
        # Override API URL if provided
        if api_url:
            self.config['api_base_url'] = api_url
        if api_key is not None:
            self.config['api_key'] = api_key

        if debug:
            self.config['log_level'] = 'DEBUG'

        self._setup_logging()
        self._setup_http_session()

        self.processor = JobProcessor(
            self.session,
            self.config['api_base_url'],
            self.config.get('api_key'),
            self.config.get('max_retries', 3)
        )

        self.stats = {
            'jobs_processed': 0,
            'jobs_failed': 0,
            'start_time': time.time()
        }

        logging.info("Loaded config from %s", self.config_path)
        if api_url:
            logging.info("API URL overridden via command line: %s", api_url)
        if api_key is not None:
            if api_key:
                logging.info("API key overridden via command line")
            else:
                logging.warning("API key overridden via command line with a blank value")
        logging.info("Print Worker initialized")
        logging.info(f"API: {self.config['api_base_url']}")
        logging.info(f"Poll interval: {self.config['poll_interval']}s")
        if not self.config.get('api_key'):
            logging.warning(
                "No worker API key configured. Create a normal API key in the web app and set api_key in config.yaml."
            )

    def _load_config(self, config_path: Path) -> dict:
        """Load configuration from YAML file."""
        try:
            with config_path.open('r', encoding='utf-8') as f:
                return yaml.safe_load(f) or {}
        except FileNotFoundError:
            print(f"Config file not found: {config_path}", file=sys.stderr)
            print("Create config.yaml from config.example.yaml", file=sys.stderr)
            sys.exit(1)
        except yaml.YAMLError as e:
            print(f"Invalid YAML in config file: {e}", file=sys.stderr)
            sys.exit(1)

    def _setup_logging(self):
        """Configure logging based on config."""
        log_level_name = str(self.config.get('log_level', 'INFO')).upper()
        log_level = getattr(logging, log_level_name, logging.INFO)
        handlers = [logging.StreamHandler(sys.stdout)]

        log_file = self.config.get('log_file')
        if log_file:
            log_path = Path(log_file)
            if not log_path.is_absolute():
                log_path = self.config_path.parent / log_path
            log_path.parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_path, encoding='utf-8'))
            self.config['log_file'] = str(log_path)

        logging.basicConfig(
            level=log_level,
            format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
            handlers=handlers,
            force=True,
        )

    def _setup_http_session(self):
        """Create HTTP session with retry logic."""
        self.session = requests.Session()

        # Retry strategy
        retry_strategy = Retry(
            total=3,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST", "PATCH"]
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

        # Set API key if configured
        if self.config.get('api_key'):
            self.session.headers.update({
                'X-API-Key': self.config['api_key'],
                'X-Worker-ID': self.config.get('worker_id', 'default')
            })

    def process_jobs(self, jobs: list):
        """Process a batch of jobs.

        Args:
            jobs: List of job dictionaries from API
        """
        for job in jobs:
            if shutdown_requested:
                logging.info("Shutdown requested, stopping job processing")
                break

            try:
                logging.info(f"Processing job #{job['id']} (printer: {job.get('printer_name', 'unknown')})")

                success = self.processor.process_job(job)

                if success is None:
                    logging.info("Job #%s was already claimed by another worker", job['id'])
                elif success:
                    self.stats['jobs_processed'] += 1
                    logging.info(f"✓ Job #{job['id']} completed successfully")
                else:
                    self.stats['jobs_failed'] += 1
                    logging.warning(f"✗ Job #{job['id']} failed")

            except Exception as e:
                logging.error(f"Unexpected error processing job #{job['id']}: {e}", exc_info=True)
                self.stats['jobs_failed'] += 1

    def run(self):
        """Main worker loop."""
        logging.info("Print Worker started")
        logging.info(f"Press Ctrl+C to stop")

        # Register signal handlers for graceful shutdown
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)

        poll_interval = self.config['poll_interval']
        long_poll_timeout = float(self.config.get('long_poll_timeout', 30))
        request_timeout = max(10, int(long_poll_timeout) + 5)

        while not shutdown_requested:
            should_backoff = False
            try:
                # Fetch and process jobs
                jobs = self.poll_jobs(request_timeout)

                if jobs:
                    self.process_jobs(jobs)
                else:
                    # No jobs, log occasionally
                    if int(time.time()) % 60 == 0:  # Once per minute
                        logging.debug("No jobs in queue")

                # Log stats periodically
                if int(time.time()) % 300 == 0:  # Every 5 minutes
                    uptime = int(time.time() - self.stats['start_time'])
                    logging.info(
                        f"Stats: {self.stats['jobs_processed']} processed, "
                        f"{self.stats['jobs_failed']} failed, "
                        f"uptime: {uptime}s"
                    )

            except Exception as e:
                logging.error(f"Error in main loop: {e}", exc_info=True)
                should_backoff = True

            if should_backoff:
                time.sleep(poll_interval)

        logging.info("Print Worker shut down gracefully")
        logging.info(f"Final stats: {self.stats['jobs_processed']} processed, {self.stats['jobs_failed']} failed")

    def poll_jobs(self, timeout: int) -> list:
        """Fetch queued jobs, allowing a longer request timeout for long-poll waits."""
        try:
            url = f"{self.config['api_base_url']}/api/printing/jobs"
            params = {
                'status': 'queued',
                'worker_poll': '1',
                'limit': self.config.get('batch_size', 10),
                'wait': 'true' if self.config.get('enable_long_poll', True) else 'false',
                'timeout': self.config.get('long_poll_timeout', 30),
            }

            response = self.session.get(url, params=params, timeout=timeout)
            response.raise_for_status()

            data = response.json()
            jobs = data.get('jobs', [])

            if jobs:
                logging.info("Fetched %s queued job(s)", len(jobs))

            return jobs

        except requests.exceptions.ConnectionError:
            logging.error("Cannot connect to API at %s", self.config['api_base_url'])
            logging.error("Make sure the web app is running and the URL/port is correct")
            logging.error("Use --api-url or --api-port to override the config")
            return []
        except requests.exceptions.ReadTimeout:
            # Long-poll timeout is expected when the queue is idle.
            logging.debug("Long-poll timed out with no queued jobs")
            return []
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 401:
                logging.error("401 Unauthorized - Worker API key was rejected")
                logging.error("Check that the worker api_key matches an active API key in the web app")
            elif e.response.status_code == 403:
                logging.error("403 Forbidden - Authentication required")
                if self.session.headers.get('X-API-Key'):
                    logging.error(
                        "The worker sent an API key, but the endpoint still refused access. "
                        "Make sure you are using a normal active API key and that the route permits API-key access."
                    )
                else:
                    logging.error("The API endpoint requires authentication. Check your api_key in config.yaml")
            elif e.response.status_code == 404:
                logging.error("404 Not Found - API endpoint not found at %s", url)
                logging.error("Check your API URL is correct: %s", self.config['api_base_url'])
            elif e.response.status_code == 500:
                logging.error("500 Server Error - The web app failed while handling the print queue wait request")
            else:
                logging.error("HTTP error fetching jobs: %s", e)
            return []
        except requests.RequestException as e:
            logging.error("Failed to fetch jobs from API: %s", e)
            return []


def main():
    """Entry point."""
    parser = argparse.ArgumentParser(
        description='Print Worker Service',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python worker.py --debug
  python worker.py --api-port 5002
  python worker.py --api-url http://192.168.1.100:5000
  python worker.py --config production.yaml
        """
    )
    parser.add_argument('--config', default='config.yaml', help='Path to config file (default: config.yaml)')
    parser.add_argument('--debug', action='store_true', help='Enable debug logging')
    parser.add_argument('--api-url', help='API base URL (e.g., http://localhost:5002) - overrides config')
    parser.add_argument('--api-port', type=int, help='API port number (e.g., 5002) - constructs URL as http://localhost:PORT')
    parser.add_argument('--api-key', help='API key to use for worker authentication - overrides config')

    args = parser.parse_args()

    # Determine API URL
    api_url = None
    if args.api_url:
        api_url = args.api_url
    elif args.api_port:
        api_url = f"http://localhost:{args.api_port}"

    worker = PrintWorker(
        config_path=args.config,
        api_url=api_url,
        api_key=args.api_key,
        debug=args.debug,
    )
    worker.run()


if __name__ == '__main__':
    main()
