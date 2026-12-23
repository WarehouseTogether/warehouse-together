# Centralized Logging System

Warehouse Together uses a unified logging system that writes all logs to the `logs/` directory in JSON format with automatic rotation.

## Directory Structure

```text
logs/
├── web/              # Web server logs
├── handset/          # Handset server logs
├── scheduler/        # Scheduler daemon logs
├── print_worker/     # Print worker logs
└── engines/          # Engine operation logs (allocation, picking, replenishment)
```

## Features

- **JSON Format**: Logs are written as JSON lines for easy parsing.
- **Automatic Rotation**: Log files rotate at 10MB by default (5 backups kept).
- **Web Viewer**: View all logs through the admin panel in the web UI.
- **API Access**: REST API at `/api/logs` for programmatic access.
- **Service-scoped startup**: Each running service initializes only its own log stream, so unrelated logs are not created just because another service started.

## Developer Usage

### Python Logging
Use the service-specific loggers:
```python
from logging_config import get_web_logger
logger = get_web_logger(__name__)
logger.info("Processing order", extra={"order_id": "ORD123"})
```

At process startup, initialize the active service only:

```python
from logging_config import init_service_logger
init_service_logger("web")
```

### Best Practices
1. **Include context**: Use the `extra` parameter for structured data.
2. **Safety**: Never log sensitive data like passwords or API keys.
3. **Exceptions**: Use `exc_info=True` when logging exceptions.
