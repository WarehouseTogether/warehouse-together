"""
Centralized Logging Configuration for Warehouse Together

This module provides a unified logging system for all components:
- Web Server
- Handset Server
- Scheduler
- Print Worker
- Engine operations

All logs are written to logs/ directory with JSON format and rotation.
"""

import json
import re
import logging
import logging.handlers
import sys
from datetime import datetime
from pathlib import Path

# Project root - go up one level from Web/
PROJECT_ROOT = Path(__file__).parent.parent
LOGS_DIR = PROJECT_ROOT / "logs"

# Service-specific log directories
LOG_DIRS = {
    "web": LOGS_DIR / "web",
    "handset": LOGS_DIR / "handset",
    "scheduler": LOGS_DIR / "scheduler",
    "print_worker": LOGS_DIR / "print_worker",
    "engines": LOGS_DIR / "engines",
}

_HANDLER_SERVICE_ATTR = "_warehouse_together_service"


# Legacy clients used bearer tokens in the user-route path. Redact at the
# formatting boundary too, so request messages, exception text and nested extra
# fields cannot expose a token through either the JSON file or console handler.
_HANDSET_USER_PATH = re.compile(r"(/handset/user/)([^/\s?\#\"'<>\\]+)")


def redact_handset_credentials(value):
    """Remove handset credentials from log text and structured log data."""
    if isinstance(value, str):
        return _HANDSET_USER_PATH.sub(
            lambda match: match.group(1) + (
                "self" if match.group(2) == "self" else "[REDACTED]"
            ), value
        )
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if str(key).lower().replace("_", "-") in {
                "x-handset-token", "handset-token", "handsettoken"
            } else redact_handset_credentials(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_handset_credentials(item) for item in value]
    return value


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        return redact_handset_credentials(super().format(record))


class JSONFormatter(logging.Formatter):
    """Format log records as JSON"""

    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname,
            "service": getattr(record, 'service', 'unknown'),
            "logger": record.name,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        # Add exception info if present
        if record.exc_info:
            log_data["exception"] = self.formatException(record.exc_info)

        # Add extra fields from record
        for key, value in record.__dict__.items():
            if key not in ['name', 'msg', 'args', 'created', 'filename', 'funcName',
                          'levelname', 'levelno', 'lineno', 'module', 'msecs',
                          'message', 'pathname', 'process', 'processName',
                          'relativeCreated', 'thread', 'threadName', 'exc_info',
                          'exc_text', 'stack_info', 'service']:
                try:
                    json.dumps(value)  # Test if serializable
                    log_data[key] = value
                except (TypeError, ValueError):
                    log_data[key] = str(value)

        return json.dumps(redact_handset_credentials(log_data))


class ServiceFilter(logging.Filter):
    """Add service name to all log records"""

    def __init__(self, service_name: str):
        super().__init__()
        self.service_name = service_name

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, 'service'):
            record.service = self.service_name
        return True


def setup_service_logger(
    service_name: str,
    level: int = logging.INFO,
    max_bytes: int = 10 * 1024 * 1024,  # 10MB default
    backup_count: int = 5,
    console_output: bool = True,
    capture_standard_logging: bool = False
) -> logging.Logger:
    """
    Set up a logger for a specific service with JSON formatting and rotation.

    Args:
        service_name: Name of the service (e.g., 'web', 'handset', 'scheduler')
        level: Logging level (default: INFO)
        max_bytes: Max size of each log file before rotation (default: 10MB)
        backup_count: Number of backup files to keep (default: 5)
        console_output: Whether to also output to console (default: True)
        capture_standard_logging: Also attach the service handlers to the root
            logger so existing logging.getLogger(__name__) calls for the current
            process are captured under this service.

    Returns:
        Configured logger instance
    """
    # Create logger
    logger = logging.getLogger(service_name)
    logger.setLevel(level)

    # Remove existing service handlers to avoid duplicates if initialization
    # runs again in the same process.
    logger.handlers.clear()
    logger.filters.clear()
    logger.propagate = False

    # Add service filter to inject service name into all records
    service_filter = ServiceFilter(service_name)
    logger.addFilter(service_filter)

    # Ensure log directory exists
    log_dir = LOG_DIRS.get(service_name, LOGS_DIR / service_name)
    log_dir.mkdir(parents=True, exist_ok=True)

    # Create rotating file handler with JSON formatter
    log_file = log_dir / f"{service_name}.log"
    file_handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding='utf-8'
    )
    file_handler.setLevel(level)
    setattr(file_handler, _HANDLER_SERVICE_ATTR, service_name)
    file_handler.addFilter(service_filter)

    # Use JSON formatter for file
    json_formatter = JSONFormatter()
    file_handler.setFormatter(json_formatter)
    logger.addHandler(file_handler)

    # Add console handler if requested
    if console_output:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        setattr(console_handler, _HANDLER_SERVICE_ATTR, service_name)
        console_handler.addFilter(service_filter)
        # Use standard formatting for console for readability
        console_formatter = RedactingFormatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        console_handler.setFormatter(console_formatter)
        logger.addHandler(console_handler)

    if capture_standard_logging:
        root_logger = logging.getLogger()
        root_logger.setLevel(min(root_logger.level or level, level))
        root_logger.handlers = [
            handler for handler in root_logger.handlers
            if getattr(handler, _HANDLER_SERVICE_ATTR, None) != service_name
        ]
        root_logger.addHandler(file_handler)
        if console_output:
            root_logger.addHandler(console_handler)

    logger.debug("%s logger initialized", service_name)

    return logger


def init_service_logger(
    service_name: str,
    level: int = logging.INFO,
    console_output: bool = True
) -> logging.Logger:
    """Initialize logging for one running service process."""
    return setup_service_logger(
        service_name,
        level=level,
        console_output=console_output,
        capture_standard_logging=True,
    )


def get_logger(name: str, service: str = "web") -> logging.Logger:
    """
    Get a child logger for a specific module/component.

    Args:
        name: Logger name (usually __name__ of the module)
        service: Service this logger belongs to

    Returns:
        Logger instance
    """
    parent_logger = logging.getLogger(service)
    if not parent_logger.handlers:
        # Parent logger not initialized, set it up
        setup_service_logger(service)

    return parent_logger.getChild(name)


# Convenience functions for common services
def get_web_logger(name: str) -> logging.Logger:
    """Get a logger for web service components"""
    return get_logger(name, "web")


def get_handset_logger(name: str) -> logging.Logger:
    """Get a logger for handset server components"""
    return get_logger(name, "handset")


def get_scheduler_logger(name: str) -> logging.Logger:
    """Get a logger for scheduler components"""
    return get_logger(name, "scheduler")


def get_engine_logger(name: str) -> logging.Logger:
    """Get a logger for engine operations (allocation, picking, etc.)"""
    return get_logger(name, "engines")


def get_print_worker_logger(name: str) -> logging.Logger:
    """Get a logger for print worker components"""
    return get_logger(name, "print_worker")


# Initialize common loggers
def init_all_loggers():
    """Initialize all service loggers.

    Prefer init_service_logger(service_name) during application startup. This
    helper exists for scripts that intentionally want every log file prepared.
    """
    setup_service_logger("web")
    setup_service_logger("handset")
    setup_service_logger("scheduler")
    setup_service_logger("print_worker")
    setup_service_logger("engines")
