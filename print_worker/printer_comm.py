"""
Printer Communicator

Handles sending print data to printers via various methods:
- Network printers (raw TCP socket)
- CUPS printers (future)
- USB printers (future)
"""

import logging
import socket
import time


logger = logging.getLogger(__name__)


class PrinterCommunicator:
    """Handles communication with printers."""

    def __init__(self, timeout: int = 30):
        """Initialize printer communicator.

        Args:
            timeout: Socket timeout in seconds
        """
        self.timeout = timeout

    def send_to_printer(
        self,
        print_data: bytes,
        printer_host: str,
        printer_port: int = 9100,
        copies: int = 1
    ) -> bool:
        """Send print data to network printer.

        Opens raw TCP socket to printer and sends data directly.
        This works for most label printers (Zebra, Datamax, etc.)
        that accept raw ZPL/EPL data on port 9100.

        Args:
            print_data: Raw print data (ZPL, EPL, etc.)
            printer_host: Printer IP address or hostname
            printer_port: Printer port (default 9100 for Zebra)
            copies: Number of copies to print

        Returns:
            True if successful, False otherwise
        """
        try:
            logger.info(f"Connecting to printer at {printer_host}:{printer_port}")

            # Create socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)

            try:
                # Connect to printer
                sock.connect((printer_host, printer_port))
                logger.debug(f"Connected to {printer_host}:{printer_port}")

                # Send data for each copy
                for copy_num in range(copies):
                    logger.debug(f"Sending copy {copy_num + 1}/{copies}")

                    bytes_sent = sock.sendall(print_data)

                    # Small delay between copies
                    if copy_num < copies - 1:
                        time.sleep(0.5)

                logger.info(f"✓ Successfully sent {len(print_data)} bytes to printer")
                return True

            finally:
                sock.close()
                logger.debug("Socket closed")

        except socket.timeout:
            logger.error(f"Timeout connecting to printer {printer_host}:{printer_port}")
            return False

        except socket.gaierror as e:
            logger.error(f"Failed to resolve printer hostname {printer_host}: {e}")
            return False

        except ConnectionRefusedError:
            logger.error(f"Connection refused by printer {printer_host}:{printer_port}")
            logger.error("Check that printer is online and port is correct")
            return False

        except OSError as e:
            logger.error(f"Network error communicating with printer: {e}")
            return False

        except Exception as e:
            logger.error(f"Unexpected error sending to printer: {e}", exc_info=True)
            return False

    def test_printer_connection(self, printer_host: str, printer_port: int = 9100) -> bool:
        """Test connection to printer without sending data.

        Args:
            printer_host: Printer IP or hostname
            printer_port: Printer port

        Returns:
            True if connection successful
        """
        try:
            logger.info(f"Testing connection to {printer_host}:{printer_port}")

            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5)  # Short timeout for connection test

            try:
                sock.connect((printer_host, printer_port))
                logger.info(f"✓ Printer {printer_host}:{printer_port} is reachable")
                return True
            finally:
                sock.close()

        except Exception as e:
            logger.error(f"✗ Cannot reach printer {printer_host}:{printer_port}: {e}")
            return False

    def send_to_cups_printer(
        self,
        print_data: bytes,
        printer_name: str,
        copies: int = 1
    ) -> bool:
        """Send print data via CUPS (for PDF/document printers).

        Args:
            print_data: PDF or other document data
            printer_name: CUPS printer queue name
            copies: Number of copies

        Returns:
            True if successful

        Note:
            Requires pycups library. Not implemented yet.
        """
        # TODO: Implement CUPS printing
        # import cups
        # conn = cups.Connection()
        # job_id = conn.printFile(printer_name, filename, title, options)

        logger.warning("CUPS printing not yet implemented")
        return False
