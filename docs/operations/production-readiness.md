# Production readiness

This guide is for the people who decide whether Warehouse Together is ready for a real warehouse. It says what the project checks, what it does not, and what each site must prove for itself. Use it with the [go-live checklist](go-live-checklist.md).

The supported target is one warehouse on one server, with one scheduler. Keep your existing system running separately while you rehearse. A healthy web page does not show that stock can be received, allocated, picked, printed and dispatched.

## What the project checks

Automated checks must pass before the release workflow publishes a version. They run on a temporary Linux server with Docker Compose, PostgreSQL 16 and sample data. They:

- run the automated tests, including stock, allocation and receiving tests against PostgreSQL
- install the release package from nothing, and compare the database with the application's models
- make a backup, upgrade to the same version twice, and check the services
- restore the backup, and check that a changed stock quantity goes back to its original value.

The checks can also upgrade from an earlier release, but only when the project has chosen one to test. A same-version upgrade does not prove that an older system will upgrade.

## What the project has not proved

- No customer workload has been certified, and there is no independent certification.
- The checks do not cover your reverse proxy, certificates, firewall or off-site recovery.
- They do not use real handsets, scanners, printers or packing benches.
- They do not show how the system performs with your order volume.

Treat each of these as open until you have tested it at your site.

## Prepare a release for your site

1. Use a published release. Compare its SHA-256 checksum with the one published beside it. A checksum alone cannot prove who made the file.
2. If you build your own package with `python3.11 deployment/package_release.py`, it includes changes that are not committed. Review the file list, and give your build its own version and image tag.
3. Extract it into a new folder and follow [deployment](deployment.md).
4. Run `./warehouse-together backup` and `./warehouse-together doctor` after installation and after each upgrade. `doctor` checks proxy settings, secrets, worker configuration, the installed version, the latest local backup and service health. It does not check DNS, certificate trust, customer access or remote recovery.
5. Rehearse [backup and rollback](backup-and-rollback.md) with the same software version, amount of data and equipment as the site. Record how long recovery took, any stock differences and who approved the result.

## Before a pilot

Give each line an owner, and keep the evidence.

| Priority | Owner | Work and evidence required |
| --- | --- | --- |
| 1 | Release engineer | If you build your own image, build it from a clean checkout. Check that ignored local files, generated assets and credentials never enter the image. Pin and retain the tested image digest. |
| 2 | Release engineer | Rehearse the actual Compose deployment with PostgreSQL 16, including a fresh install, an upgrade from the version you run now, a second upgrade, a failed upgrade and a restore into a separate target. Compare Alembic heads, model differences, constraints, triggers, grants, scheduler authentication and customer overrides. A same-version upgrade does not show that an older release will upgrade. |
| 3 | Site lead | Agree how much data the site can afford to lose and how long it can stop shipping. Time a restore against those limits. Verify stock by owner, lot and serial, open allocations, picked cartons, orders, custom pages and integrations. Account for physical moves and printed labels since the backup before reopening. |
| 4 | Platform engineer | Automate encrypted off-host backups, retention, checksum verification and restore drills. Protect secrets, signing keys, printer configuration, scheduler history and runtime configuration separately from PostgreSQL. Test key recovery and rotation. |
| 5 | Security lead | Separate database migration privileges from application privileges. Require TLS, restrict internal service ports, verify proxy headers and secure cookies, and use a shared rate-limit store across web workers. Test API-key expiry, least privilege, forced password changes and cross-owner access. Agree which supervisors may view cross-owner data and approve physical reprints. |
| 6 | Warehouse supervisor | Test a real handset, scanner, label printer and packing bench. Interrupt Wi-Fi, stop a worker after transmission, run out of labels and restart the scheduler mid-job. Verify quantities, reservations and printed copies after each incident. Train operators on uncertain delivery and partial print runs. |
| 7 | Integration owner | Record the last acknowledged cursor per consumer, expected sync frequency and safe replay window. Test duplicate commands, missed events, timeouts and out-of-order delivery against the actual ERP. Agree who owns failed requests. |
| 8 | Operations lead | Route service outages, failed backups, repeated job failures, stalled queues and overdue dispatches to a named on-call contact. Test alert receipt and escalation while nobody has the dashboard open. |
| 9 | Engineering | Run a representative shift with production-like order volume and competing handsets. Record p95 response times, database lock waits, queue age, dashboard query plans and integrity scan cost. Check serial and lot searches against a large transaction log before proposing indexes. Require zero unexplained stock differences. |

## Use the built-in controls

See [monitoring](../user-guide/admin/monitoring.md) for the steps.

- **Admin → Operations** shows the state of the system. The overview refreshes once a minute while visible. Each alert lists up to ten example IDs. The full integrity scan and integration summary run on demand.
- **Inventory integrity** reports discrepancies without adjusting stock. Each rule shows its total and up to 25 examples. Confirm a finding against current work before acting. Concurrent changes can affect successive queries.
- **Allocation Queue Processor** uses the existing retry sweep. It can reopen up to 100 abandoned order-line requests older than 30 minutes. It skips locked rows and leaves explicit holds alone. It also takes any automatic wave step that was missed. Check that the job is active.
- **Reconcile warehouse lifecycle** is optional. It processes active orders and waves in batches of 100 using the site's lifecycle rules. Wave calculation may settle assignments and close finished waves. Review custom rules and run in staging first. Completed batches survive a later failure. Inspect the job log, correct the cause and rerun.
- **Scheduler** shows the latest 20 executions per job. History is local to the daemon's runtime directory and independent of the business database. Run one scheduler only. A job in flight at restart is marked interrupted with an unknown outcome. Review the logs before manually repeating a job whose HTTP request timed out.
- **Print delivery** flags failed jobs and jobs waiting or processing for over ten minutes. A worker poll shows queue contact only. Check the worker, spooler and physical output. Confirm printed only when all copies exist. Stop the old worker and clear pending spooler work before replacing an unprinted job. Replacement queues all copies under a new ID. Escalate partial or uncertain output. Never infer delivery from a timeout.
- **Stock trace** searches the inventory transaction log and shipment snapshots across owners. A transaction ID links movements that occurred together. A source inventory row can have served more than one order. Searches show up to 100 movements and 100 shipment lines. Validate ownership and use the full log for larger investigations.
- **Integrations** summarises recorded commands and warehouse events over 24 hours. Rolled-back requests are absent from committed totals. The latest 25 HTTP failures with an API key come from the current web log, including rejected keys. Log rotation limits that view. Event creation does not prove downstream receipt.

## Decisions before scaling beyond a pilot

1. Decide whether to isolate sites by database or support shared-site tenancy. Specify owner and site boundaries for every dashboard and recovery action.
2. Agree incident ownership, acknowledgement, resolution notes, retention and audit export. The current live view follows underlying records. Durable incident records and delivery tracking need a storage design and approval before a migration.
3. Define per-site thresholds for shift calendars, printer polling, long-running jobs, allocation delays and inspection age. Add per-worker identity and heartbeats if several print workers serve different printers.
4. For multiple scheduler replicas, introduce coordinated job claims and durable execution state. Test process death between a business commit and acknowledgement. Retain safe retry identities for the agreed retry window.
5. Establish release ownership, supported hardware, upgrade windows, support access, rollback decisions and a repeatable installation package. Record acceptance results for each site and release.
