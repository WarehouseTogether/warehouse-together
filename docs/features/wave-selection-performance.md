# Wave selection performance

**Manage Wave** is now an ordinary [record page](../components/gui/page-configuration.md#record-pages). Its **Add Orders** list takes its rows from the page operation `waves.available_orders`, which uses the same batched query as below. Finding the orders that still have units to wave no longer joins the order lines a second time. On a database with 1,000,507 orders, of which 1,817 were open, that took it from about 40 seconds to 0.1 seconds, with the same orders returned.

The balances of the chosen lines are then read again in batches of 250. One read of all 5,337 lines that a multi-line profile chose took between 8 and 24 seconds on that database, because PostgreSQL underestimates a long list of ids.

The rest of this page describes the screen before that change. It still serves pages of the `wave_order_selection` type, which is deprecated and keeps working in 1.x.

The wave order selection screen is a native React page (`WaveOrderSelection`),
not a SQL-backed dynamic table. Its live configuration supplies `wave_id` and
can enable timed refreshes. It uses the existing wave-management endpoints.

Wave details, available orders and profile previews now share
`serialize_orders_progress()`. A scoped SQL query aggregates allocation and
pick quantities per line, then aggregates lines per order. It returns the same
progress fields as the previous serializer without loading order/line ORM
relationships or issuing queries per line. Progress definitions are unchanged.

The screen renders 50 orders at a time. Search, column filters, sorting and
select-all operate on the full loaded result, including rows on other pages.
Order IDs support text filtering and case-insensitive search. Candidate orders
are fetched when entering Add Orders; normal wave polling does not fetch them.
Polling skips hidden tabs and requests still in flight. Explicit refreshes
cancel superseded requests, and stale responses cannot replace newer results.

## Measurements

Local wave 98 has 1,000 orders / 3,000 order lines. A read-only comparison on
2026-09-05 returned identical progress dictionaries for every order:

| Progress serialization | Queries | Elapsed |
| --- | ---: | ---: |
| Previous | 7,001 | 2,230.71 ms |
| Batched | 1 | 16.52 ms |

Browser requests on the previous managed server ranged from approximately
2.7–6.8 seconds. Updated-server requests measured approximately 43–58 ms.
These are local measurements, not a concurrent throughput guarantee.

Reproduce the read-only comparison with:

```sh
PYTHONPATH=Web:. python3 tests/performance/profile_wave_selection.py --wave-id 98
```

Frontend regression tests cover bounded rendering, searching outside the
current page, deferred candidate loading, retry and overlapping polls.
PostgreSQL rollback tests verify per-line quantity caps, split allocations,
completed/short work, empty orders and constant query count:

```sh
LIFECYCLE_POSTGRES_TESTS=1 PYTHONPATH=Web:. python3 -m pytest tests/web/engine/waves
```

No API endpoints or database schema were added. Responses still contain all
matching orders; exceptionally large candidate sets may eventually warrant
server-side pagination. Local servers started without automatic code reload
must restart their Web service after applying the backend change. Rebuild the
frontend with `npm run build` from `gui` when serving the production assets.
