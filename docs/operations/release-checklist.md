# Release checklist

- Update `VERSION` and `CHANGELOG.md`; document breaking changes.
- Confirm Python, Node, PostgreSQL, Docker, and Compose support declarations.
- Ensure the working tree contains no secrets, dumps, logs, bytecode, or generated frontend assets.
- Install Python dependencies from scratch and run all Python tests.
- Run `npm ci`, TypeScript checking, and the production frontend build.
- Confirm exactly one Alembic head, upgrade a clean database, and run `alembic check`.
- Run the fresh-install, representative-data, upgrade-from-previous-release, repeated-upgrade, backup, clean-restore, and service-health CI tests.
- Review dependency/secret scan results.
- Build and publish an immutable image and source tag.
- Restore the release candidate backup in an isolated environment and complete warehouse smoke tests.
- Publish release notes and retain the previous image and migration-test fixture for rollback.

