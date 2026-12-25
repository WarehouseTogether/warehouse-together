# Go-live checklist

Use this checklist before you handle real stock and orders in Warehouse Together. The project lead owns it. Give each line a name, a date and a result: done, not needed, or open. A healthy web page alone does not prove that goods can be received, picked, packed and shipped.

Not there yet? Start with [Plan your rollout](../getting-started/plan-your-rollout.md).

## What must be ready first

- The live system is [installed](../getting-started/installation.md) and separate from the test system.
- [Warehouse setup](../user-guide/warehouse-setup.md) is complete.
- The [acceptance tests](acceptance-tests.md) in your scope have been run.

## Server and access

Owner: administrator.

| Check | How to confirm it |
| --- | --- |
| The server runs a released version, and you know which one | `./warehouse-together status` shows `current_version` |
| People reach it over HTTPS | Open the address on a handset and a computer. No certificate warning appears. |
| The certificate renews itself, or someone has a reminder | Check its expiry date |
| Only the proxy is public | Ports 5002, 8081 and 5432 cannot be reached from another computer |
| Handsets connect through the proxy | Start a process on a real handset |
| Settings pass the built-in checks | Make a backup, then run `./warehouse-together doctor` |
| Demo mode is off | `WT_DEMO_MODE` is not set to `1` in `.env` |
| `.env` is private, with a secure copy elsewhere | Its file mode is `600`. A second person can find the copy. |
| The first password is no longer in `.env` | `WT_ADMIN_PASSWORD` is empty |
| The server has space to grow | Check free disk space, and who gets a warning when it is low |

`doctor` reads your settings, version, health and latest backup. It does not test DNS, certificates, the firewall or off-site copies, so check those yourself.

## Backups and recovery

Owner: administrator. The project lead agrees the limits.

- We agreed how much work we could afford to enter again, and how long we could stop shipping.
- Backups run often enough to meet the first limit.
- Each backup is copied off the server and encrypted.
- Someone is told when a backup or copy fails.
- Someone checks how long backups are kept, and how much space they use.
- We restored a backup to a separate system, and the time was within our limit.
- After that restore we compared stock, open orders and tasks with the original.
- `.env`, printer settings and any code changes are saved separately. Database backups do not include them.
- We know how to find work done after the last backup, such as moves and printed labels, and enter it again.

See [backup and rollback](backup-and-rollback.md).

## People and permissions

Owner: supervisor, with the administrator.

- Each person has their own account in the right permission group.
- At least two people can sign in as **Admin**, and daily work is not done with those accounts.
- Everyone has chosen their own password.
- Test accounts and unused API keys are turned off.
- Each role can do its own work, and is refused something it should not do.
- We agreed who may adjust stock, accept shortages, release holds and dispatch.
- Password reset works by email, or people know who to ask.

## Warehouse data

Owner: stock controller.

- Items, barcodes and pack sizes are loaded. A sample has been scanned.
- Every location has a label that scans, in the right zone.
- Location types have been tested for receiving, picking, replenishment and shipping.
- The locations named in the [handset and packing settings](../user-guide/warehouse-setup.md#names-the-supplied-settings-expect) exist.
- Reason codes and the suspense location are ready.
- Trolleys, totes and containers have labels that scan.
- Test records are not in the live system.
- The opening stock file has been checked and loaded once in practice.

## Background jobs

Owner: administrator.

- The jobs you need are running in **Admin → Scheduler**, with your settings.
- Jobs you do not need are paused.
- **Admin → Operations** shows recent runs without errors.
- A test wave was allocated and clustered without help.

## Devices and printing

Owner: supervisor.

- Every handset, scanner and charger works, and there is a spare.
- Wi-Fi works in every working area.
- A receiving label, a location label and a carton label were printed, scanned and stayed on.
- The packing bench prints what you need.
- We know what to do when a printer stops or runs out of labels.
- Spare labels, ribbons and batteries are in stock.

## Other systems

Owner: integration owner.

- Live addresses and keys are in use, and nothing still points at a test system.
- API keys have only the access they need, and an expiry date in someone's diary.
- A real order went from the other system to dispatch and back, with the same quantities.
- A repeated message, a missed reply and an invalid item were tested.
- Someone checks for failed messages every day.
- We can enter urgent orders by hand or import if the connection stops.

## Watch the first weeks

Owner: supervisor, with the administrator.

The software shows problems on its pages. It does not call or message anyone. Name a person to look, or connect your own monitoring to the `/health` address of the web server.

| Look at | For | How often at first |
| --- | --- | --- |
| **Admin → Operations → Overview** | Late orders, tasks and inspections, allocation errors, and stuck or failed print jobs | Several times a shift |
| **Admin → Operations → Integrity** | Stock records that do not agree. The check changes nothing. | Every day |
| **Admin → Operations → Integrations** | API requests that failed | Every day |
| **Pick → Orders → Problem Orders** | Orders short of stock | Several times a shift |
| **Stock → Counts → Count Variances** and **Suspense Workbench** | Differences to investigate | Every day |

**Admin** pages need the Admin group. See [monitoring](../user-guide/admin/monitoring.md) and [shift review](../user-guide/daily-checks.md).

Agree who answers when something stops, in and out of working hours, and how staff reach them.

## Decide

Hold a short meeting with everyone who signs below.

1. Read out every line that is still open.
2. For each one, decide: fix it first, accept it with a workaround and an owner, or postpone.
3. Do not go live with an unexplained stock difference, no tested restore, or a failed test for work you must do on the first day.
4. Agree the date, the people on site and the point at which you would go back.

| Area | Name | Decision | Date |
| --- | --- | --- | --- |
| Receiving | | | |
| Stock | | | |
| Picking, packing and shipping | | | |
| System and backups | | | |
| Other systems | | | |
| Project lead | | | |

## On the day

1. Stop new work in the old system. Finish, cancel or list anything half done.
2. Stop integrations at the agreed time, and note the last message sent.
3. Count, or confirm the closing stock.
4. Make a backup of the new system, and copy it off the server.
5. [Load the opening stock](../user-guide/warehouse-setup.md#prepare-and-load-opening-stock) once. Compare totals by owner, and check a sample of locations on the floor.
6. Enter or import open purchase orders and customer orders. Leave out quantities already received or shipped.
7. Get approval for the opening stock. Make another backup.
8. Turn on integrations. Check the first message in each direction.
9. Start with one receipt and one order. Follow them to the end before you add more.
10. At the end of the day, compare received, shipped and remaining stock.

As an example of the final check for one item: 160 opening, plus 40 received, minus 25 shipped, minus 1 recorded as damaged, leaves 174.

## When to stop

Agree this before the day, while nobody is under pressure. Stop and get help if:

- stock changes and nobody can explain why
- goods could be sent to the wrong customer
- the same receipt, pick or shipment is recorded twice
- the system is not available for longer than you agreed

First stop new work. Then write down where goods are, which orders are half done and what has left the building. If you go back to the old system, include everything received and shipped since the change. Restoring a backup removes all work entered after it was made, so never use it to correct a single mistake.

## After the first week

- Count a sample of locations and compare.
- Check that every dispatched order was confirmed in the other system.
- Review shortages, adjustments and suspense with their owners.
- Check that backups ran every day and were copied.
- Close or reassign every item accepted at the decision meeting.
- Repeat the restore test at the interval you agreed.
