# Centralised logging

Warehouse Together writes the logs of all its services in one place. Administrators use them to find out why something failed. Developers use the same loggers in new code.

Logs explain what the software did. They are not a stock history. To see who changed stock and why, use the stock transactions instead.

## View the logs

1. Sign in as an administrator and open **Admin → Logs**.
2. Choose the service.
3. Choose a level, or leave **All Levels**.
4. Enter part of a message or logger name in **Search message or logger**.
5. Choose 50, 100, 200 or 500 entries, then **Apply**. The newest entries come first.
6. Select an entry to see its full message, the place in the code, any exception and the extra data.

**Refresh** reads the logs again. The page does not update by itself.

| Service | What it covers |
| --- | --- |
| Web Server | The web application and the API |
| Handset Server | Handset connections and processes |
| Scheduler Daemon | Scheduled jobs |
| Print Worker | Jobs sent to printers |
| Engine Operations | Loggers used by warehouse operations |

| Level | Use |
| --- | --- |
| `DEBUG` | Detail for developers. Not normally recorded. |
| `INFO` | Normal activity |
| `WARNING` | Something unexpected that did not stop the work |
| `ERROR` | A request or job failed |
| `CRITICAL` | A service cannot continue |

### Worked example

A user reports at 10:15 that a print did not arrive.

1. Open the print queue and note the job number and status.
2. In **Admin → Logs**, choose the print worker, search for the job number and choose **Apply**.
3. If the job failed, the message says why, such as a printer that did not answer.
4. If there is no entry, the worker did not take the job. Check that it is running and look for `401` or connection errors.

## Directory structure

```text
logs/
├── web/              # Web server
├── handset/          # Handset server
├── scheduler/        # Scheduler daemon
├── print_worker/     # Print worker entries written through the shared logger
├── engines/          # Warehouse operations
└── print-worker.log  # The print worker's own file, in Docker Compose
```

In Docker Compose these files are in the `service_logs` volume. The same messages go to the container output, so you can also read them on the host:

```bash
docker compose logs --since 15m web scheduler handset
```

## Format and rotation

- The shared log files hold one JSON object on each line.
- Each entry has `timestamp` (UTC), `level`, `service`, `logger`, `message`, `module`, `function` and `line`. It also has `exception` and extra fields when there are any.
- A file is rotated at 10 MB, and five older files are kept for each service.
- The page reads only the current file, not the older ones. Read those on the server.
- The print worker writes plain text to its own file. That file is not rotated, so manage its size on the server.

Handset tokens are removed before an entry is written. Other secrets are not detected, so code must not log them.

## Read the logs through the API

| Route | Returns |
| --- | --- |
| `GET /api/logs/services` | The services, and how many entries each has |
| `GET /api/logs/{service}` | Entries. Accepts `level`, `search` and `limit` (100 unless you set it, 1,000 at most). |
| `GET /api/logs/stats` | The size and number of files for each service |

Service names are `web`, `handset`, `scheduler`, `print_worker` and `engines`. These routes need a signed-in administrator. An API key does not work. To collect logs in another system, read the files or the container output.

## Developer usage

### Python logging

Use the logger for the service your code runs in:

```python
from Web.logging_config import get_web_logger

logger = get_web_logger(__name__)
logger.info("Order imported", extra={"order_id": "ORDER-100"})
```

| Function | Service |
| --- | --- |
| `get_web_logger` | `web` |
| `get_handset_logger` | `handset` |
| `get_scheduler_logger` | `scheduler` |
| `get_engine_logger` | `engines` |
| `get_print_worker_logger` | `print_worker` |

Start only the logger of the service that is running:

```python
from Web.logging_config import init_service_logger

init_service_logger("web")
```

This also captures ordinary `logging.getLogger(__name__)` calls in that process, so existing modules need no change.

### Best practices

1. **Include context.** Put IDs in `extra`, so that each one is a separate field.
2. **Keep secrets out.** Never log passwords, API keys, tokens or full customer details.
3. **Record exceptions.** Use `logger.exception(...)`, or `exc_info=True`, inside an `except` block.
4. **Choose the level.** Use `ERROR` when someone needs to act.
5. **Do not name an extra field after a standard one**, such as `message` or `module`. Python refuses it.

## Problems and what to do

| Problem | What to check |
| --- | --- |
| A service has no entries | The service has not started, or it writes to a different folder |
| An older error is missing | The file has rotated. Read `web.log.1` and the others on the server. |
| A log file cannot be written | The service account needs write access to `logs/` |

## Related guides

- [Monitoring](../user-guide/admin/monitoring.md)
- [Troubleshooting](../operations/troubleshooting.md)
- [Handset sessions and tracing](handset-session-control-and-tracing.md)
