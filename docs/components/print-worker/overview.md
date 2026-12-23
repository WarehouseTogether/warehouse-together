# Print Worker

The Print Worker is an optional Warehouse Together service that claims queued
print jobs and sends them to network printers. The supported production
topology runs it from the repository's Docker Compose configuration alongside
the other Warehouse Together services.

## Enable the service

1. Copy `print_worker/config.example.yaml` to a credential-bearing configuration
   file outside source control.
2. In Warehouse Together, create an API key for the worker and set it as
   `api_key` in that configuration.
3. Set `PRINT_WORKER_CONFIG` in `.env` to the configuration path.
4. Add `printing` to `COMPOSE_PROFILES`.
5. Start or recreate the service:

   ```bash
   docker compose --profile printing up -d print-worker
   ```

The Compose service connects to Web through the internal URL
`http://web:5002`. Its configuration is mounted read-only.

## Queueing and tracking jobs

Operational consumers use `GET /api/printers` (with optional `filter[active]`,
`filter[kind]`, and pagination) and `POST /api/print-jobs`. Provide exactly one
printer selector, `printer_id` or `printer_code`, and exactly one content source:

- `page_name`, with optional `params`, renders a permitted label template on the
  server and stores its resulting ZPL. This requires an active label printer.
- `raw_content` supplies UTF-8 text.
- `raw_content_base64` supplies arbitrary bytes, with `content_type` identifying
  the format, such as `application/pdf`.

Optional `copies` must be positive, and `priority` determines queue preference.
All three forms create immutable raw worker payloads. A successful response is
HTTP 201 with `{ "data": { "id": 123, "status": "queued", ... } }`.
`GET /api/print-jobs/{id}` reads progress, while `GET /api/print-jobs` supports
`filter[printer_id]`, `filter[status]`, `page[number]`, and `page[size]`.
These reads omit the actual printable content.

The older `POST /api/printing/jobs` endpoint remains an internal adapter to the
same enqueue service, with its original response envelope. New GUI and handset consumers use `/api/print-jobs`.

Printer configuration remains administrative. Worker payload retrieval and
conditional claim/acknowledgement remain under `/api/printing/jobs`; a printing
capability does not grant worker mutation access. Restricted worker integration
keys need `print-worker:read` and `print-worker:write`, while operational keys
use `printing:read` and `printing:write`.

## Configuration

The example configuration documents polling, retry, printer timeout, logging,
and worker identity settings. Each worker must have a unique `worker_id`.
Configuration files can contain API credentials and must not be committed.

`max_retries` controls additional attempts to record a completed job after sending
its data to the printer. These attempts only update job status; they never resend
print data. If a response is lost, the worker reads the job to check whether the
completion was recorded. Updates are conditional on the job still being processing,
so they do not overwrite a cancellation.

If completion still cannot be confirmed, the worker reports a failure and logs that
the data was sent. The job may remain processing, or may already be completed if
the acknowledgement was lost. Check its status and the physical output before
manually retrying; an automatic reprint could create duplicate labels.

## Development

Developers can run the worker directly from a complete source checkout after
installing the root Python dependencies:

```bash
cp print_worker/config.example.yaml print_worker/config.yaml
# Add a development API key to print_worker/config.yaml.
python print_worker/worker.py \
  --config print_worker/config.yaml \
  --api-url http://127.0.0.1:5002
```

Direct Python execution is a development workflow, not a supported production
installation. Standalone systemd, hand-built container, and Kubernetes
installation paths are not maintained.
