# Test structure

All automated tests live under this directory, grouped by the production area
they exercise:

- `web/` — web application, APIs, page system, and warehouse engine
- `scheduler/` — scheduler and scheduled-task behaviour
- `handset/` — handset server flows and process catalogue
- `frontend/` — Vitest tests for the React frontend
- `project/` — repository, documentation, and release lifecycle checks

`agent_sim/` is not an automated test. It tries the AI agents against a real
model, which spends provider tokens, so run it yourself. See
[AI agents](../docs/components/ai-agent/agents.md#try-agents-with-a-real-model).

The Python tree mirrors the relevant production packages. Run all Python tests
from the repository root with `pytest`. Run frontend tests with
`npm --prefix gui test`.
