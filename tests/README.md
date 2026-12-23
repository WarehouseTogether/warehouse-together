# Test structure

All automated tests live under this directory, grouped by the production area
they exercise:

- `web/` — web application, APIs, page system, and warehouse engine
- `scheduler/` — scheduler and scheduled-task behaviour
- `handset/` — handset server flows and process catalogue
- `frontend/` — Vitest tests for the React frontend
- `project/` — repository, documentation, and release lifecycle checks

The Python tree mirrors the relevant production packages. Run all Python tests
from the repository root with `pytest`. Run frontend tests with
`npm --prefix gui test`.
