# Architecture overview

This guide explains what runs where, for the people who install, secure and connect Warehouse Together. Operators do not need it.

One web application holds the business rules. Smaller services beside it handle live handset sessions, background jobs and printing. They all run in Docker on one server, and share one PostgreSQL database.

## Core components

| Component | What it does | Code |
| --- | --- | --- |
| **Web Server** (Flask) | Serves the platform pages, checks permissions, applies the stock rules and provides the REST API | `Web/` |
| **GUI** (React) | The browser application, built with Vite and served by the Web Server | `gui/` |
| **Handset Server** | Keeps each handset session open and runs the process scripts that ask for scans | `Handset_Server/` |
| **Scheduler** | Runs background jobs at set intervals | `Scheduler/` |
| **Print Worker** | Optional. Collects waiting print jobs and sends them to printers. | `print_worker/` |
| **Database** | PostgreSQL 16: all warehouse data, page designs and settings | Defined in `Web/models.py` |

## How the parts talk to each other

```text
Browsers and handsets
        |  HTTPS
  Reverse proxy (yours)
        |-- /socket.io/ --> handset :8081
        |-- the rest -----> web :5002 --> PostgreSQL
                              ^   ^
                 handset -----+   +----- scheduler, print worker
```

- The proxy sends `/socket.io/` to the Handset Server, and all other requests to the Web Server.
- The Handset Server has no database access. It asks the Web Server to do the work, as the signed-in operator.
- The scheduler reads the database, and calls the API with its own key, `SCHEDULER_API_KEY`.
- The Print Worker calls the API with a key you create for it, and connects to the printers.

Only `web` and `handset` have ports on the server, and these accept local connections only. The database and scheduler can be reached only from inside Docker.

## What happens when stock moves

This example follows one handset move:

1. The operator scans a container. The Handset Server receives the scan and asks the Web Server about it.
2. The operator scans the destination. The Web Server checks permission, locks, conditions and reservations.
3. The Web Server saves the move and its history together. If a check fails, neither is saved.
4. The handset shows the result.

The platform, handset and API share the same stock rules. Losing a connection does not undo saved work. Check the record before you repeat an action whose result you did not see.

## Background work

Some work happens a little after you ask for it. **Queue Allocation** on a wave, for example, adds lines to a queue. The web server normally reserves the stock straight after, and the scheduler picks up anything left. If the scheduler stops, people can still sign in and scan, but clustering and replenishment stop, and missed allocation is not picked up. Administrators can see jobs in **Admin → Scheduler** and recent runs in **Admin → Operations**. See [scheduled jobs](../user-guide/admin/scheduled-jobs.md).

Run one scheduler only. The software does not support several copies.

## Data and customisation

| You can change | How | Guide |
| --- | --- | --- |
| Pages, tables, forms and dashboards | Page Manager, using JSON and SQL | [Pages](../user-guide/admin/pages.md) |
| Handset menus and process settings | Handset Apps | [Handset processes](../user-guide/admin/handset-processes.md) |
| The handset processes themselves | Python scripts | [Write a process](../components/handset/writing-a-process.md) |
| Background jobs | Scheduler settings, or Python tasks | [Scheduler](../components/scheduler/overview.md) |
| Links to other systems | REST API and event feed | [API quick start](../components/api-quick-start.md) |

Page designs and settings are in the database, so a database backup includes them. Changes to Python files are in your copy of the code, so keep those in version control.

## Where data is kept

| Data | Place | In the database backup? |
| --- | --- | --- |
| Stock, orders, users, pages and settings | Database volume `postgres_data` | Yes |
| Passwords and keys | `.env` in the project folder | No. Keep a separate secure copy. |
| Scheduler run history and handset traces | Volume `runtime_state` | No |
| Log files | Volume `service_logs` | No |
| Print Worker settings | The file named by `PRINT_WORKER_CONFIG` | No |
| Backups | `backups/` in the project folder | Copy these to another place. |

`docker compose down` keeps the volumes. `docker compose down -v` deletes them, including the database. Never use `-v` on a working system.

## Limits

- One server is the supported set-up. There is no built-in failover to a second server.
- Handsets need a network connection. They do not work offline.
- The application is not available while it is being upgraded or restored.

See [deployment and configuration](../operations/deployment.md) for settings, and [troubleshooting](../operations/troubleshooting.md) for faults.
