# Contributing

Thank you for helping make reliable warehouse software available to underserved teams.

Use Python 3.11.13 and Node 20.19.x. Create a focused branch, add tests for behaviour changes, and run the checks in the root README before opening a pull request. Keep application APIs generic and do not add or change APIs without an explicit design decision.

Formatting and lint rules are shared through `.editorconfig`, `pyproject.toml`, and the frontend configuration under `gui/`. Use `ruff format` for Python and `npm --prefix gui run format` for frontend files; do not mix unrelated formatting with behavioural changes.

Runtime inputs must be exactly pinned in `requirements.txt`; install the fully hashed Python 3.11 `requirements.lock` before the separate `requirements-dev.txt`, and regenerate the lock with the command recorded at its top. Frontend dependencies must be committed through `gui/package-lock.json` and installed with `npm ci`.

The root Python dependency files are canonical for every service. Do not add
per-service requirements files or standalone production installers; production
releases use the root Dockerfile and `compose.yaml`.

Database changes require one descriptive Alembic revision based on the current single head. Follow `docs/operations/migration-policy.md`. Never edit a migration that has appeared in a release.

Do not commit `.env`, passwords, tokens, database dumps, logs, generated frontend bundles, editor files, `__pycache__`, or print-worker configuration containing credentials.
