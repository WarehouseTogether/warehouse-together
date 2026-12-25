# Backup, restore, and rollback

## Backup

Run `./warehouse-together backup`. The `backups/` directory receives a PostgreSQL custom-format dump and a `.json` sidecar containing its SHA-256 checksum, size, release/schema/catalog versions, and non-secret deployment context. The command verifies the archive by streaming its contents through `pg_restore` without executing SQL. It checks size and checksum and refuses to overwrite existing files. Use a local filesystem with hard-link support.

Copy both files off the application host. Test restores regularly. Back up `.env` separately in an encrypted secrets manager; it is deliberately excluded from database backup metadata.

## Scheduled off-host copy

On the Docker host, configure an existing encrypted restic repository on separate infrastructure. Keep `RESTIC_REPOSITORY` and `RESTIC_PASSWORD_FILE` in the host scheduler's protected environment. Run `deployment/backup-offsite` from the deployment account at the agreed recovery interval. A first rehearsal can run every six hours, for example `17 */6 * * * /srv/wms/deployment/backup-offsite`. Alert on a nonzero exit or missing scheduled snapshot. The script copies only a verified dump and its metadata. Test recovery using a separately retained copy of the repository password.

Assign a retention owner and monitor storage. The script never deletes local or remote copies. Arrange separate protection for printer settings, runtime volumes and secrets. The local doctor check flags a backup older than 24 hours even if the site requires more frequent backups.

## Restore

Restore is destructive and requires an explicit confirmation flag:

```bash
./warehouse-together restore /backups/warehouse-together-1.0.0-TIMESTAMP.dump --confirm
```

Use trusted archives only. Verify the host and database in `.env`, then run the command with `--verify-only` in place of `--confirm`. Use the matching application release and migration revision. The wrapper verifies the archive before stopping services. It refuses a different database name on a populated target. It creates a safety backup for an existing installation, enables maintenance, and runs `pg_restore --clean --if-exists --single-transaction`. Keep external database clients disconnected until health checks and reconciliation pass.

For an independent rehearsal, use an isolated Compose project and new PostgreSQL database with separate volumes, ports and credentials. Build the matching image with `docker compose build web`, copy the trusted pair into `backups/`, and restore into the empty database. Keep outbound integrations disabled. Verify inventory, outstanding tasks, scheduler credentials and printer state before permitting traffic.

## Failed-upgrade rollback

1. Keep the failed installation in maintenance mode; do not continue serving traffic.
2. Preserve the failure output and the pre-upgrade dump/metadata.
3. Check out the exact previous release or set `WAREHOUSE_TOGETHER_IMAGE`/`WT_IMAGE_TAG` to its immutable image.
4. Build that release with `docker compose build`.
5. Run the restore command against the pre-upgrade backup.
6. Verify Web, Scheduler, and Handset health and smoke-test login, inventory, receiving, allocation, tasks, custom pages/processes, and printing.
7. Investigate the failed migration or catalog conflict before retrying.

Rollback uses the previous application plus the pre-upgrade database. Alembic downgrade is not the rollback mechanism.

