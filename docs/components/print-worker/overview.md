# Print worker

The print worker is an optional service that sends queued print jobs to your printers. Without it, labels stay in the queue. This page covers installing it, how it behaves and how another system can print through it. To add printers and design labels, see [labels and printers](../../user-guide/admin/labels-and-printers.md).

## How it works

1. A page, a handset or another system adds a job to the queue.
2. The worker asks the application for waiting jobs.
3. It claims a job, which moves from `queued` to `processing`.
4. It sends the data to the printer.
5. It records the job as `completed` or `failed`.

`completed` means the printer accepted the data. It does not prove that a label came out. A printer that has run out of labels may still accept data.

## Before you start

You need:

- a working installation, run with Docker Compose
- a printer that the server can reach, either on the network or through a CUPS queue
- an administrator, to create the API key.

| Connection type | Needs |
| --- | --- |
| `network` | The printer's address, and its port. The default port is `9100`. |
| `cups` | The name of a CUPS queue that the worker can use. |

USB printers are not supported. A job sent to one fails with "USB printing is not yet supported".

## Install the worker

1. In **Admin → Integration → API Keys**, create a key for the worker. Give it the capabilities `print-worker:read` and `print-worker:write` and nothing else. See [creating a key](../api-quick-start.md#1-create-an-api-key).
2. Copy `print_worker/config.example.yaml` to a file outside the source tree. It will hold a credential, so keep it out of source control.
3. Set `api_key` in that file to the new key.
4. In `.env`, set `PRINT_WORKER_CONFIG` to the path of the file.
5. In `.env`, add `printing` to `COMPOSE_PROFILES`. For example, `COMPOSE_PROFILES=database,printing`.
6. Start the service:

   ```bash
   docker compose --profile printing up -d print-worker
   ```

7. Send a test label from the application and check that the job reaches `completed`.

Compose connects the worker to `http://web:5002` and mounts the configuration read-only. After you change the file, restart the service.

## Configuration

| Setting | Default | Meaning |
| --- | --- | --- |
| `api_base_url` | none | The application's address. Compose supplies it. |
| `api_key` | none | Required. |
| `worker_id` | `worker-1` | A name for this worker. Give each worker its own. The application does not check this. |
| `batch_size` | `10` | The most jobs to fetch at once. |
| `enable_long_poll` | `true` | Waits for new jobs instead of asking repeatedly. |
| `long_poll_timeout` | `30` | How many seconds each wait lasts. |
| `poll_interval` | `5` | Seconds between checks. The gap grows after repeated errors. |
| `max_retries` | `3` | Extra attempts to record a finished job. It never prints again. |
| `log_level` | `INFO` | How much detail to log. |
| `log_file` | `logs/print-worker.log` | Where to write the log. |

The example file also lists `retry_delay`, `printer_timeout`, `health_check_port` and `enable_metrics`. The worker does not use them. The printer timeout is always 30 seconds.

### Use more than one worker

Several workers can share the queue safely, because each job is claimed by one of them only. You cannot tie a worker to certain printers. Every worker must be able to reach every printer.

## Print from another system

Give the calling system its own key with `printing:read` and `printing:write`. Do not reuse the worker's key.

| Request | Use |
| --- | --- |
| `GET /api/printers` | Lists active printers. Filters: `filter[active]`, `filter[kind]` (`label` or `document`) and `filter[q]`. |
| `GET /api/printables` | Lists the labels you can print. |
| `POST /api/print-jobs` | Adds a job. |
| `GET /api/print-jobs/{id}` | Reads one job. |
| `GET /api/print-jobs` | Lists jobs. Filters: `filter[printer_id]`, `filter[status]`, `page[number]` and `page[size]`. |

Name the printer with `printer_id` or `printer_code`, not both. Then supply exactly one kind of content.

| Content | Meaning |
| --- | --- |
| `page_name`, with optional `params` | A label designed in the application. It needs an active label printer. |
| `raw_content` | Printer text, such as ZPL. |
| `raw_content_base64` | Any bytes, such as a PDF. Set `content_type` to match, for example `application/pdf`. |

| Option | Default | Meaning |
| --- | --- | --- |
| `copies` | `1` | At least 1. |
| `priority` | `0` | A higher number prints first. Jobs with equal priority print oldest first. |
| `content_type` | `application/zpl` | The format of the raw content. |

This example prints two copies of a small label. The printer code is an example. `WMS_KEY` holds your API key, as in the [API quick start](../api-quick-start.md).

```bash
curl -X POST https://wms.example.com/api/print-jobs \
  -H "X-API-Key: $WMS_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "printer_code": "DOCK-1",
    "raw_content": "^XA^FO50,50^A0N,40,40^FDHello^FS^XZ",
    "copies": 2
  }'
```

A successful reply is `201`, with the job's `id` and the status `queued` inside `data`. Read the job again to follow it. Reads do not return the printable content.

`POST /api/print-jobs` has no `Idempotency-Key`. If you lose the reply, list recent jobs before you send it again, or you may print twice.

## Job statuses

| Status | Meaning |
| --- | --- |
| `queued` | Waiting. An administrator can cancel it. |
| `processing` | A worker has claimed it. |
| `completed` | The printer accepted the data. |
| `failed` | It could not be sent. The job shows the reason. |
| `cancelled` | An administrator cancelled it before a worker claimed it. |

## When the result is uncertain

The worker may send a label and then lose contact with the application. It tries to record the result up to `max_retries` more times. It never sends the label again.

If it still cannot confirm, it logs that the data was sent. The job may stay at `processing`. Look at the printer before you print again, because a reprint could give you two labels with the same licence plate.

## Check that it works

```bash
docker compose ps print-worker
docker compose logs --tail 100 print-worker
```

The worker also writes `print-worker.log` to the shared log volume. That file is not rotated, so check its size from time to time. **Admin → Printing → Print Queue** shows each job and its error.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| Jobs stay at `queued` | Check that the service is running. Confirm that `printing` is in `COMPOSE_PROFILES`. |
| `401` in the worker log | The `api_key` is wrong, or the key is disabled. |
| `403` in the worker log | The key lacks `print-worker:read` or `print-worker:write`. |
| Jobs fail with a connection error | Test the printer's address and port from the server. Check for a firewall. |
| Jobs complete but nothing prints | Check labels, ribbon and errors on the printer. Check that it understands the format you sent. |
| `422` when adding a job | Check that you gave one printer and one kind of content, and that the printer is active. |

## Development

Developers can run the worker directly from a source checkout after they install the Python dependencies:

```bash
cp print_worker/config.example.yaml print_worker/config.yaml
# Add a development API key to print_worker/config.yaml.
python print_worker/worker.py \
  --config print_worker/config.yaml \
  --api-url http://127.0.0.1:5002
```

This is for development only. For production, use Docker Compose. There is no supported systemd or Kubernetes installation.

## Related guides

- [Labels and printers](../../user-guide/admin/labels-and-printers.md)
- [Integration API](../integration-api.md)
- [Logging](../../features/logging.md)
