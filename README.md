# Warehouse Together

Warehouse Together is an open-source warehouse management system for growing operations. The supported production deployment is Docker Compose on a single Linux server, with either the bundled PostgreSQL service or an external PostgreSQL 16 server.

Docker Compose is the only supported production topology. Per-service Python,
systemd, and hand-built container installations are development experiments and
are not covered by the release, upgrade, backup, or rollback guarantees.

## Supported versions

- Linux with Docker Engine 27+ and Docker Compose v2.30+
- Python 3.11.13 for source development
- Node.js 20.19.x and npm 10.x for frontend development
- PostgreSQL 16 for production

The container image fixes the Python and Node versions, installs the pinned Python requirements, runs `npm ci`, and builds the frontend during image creation.

## Install

```bash
git clone https://github.com/WarehouseTogether/warehouse-together.git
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
./warehouse-together restore /backups/warehouse-together-0.2.0-TIMESTAMP.dump --confirm
```

See [deployment and configuration](docs/operations/deployment.md), [backup and rollback](docs/operations/backup-and-rollback.md), [migration policy](docs/operations/migration-policy.md), and [troubleshooting](docs/operations/troubleshooting.md).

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

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [CHANGELOG.md](CHANGELOG.md). Warehouse Together is licensed under the Apache License 2.0.
