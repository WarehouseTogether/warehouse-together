# Database migration policy

Warehouse Together maintains exactly one linear Alembic head. CI must run `alembic heads`, require one result, apply `alembic upgrade head` to clean PostgreSQL, and run `alembic check` after models and migrations agree.

Every revision name and docstring must describe the business change. Placeholder names such as `your_message_here` are prohibited for new revisions. Released revisions are immutable.

Prefer expand/migrate/contract changes:

1. Add nullable columns, new tables, or compatible indexes.
2. Deploy code able to read old and new representations.
3. Backfill in bounded, observable batches outside request transactions.
4. Enforce constraints or remove old structures in a later release after compatibility has been proven.

For large tables, estimate row count and lock behaviour, use concurrent PostgreSQL index creation where transaction rules permit, define a timeout/recovery plan, and test with production-like volume. Long backfills must be resumable and must not be embedded in a single blocking migration.

The supported upgrade enters maintenance mode before backup and runs migrations before starting the target application. Online-compatible additive migrations may eventually relax maintenance requirements, but that requires explicit review. Destructive, long-running, or representation-changing work always requires maintenance mode.

Each pull request must document forward behaviour, interrupted-run behaviour, data backfill, expected duration/locks, and backup-based recovery. `downgrade()` should be implemented when genuinely safe, but production rollback always uses the previous application version and a verified pre-upgrade backup.

