# Volume and performance tests

These tools exercise a local or otherwise disposable Warehouse Together
environment. They must never be pointed at production.

## Seed historical order volume

The seeder creates a dedicated `VP-CLIENT`, `VP-OWNER`, a configurable product
catalogue, and cancelled historical orders. Cancelled orders are intentional:
they add realistic retained volume without being picked up by the live
allocation scheduler, which currently queues every `NEW` order.

The operation is deterministic and idempotent for a given prefix. Existing
warehouse data is preserved.

```bash
python3 tests/performance/seed_orders.py \
  --orders 100000 \
  --lines-per-order 3 \
  --products 1000 \
  --prefix VP100K
```

The connection is read from the repository's `.env` using the normal
`DATABASE_HOST`, `DATABASE_PORT`, `DATABASE_NAME`, `DATABASE_USER`, and
`DATABASE_PASSWORD` settings.

After seeding, the script analyzes the affected tables and prints row counts
and elapsed time as JSON.

## Run a small operator load

The lightweight runner signs in once per simulated operator and repeatedly
loads the real server-side Orders table. It covers the first page, a deep page,
and a server-side sort. Use only a known local development account.

```bash
python3 tests/performance/operator_load.py \
  --base-url http://127.0.0.1:5002 \
  --operators 3 \
  --duration 30 \
  --email "$WT_STRESS_EMAIL" \
  --password "$WT_STRESS_PASSWORD"
```

The report includes request count, errors, throughput, and p50/p95/max latency
for each scenario. This is an initial smoke test, not a replacement for a
distributed load generator at higher concurrency.

## Profile the live Orders SQL

This runs `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` against the SQL stored in
the live `order_headers` page version, using the same count and pagination
wrappers as the table renderer:

```bash
python3 tests/performance/profile_orders.py
```

Because `ANALYZE` is enabled, the statements are executed as well as planned.

## Compare fresh count-and-page strategies

This read-only POC calls the current Orders table renderer as its baseline and
compares it with a window count and a materialized CTE. It uses the unchanged live
page SQL, not the separate optimized-SQL experiment. It does not change the live
page, renderer, APIs, or database data.

```bash
python3 tests/performance/compare_table_count_strategies.py --repeats 3
```

Results are checkpointed to `output/performance-analysis/count-strategies.json`.
The script checks exact response equality, including row order and serialized
values, for the first page, a deep page, sorting, header/aggregate filters, no
matches, and an out-of-range page with a nonzero total. Window-count fallback
queries for empty pages are included in timings.

Measurements include SQL execution, fetching, and renderer serialization, but
exclude HTTP, authentication, configuration loading, and browser rendering.
There is one discarded first-page warmup per strategy, then rotating execution
order and min/median/max timings. This is a sequential local comparison, not a
concurrent load test. The session uses a single read-only repeatable-read
snapshot for consistent comparisons, and a 60-second timeout per statement.

Default ordering is explicitly mapped and validated for this Orders query.
The POC does not implement a general SQL-order parser or change the production
renderer's strategy. Review that mapping if the live page SQL changes.

## Follow orders through allocate, pick, pack, and ship

The operational runner activates a pristine range from the reserved `VP100K`
fixture, seeds exactly enough isolated pick stock, and passes the range through
the real allocation, wave clustering/release, task completion, packing moves,
and outbound shipping services. It leaves all resulting records in place.

Start with a canary, then use non-overlapping ranges for larger batches:

```bash
python3 tests/performance/operational_flow.py \
  --start 1 \
  --orders 10 \
  --operators 3 \
  --picks-per-second 100
```

The runner refuses to reuse an already-activated range. This is deliberate: a
rerun must not replenish or reship an order that has already entered the live
workflow. The JSON report includes timings for prepare, allocation,
clustering/release, concurrent picking, concurrent packing/shipping, plus
end-state lifecycle and inventory checks.

If the process is interrupted after preparation, resume that exact range with
`--resume`. Completed task details and shipped cartons are skipped; transient
PostgreSQL deadlocks are retried and counted in the report.

Operational stock is distributed pseudo-randomly but reproducibly across the
warehouse's configured PICK-area locations and stored as loose pick-face
inventory. The default shared rate limiter caps the combined workload at 100
pick starts per second across all simulated operators. Pass
`--picks-per-second 0` only for an unpaced concurrency test.

## Stress the engine end to end through the API

`engine_stress_test.py` runs a whole warehouse cycle against a running server,
using only the public API: purchase orders, receiving onto pallets, putaway to
bulk, sales orders, waves, allocation, demand-led replenishment to pick faces,
clustering, release, picking, packing and shipping. Every stage runs with
several operators in parallel, while chaos and cycle counting carry on in the
background.

The chaos simulates real-world mistakes: stock goes missing without the system
knowing, stock turns up, and operators post wrong adjustments. The script
keeps its own model of what is physically on the shelves, so pickers only pick
what is really there (short picks raise count tasks) and counts submit the
physical figure. At the end every location holding the run's stock is counted,
then checked again with a non-posting count. The script then verifies that:

- received - shipped == on hand + suspense, for every product;
- on hand matches the physical model;
- suspense holds exactly the injected losses, so wrong adjustments net to zero;
- every unshipped unit was deferred, finished or short-picked;
- no pick, replenishment or count work and no reservations are left open;
- after writing suspense off, on hand == received - shipped - written off.

Each run creates its own client, owner, products and locations, prefixed
`EST-<run id>`, so it is segregated from other warehouse data. Nothing is
cleaned up afterwards.

Part of bulk, and some pallet pick faces, use run-specific location types that
keep the pallet's licence plate rather than exploding it on putaway. This means
replenishment and picking also work from licence plates.

### Handset picking

With `--handsets N` (default 2), a share of the waves (`--handset-wave-share`)
is picked on handsets instead of through the API. Each handset operator is its
own local test user, `est-<run id>-hs<n>@example.test`, with the
`--handset-role` role and a random password the script never prints or stores.
Each operator has its own trolley (equipment and location). Operators connect to
the handset server's Socket.IO endpoint and run the Container Picking process,
answering every `input_request` prompt in JSON:

1. Scan the trolley.
2. Link fresh totes to pick tasks.
3. For each pick: scan the location, the allocated licence plate and the item,
   confirm the quantity, and scan the tote.
4. Drop the totes at staging.

A share of scans are deliberately wrong (`--mis-scan-rate`), and the process
must reject every one. Handset pickers also take only what is physically there,
so lost stock produces handset short picks.

The run copies the `--handset-install-id` install into its own install, with
licence plate scanning and its own staging drop. It deactivates the copy at the
end and never changes the shared install. Trolleys take the highest-priority
released pick in the whole warehouse, so handset waves run at priority 999.
Each trolley also only scans as many totes as there are handset tasks waiting.

The extra traceability checks verify that:

- every handset task records the trolley, tote and operator that did it;
- every tote's history runs source -> trolley -> staging -> carton, with the
  picked quantity;
- licence plate picks moved the units from that plate into that tote;
- every licence plate has its receipt and putaway;
- every shipped carton is on its shipment lines;
- trolleys end empty and logged off.

### Short-pick scenarios

Before each picking round, operators top up spare pick faces from bulk. Then a share of allocated pick-face lines (`--sabotage-share`) is made physically short: emptied (`--empty-face-share`), part-emptied, or with the product's other faces emptied too (`--chain-share`). API waves take turns through `--short-policies`:

- `reallocate` asks for inline reallocation onto the picker's tote, sometimes gated to the pick area;
- `requeue` sends the shortage back to allocation;
- `accept` reduces the order line's fulfilment.

Pickers sometimes report a short although the stock is there (`--false-short-rate`). Handset shorts give **Damaged Item** or **Not Enough** (`--damaged-share`), with reallocation on in the run's install.

Every short is recorded with its outcome. The checks verify that:

- reallocated picks come from another shelf, on the same tote and order line, for exactly the shortage;
- short-pick holds are released by counts, and every held shelf is counted;
- accepted shorts reduce fulfilment by exactly the short, and other shorts leave it alone.

A warning, which does not fail the run, lists reallocations declined while free stock sat on other faces. The report's `reconciliation.shorts` section breaks the outcomes down by policy. To exercise successful reallocation, give the faces spare stock and avoid chained shortages:

```bash
python3 tests/performance/engine_stress_test.py --short-policies reallocate \
  --chain-share 0 --empty-face-share 0 --demand-ratio 0.4 --topup-share 1 --pick-locations 80
```

See [engine stress findings](engine-stress-findings.md) for what the runs have found so far.

The handset server must point at the same web server as `--base-url` (its
`WAREHOUSE_BASE_URL`). Pass `--handsets 0` to pick everything through the API.
The account limit is 20 sign-ins an hour, and every run signs in once as the
`--email` user.

```bash
python3 tests/performance/engine_stress_test.py \
  --base-url http://localhost:5002 \
  --handset-url http://localhost:8081 \
  --email "$WT_STRESS_EMAIL" \
  --password "$WT_STRESS_PASSWORD" \
  --workers 8 \
  --orders 150 \
  --loss-rate 0.3 --bad-adjustment-rate 0.2
```

Pass `--seed` to repeat a run's choices. Concurrency means the interleaving
still differs between runs. The scheduler can keep running; its allocation,
clustering and replenishment jobs then race the script. The report, including
per-endpoint latency, retry counts and every failure, is written to
`output/engine-stress/<run id>.json`. The exit code is non-zero when a check
fails or any operation failed after retries.
