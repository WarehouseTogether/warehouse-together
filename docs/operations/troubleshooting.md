# Logs and troubleshooting

This guide is for the administrator who looks after the server. For problems with stock, orders or scans, use [exception handling](../warehouse-processes/exceptions.md).

Run the commands from the project folder.

## Start here

1. Ask what the person was doing, when, and what the screen said.
2. Check that the services are running:

   ```bash
   docker compose ps
   ```

3. Read the recent messages:

   ```bash
   docker compose logs --since 15m web scheduler handset
   ```

4. Check the installed version, the last operation and maintenance mode:

   ```bash
   ./warehouse-together status
   ```

5. Find the symptom in the tables below.

Before you restart anything, note which stock work was in progress. Afterwards, check the records before anyone repeats an action.

## What the commands tell you

| Command | Use it to |
| --- | --- |
| `docker compose ps` | See which services are running and healthy |
| `docker compose logs --tail 100 web` | Read the last 100 messages from one service |
| `./warehouse-together status` | See the version, the last operation and maintenance mode |
| `./warehouse-together health` | Wait for the three main services to be healthy, and name any that are not |
| `./warehouse-together doctor` | Check live settings, version, health and a recent backup |

The result of `status` includes:

| Field | Meaning |
| --- | --- |
| `current_version`, `last_successful_version` | The last version that installed or upgraded successfully |
| `release_available` | The version in this project folder |
| `last_attempted_version`, `last_operation`, `last_status` | The most recent operation, even if it failed |
| `schema_version` | The database structure in use |
| `last_backup` | The backup recorded with the last operation, if any |
| `maintenance_mode` | `true` when the application is closed to users |

Administrators can also use **Admin → Logs**, and **Admin → Operations** for late work, failed jobs and waiting print jobs. See [monitoring](../user-guide/admin/monitoring.md).

## Installation problems

| Message or symptom | What to do |
| --- | --- |
| `Required command not found` or `Docker Compose v2 is required` | Install the missing tool. See [what you need](../getting-started/installation.md#what-you-need). |
| `permission denied` from Docker | Let the deployment account use Docker, then sign out and in again. |
| `... is not configured in .env` | Run the installer with `--generate-secrets`, or enter the missing value. |
| `Check for another deployment operation or a stale lock` | Another install, upgrade, backup or restore may be running. If you are sure none is, delete the empty folder `.warehouse-together.lock`. |
| `PostgreSQL was not ready` | Read `docker compose logs db`. For your own database server, check the `DATABASE_` settings, the network and the password. |
| Password failure for the database | The bundled database keeps the password from its first start. Put the original `DATABASE_PASSWORD` back in `.env`. |
| `Database is non-empty and is not recognisable` | `.env` points at a database holding something else. Correct it. Use `--allow-existing` only for a Warehouse Together database you have checked. |
| `administrator password must contain at least 12 characters` | Set a longer `WT_ADMIN_PASSWORD`, then run the installer again. |
| A service cannot use its port | Another program is using it. Change `WEB_APP_PORT` or `HANDSET_SERVER_PORT`, and update your proxy to match. |

## Sign-in and connection problems

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| The address does not open | DNS, firewall, certificate or proxy | On the server, run `curl http://127.0.0.1:5002/health`. If that works, look at the proxy and network. |
| The proxy shows a 502 error | The `web` service is stopped or starting | Check `docker compose ps`, then the `web` logs. |
| A bad request error at a new address | The host name is not trusted | Set `WEB_BASE_URL` to the address people open. Add other names to `WEB_TRUSTED_HOSTS`. |
| Sign-in works, but the person is signed out at once | The site is opened over HTTP while `WEB_BASE_URL` uses HTTPS | Open the HTTPS address. |
| Sign-in is refused after several attempts | Attempts are limited: 5 a minute and 20 an hour for each account by default | Wait, then try again with care. |
| Everyone reaches the limit together | The proxy's address is counted instead of each person's | Check `PROXY_HOPS` and the forwarded headers. |
| Someone has forgotten their password | | Select them in **Configuration → Users → Users** and use **Reset Password**. |
| Reset emails do not arrive | Email is off, or the mail server refused it | Check the status in **Admin → Global Settings → Email**. |
| A page is missing for one person | Their permission groups | Check their groups. See [users and roles](../user-guide/admin/users-and-roles.md). |

After changing `.env`, apply it:

```bash
docker compose up -d --no-build --force-recreate web scheduler handset
```

## Handset problems

| Symptom | What to do |
| --- | --- |
| The platform works but the handset does not connect | Check that the proxy sends `/socket.io/` to port 8081 and allows WebSocket connections. |
| It connects at one address but not another | Add the address to `HANDSET_ALLOWED_ORIGINS`, separated by commas. Include `https://`. |
| It disconnects in one part of the warehouse | Check the Wi-Fi there. By default a lost session is kept for 30 minutes, so the operator can reconnect and carry on. |
| A process is missing from the menu | Check that it is installed and which groups may use it, in **Admin → Handset Apps**. |
| Someone is stuck in a session | Look in **Admin → Handheld Sessions**. Check what was saved before you end it. |

## Work that does not move forward

Allocation, clustering and replenishment run in the background.

1. Check that `scheduler` is healthy in `docker compose ps`.
2. Open **Admin → Scheduler**. Check that the job is not **Paused**.
3. Open **Admin → Operations**, then **Scheduler**, and read the job's recent runs.
4. Read `docker compose logs --since 30m scheduler`.
5. If the job runs without errors, the cause is probably stock or set-up. Look at **Problem Orders** or **Allocation Queue**.

If the log shows that the API key was refused, `web` and `scheduler` have different values of `SCHEDULER_API_KEY`, or the key was turned off. Do not delete the key named **Warehouse Together Scheduler** in **Admin → Integration → API Keys**.

## Printing problems

Printing is optional. A stopped Print Worker does not stop other work.

| Symptom | What to do |
| --- | --- |
| Jobs stay queued | Check that `printing` is in `COMPOSE_PROFILES`, that `print-worker` is running, and that its API key works. |
| Jobs fail | Read `docker compose logs --tail 100 print-worker`. Check the printer's address and port. The usual label printer port is 9100. |
| The printer is entered as USB or CUPS | The Print Worker cannot use these. Use a network connection. |
| It is unclear whether a label printed | Look at the printer before you print again. A lost reply can follow a good print. |

See [Print Worker](../components/print-worker/overview.md).

## Backup and disk problems

| Message | What to do |
| --- | --- |
| `Insufficient free space` | Free some space. Backups and upgrades need at least 2 GB. |
| `pg_dump ... cannot back up PostgreSQL ...` | Your own database server is newer than the backup tool. Use PostgreSQL 16. |
| `Backup destination already exists` | Choose another file name. Existing backups are never replaced. |
| `Backup checksum does not match its metadata` | The file is damaged or changed. Do not use it. Take another copy from off-site storage. |
| `Latest backup timestamp is outside the past 24 hours` | Run a new backup, then find out why the scheduled one stopped. |

## Upgrade and maintenance problems

| Symptom | What to do |
| --- | --- |
| `Target ... does not match this checkout/image` | Check out the version you asked for, then run the upgrade again. |
| The upgrade reports a catalog conflict | A page or handset process was changed at your site and in the new version. Compare the two, then keep yours with `--keep-local-changes` or take the new one. Do not force it. See [conflicts](migration-policy.md#when-your-changes-and-ours-conflict). |
| `Other transactions are open` | Close other programs connected to the database, then try again. |
| The upgrade failed | Leave maintenance mode on and keep the messages. Follow [rollback](backup-and-rollback.md#failed-upgrade-rollback). |
| Pages answer `maintenance_mode` | An upgrade or restore is running, or did not finish. Read `status` and the last messages before doing anything else. |
| A setting changed back after an upgrade | See [settings to check after an upgrade](migration-policy.md#settings-to-check-after-an-upgrade). |

Do not delete the maintenance file to reopen a system after a failed upgrade. The database may not match the application.

## Restart a service

```bash
docker compose restart scheduler
```

Restarting `web` or `handset` interrupts people who are working. Tell them first. Do not use `docker compose down -v`: it deletes the database.

## Regular care

The administrator is responsible for the server and the database, including space, PostgreSQL maintenance and how long backups are kept.

| How often | Check |
| --- | --- |
| Every day | A new backup exists and was copied off the server. No failed jobs in **Admin → Operations**. |
| Every week | Free disk space, and the size of `backups/`. Old backups are not deleted for you. |
| Before every upgrade | Free space, a recent backup and the changelog |
| Regularly | A [test restore](backup-and-rollback.md#restore) on a separate system, and operating system and Docker updates |

## Ask for help

Collect this before you report a problem:

- The version, from `./warehouse-together status`.
- The time, the user's role, the page or handset process, and the exact message.
- The logs around that time.
- What you have already tried.

Remove passwords, API keys, customer names and addresses first. Never send `.env`. Report security problems privately, as described in [SECURITY.md](https://github.com/WarehouseTogether/warehouse-together/blob/main/SECURITY.md).
