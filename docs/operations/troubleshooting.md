# Logs and troubleshooting

Use `docker compose ps` for health and `docker compose logs --since 15m web scheduler handset` for recent service logs. `./warehouse-together status` reports the last successfully installed release as `current_version`/`last_successful_version`, while `last_attempted_version`, `last_operation`, and `last_status` describe the most recent lifecycle attempt. It also reports schema, backup, and maintenance state.

- Database timeout: verify `DATABASE_*`, DNS/network access, PostgreSQL authentication, and schema-creation permission.
- Unknown non-empty database: confirm `.env` points at the intended database. Use `--allow-existing` only for a reviewed Warehouse Together database that predates lifecycle metadata.
- Catalog conflict: preserve the user-customised definition, review the reported source/live hashes, and merge intentionally. Never use force during automated upgrade.
- Upgrade failure: do not delete the maintenance marker or start the target application. Follow the rollback procedure.
- Health failure: inspect the failing container and its dependency. Web health includes database readiness; Scheduler and Handset have independent endpoints.
- Printing: verify the worker API URL/key, printer network reachability, and worker logs. Printing is optional and does not block core service health.

PostgreSQL maintenance—vacuuming, statistics, capacity, replication, and retention—remains an operator responsibility. Monitor database and backup volume free space before every release.
