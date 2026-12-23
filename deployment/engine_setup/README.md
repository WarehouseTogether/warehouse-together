# Engine Setup Catalog

This directory contains repeatable, non-transactional setup data needed by a
fresh Warehouse Together deployment after the database schema exists.

Run from the repository root:

```bash
python -m deployment.engine_setup diff
python -m deployment.engine_setup sync --apply
```

The sync is idempotent. It manages source-controlled defaults such as lookup
sources, sequence registry rows, allocation and directed-move rules, inventory
audit automation, and the curated handset menu. It intentionally does not copy
environment-specific secrets, API keys, printer hardware, print jobs, page view
history, or old page versions.
