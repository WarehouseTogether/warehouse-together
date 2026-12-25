# Warehouse Together

Warehouse Together is an open-source warehouse management system for growing operations. It runs in a browser for the office and on any phone or scanner for the warehouse floor.

[Try the demo](https://demo.warehousetogether.com) · [Website](https://warehousetogether.com) · [Guides](docs/README.md) · [What changed](CHANGELOG.md)

## What it does

- **Inbound:** purchase orders, shipment notices and blind receipts, a goods-in diary, and directed putaway.
- **Stock:** containers, lots, serial numbers, stock conditions, counts, adjustments and a full movement history.
- **Outbound:** orders, waves that can allocate, cluster and release themselves, container, bulk, trolley and full pallet picking, packing, loading and dispatch.
- **Replenishment, kitting, returns and inspections**, with rules you set up yourself.
- **Planning:** shifts, forecasts, rotas, time recording and productivity.
- **Fits your site:** change pages, handset steps, labels and scheduled jobs without changing the code. Import and export Excel or CSV, or connect through the [HTTP API](docs/components/api-quick-start.md).

[Roadmap and process coverage](docs/getting-started/roadmap.md) lists what it does not do yet. Before going live, follow the [rollout plan](docs/getting-started/plan-your-rollout.md) and [go-live checklist](docs/operations/go-live-checklist.md).

The supported production deployment is Docker Compose on a single Linux server, with either the bundled PostgreSQL service or an external PostgreSQL 16 server. Other ways of running it are for development only, and the release, upgrade, backup and rollback guarantees do not cover them.

## Supported versions

- Linux with Docker Engine 27+ and Docker Compose v2.30+
- Python 3.11.13 for source development
- Node.js 20.19.x and npm 10.x for frontend development
- PostgreSQL 16 for production

The container image fixes the Python and Node versions, installs the pinned Python requirements, runs `npm ci`, and builds the frontend during image creation.

## Install

```bash
git clone --branch v1.0.0 https://github.com/WarehouseTogether/warehouse-together.git
cd warehouse-together
./warehouse-together install --generate-secrets
```

Before exposing the service, edit `.env` and set `WEB_BASE_URL`, `HANDSET_ALLOWED_ORIGINS`, and `WT_ADMIN_EMAIL`. Backend ports bind to loopback. Configure the [HTTPS reverse proxy](docs/operations/deployment.md) before signing in remotely. The generated initial password is in `.env`; log in over HTTPS, change the password, then remove `WT_ADMIN_PASSWORD` from `.env`.

The installer refuses an unrecognised non-empty database. It is idempotent for a recognisable Warehouse Together database.

## Operate

```bash
./warehouse-together status
./warehouse-together backup
./warehouse-together upgrade --dry-run
./warehouse-together upgrade
./warehouse-together restore /backups/warehouse-together-1.0.0-TIMESTAMP.dump --confirm
```

See [deployment and configuration](docs/operations/deployment.md), [backup and rollback](docs/operations/backup-and-rollback.md), [versions and compatibility](docs/operations/versioning.md), and [troubleshooting](docs/operations/troubleshooting.md).

## Development checks

```bash
python3.11 -m pip install --require-hashes -r requirements.lock
python3.11 -m pip install -r requirements-dev.txt
npm --prefix gui ci
npm --prefix gui run check
npm --prefix gui run build
ruff check .
ruff check warehouse_together deployment/engine_setup Handset_Server/process_catalog Web/page_system/catalog Web/provision_admin.py tests/project/lifecycle --select E4,E7,E9,F
ruff format --check warehouse_together deployment/engine_setup Handset_Server/process_catalog Web/page_system/catalog Web/provision_admin.py tests/project/lifecycle
pytest
cd Web && alembic heads
```

Python linting, formatting, and test discovery are configured in `pyproject.toml`. Frontend ESLint, Prettier, and Vitest configuration lives under `gui/`; run `npm --prefix gui run format` to apply the shared frontend style.

Generated frontend assets under `Web/static/neo` are deliberately excluded from new commits; production assets are built into the container image.

Direct Python service execution is supported for development from a complete
checkout using the root dependency files. It is not a production installation
method.

For local service testing, the terminal service manager starts the Web,
Scheduler, and Handset processes together:

```bash
python3.11 run.py
```

The service manager automatically uses the project's `.venv` when it exists,
even when launched with system Python or from another directory. All three
services use that same interpreter. Without `.venv`, it uses the launching
Python environment, which must have the project requirements installed.

When developing the React interface, also run `npm --prefix gui run dev` and set
`NEO_DEV=1` in the service-manager environment.

## Community

Questions, bugs and ideas are welcome in [issues](https://github.com/WarehouseTogether/warehouse-together/issues). See [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Report security problems privately, as [SECURITY.md](SECURITY.md) explains. Warehouse Together is licensed under the Apache License 2.0.
