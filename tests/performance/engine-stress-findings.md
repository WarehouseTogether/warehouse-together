# Engine stress test findings

Findings from running `engine_stress_test.py` against the local `wms` database in November 2026. Each item says what was observed and whether its cause was checked in the code. These are review notes, not fixes: nothing below has been changed in the engine.

## Balance

Every completed run balanced. Received minus shipped equalled on hand plus suspense, on hand matched the physical model, and suspense held exactly the injected losses. Wrong adjustments netted to zero once counted. This held for runs of up to 300 orders, with 12 API workers or 8 API workers plus 3 handset operators, and up to 37 losses and 12 wrong adjustments per run.

## Location lock contention

**Observed.** With one pack-out location shared by eight packers, 322 of 396 packing completions needed retries, and one still failed after 10 retries. Task completion into a shared pick drop needed 206 retries in 666 calls. Calls were short (packing p50 about 90 ms), so this is not a long-held lock.

**Cause (checked in code).** Stock moves lock the source and destination `locations` rows with `SELECT … FOR UPDATE NOWAIT` (`lock_locations(..., nowait=True)` from `move_allocated` in `Web/engine/inventory/service.py`). They must use `NOWAIT` because they already hold allocation and inventory locks, and the documented lock order puts locations before those. The lock lasts until commit, and packing a carton is one transaction. Any other move into the same location therefore fails immediately instead of queueing. With no queue there is no fairness, so retrying callers can starve.

**Why the lock exists.** The location row stands in for "all stock in this location". This matters for:

- counts, whose snapshot and posting must not see a move commit in between, including moves that insert new rows;
- merging into a matching destination row, which is check-then-insert with no unique constraint on the merge key;
- location in/out lock checks.

Moves only need to exclude counts, not each other.

**Possible fix (not yet investigated).** Moves would take `FOR SHARE` on their locations and counts keep `FOR UPDATE`. The merge race would need a unique index plus upsert. Before changing this, confirm no other single-occupancy or capacity check relies on moves into a location running one at a time. Dynamic replenishment's pick-face check already uses its own lock.

**Effect on site.** Any single pack-out lane, staging location, trolley or busy pick face handles one move at a time across the whole warehouse.

## API contract

| Finding | Detail |
| --- | --- |
| Contention reported as 400/422 | "Location is being changed by another operation; refresh and try again" comes back as 400 from task completion and 422 from packing completion. Other routes use 409 for contention. The engine raises it as `ValueError`, and routes map `ValueError` to 400/422. Integrations that retry only on 409 will treat it as permanent. |
| Receipts lack `product_id` | `GET /api/receipts` returns the PO line and quantity but not the product. |
| Generic 404 message on wave commands | An unknown profile on `POST /api/waves` returns "Not found" rather than the command's "Wave profile not found". Other wave command errors may lose their messages the same way. Not yet traced. |
| History rows in inventory lists | `GET /api/inventory` includes consumed rows with quantity 0 and no location. |
| No wave creation API | Waves could only be created through the Create Wave page's SQL action. `POST /api/waves` was added for the stress test. |

## Configuration behaviour worth knowing

- Standard `BULK` and `PICK` location types explode containers on putaway, so licence plates do not reach picking unless a location type keeps them.
- Container Picking asks for the source licence plate only when `allow_inventory_swap` is on.
- The trolley process claims the highest-priority released pick task anywhere in the warehouse, for any owner. Any released work outranking a site's intended work is taken first.
- Sign-in is limited to 20 per account per hour (in-memory limiter by default).

## Environment

- The handset server process on this machine (PID 118) was running but not listening on any port.
- The 5002 web server predates `POST /api/waves`. Stress runs used a second web server on 5012 and a handset server on 8091 (see `.claude/launch.json`).

## Coverage gaps found

Short picks were only lightly exercised:

- pick shorts happened in 2 runs, 5 units in total;
- accepting a short as fulfilment and inline reallocation of shorts were never run;
- the handset "Damaged Item" reason was never chosen.

Most losses landed in bulk and were often counted before anyone picked there. The [short-pick scenarios](#short-pick-scenarios) below cover this now.

## Short-pick scenarios

The simulation now makes allocated pick faces physically short just before picking. It uses emptied faces, partial shortfalls and chained shortages (the product's other faces emptied too). Each wave gets a short policy (`reallocate`, `requeue` or `accept`). Pickers sometimes report a short when the stock is really there. Handsets use the run's install with `reallocate_short` on, and choose **Damaged Item** or **Not Enough**.

Across the runs: about 170 API pick shorts per run at default size, up to 146 handset shorts, 48 successful inline reallocations in the controlled run, and one two-hop reallocation chain. Holds, follow-up counts, fulfilment changes and the stock books were all checked.

### Bug: wave status column too short for short-fulfilment states (verified)

`wms.waves.status` is `VARCHAR(11)` in a database upgraded through the migrations. Migration `dbaef0ded764` made it a non-native Enum sized to `IN_PROGRESS`. Migration `20260823_130001` later added `PICKED_WITH_SHORTS` (18), `SHIPPED_WITH_SHORTS` (19) and `COMPLETE_WITH_SHORTS` (20) without widening it. The model declares an unbounded `String`, so only migrated databases are affected. `wms.allocation_queue.status` is also `VARCHAR(11)`, but its values fit.

When a wave with a shortfall reaches one of those states:

- the last short pick in the wave fails. `POST /api/task-details/{id}/complete` returns 400 with the raw `StringDataRightTruncation` text, which leaks database details to the caller;
- `DEFER_REMAINDER` and `FINISH` return 500, so the wave cannot be closed;
- the wave is left with an uncompletable pick and a reserved allocation.

The fix is a migration that widens `waves.status` to text.

### Bug: "best-effort" lifecycle refresh can abort the pick (verified by code and symptoms)

`_safe_recompute_for_tasks` in `Web/engine/tasks/service.py` catches any exception from the wave/order status refresh after a pick, to keep the pick succeeding. There is no savepoint, so a database error inside it leaves the PostgreSQL transaction aborted. The next statement then fails with `InFailedSqlTransaction`, and the whole pick is rolled back as a 400 with internal SQL in the message. Every run where waves reached a `*_WITH_SHORTS` state showed this. The fix is a `begin_nested()` savepoint around the refresh, and errors that never return SQL text.

### Bug: clustering deadlock on order rows (observed once)

`POST /api/waves/{id}/cluster` failed once with a PostgreSQL deadlock while locking a `wms.orders` row, against another transaction. That transaction was probably the scheduler's allocation or clustering job running at the same time. The engine reported it in the clustering report's `errors`. It needs the two lock orders comparing; not yet traced.

### Inline reallocation rarely succeeds when shortages cluster (by design, worth knowing)

Reallocation is all-or-nothing and excludes the shorted face. Under the default scenarios it was declined for every API short and almost every handset short, for three reasons, each confirmed in the history of the stock lines involved:

1. The first short on a face holds that face's whole free balance until it is counted, so the next short elsewhere cannot use it.
2. Demand usually spans every face holding the product, so there is no spare face.
3. Chained shortages empty the alternatives physically. A reallocation onto them shorts again; one two-hop chain was seen.

With spare stock and no chained shortages, 27 of 30 API and 21 of 22 handset reallocations succeeded. Every replacement came from another shelf, on the same tote and order line, for exactly the shortage.

### Reallocation declined while free stock existed (likely cause, unconfirmed)

In the controlled run, two 1-unit shorts were declined with "No full replacement was available" while 23 and 45 units were free on other faces. The planner locks candidates with `SKIP LOCKED`, so stock another picker is moving at that moment is skipped. That is the likely cause with 8 concurrent pickers, but the response cannot confirm it. `Plan.skipped_in_use` is counted but never returned, so "no stock" and "stock busy" give the same message. Surfacing it would make this diagnosable, and a short wait-and-retry may be worth considering.

### Trolleys can take work outside their wave (simulation fix, engine behaviour noted)

When run tasks vanished between counting and tote scanning (cancelled by counts, or deferred), a trolley claimed the next released pick in the warehouse. These were five real wave 124 tasks. They were released back unchanged (nothing was picked). The driver now recounts before every tote and exits through the process if foreign work still arrives. The engine behaviour is as noted above: the trolley process claims by priority across all owners.

### Simulation notes

- Dynamic replenishment chooses the lowest-sorted empty pick face anywhere in the pick area. Earlier runs' empty faces therefore received later runs' stock until each run's faces were sorted below all previous runs.
- Runs `EST-1122132437`, `EST-1122132611` and `EST-1122133226` stopped part-way and left waves, tasks, reservations or trolley stock open in the local database because of the bugs above.

## Retest after fixes (22 November 2026)

Three runs on the fixed code, after migration `20261122_120001` and a restart of the web and handset servers. The scheduler daemon was not restarted, so its jobs still ran the old code.

| Run | Scenario | Result |
| --- | --- | --- |
| `EST-1122145015` | Heavy short picks (8 API workers, 3 handsets, 171 pick shorts) | All checks passed, no failures. The same scenario failed 4–28 times before. |
| `EST-1122145255` | One pack station for 8 API workers | Books balanced; 4 calls starved out on location contention |
| `EST-1122145516` | Controlled reallocation (spare stock, no chained shortages) | All checks passed; 52 API and 15 handset reallocations; one warning and one starved call |

| Finding | Status |
| --- | --- |
| Wave status column too short | Fixed. A wave reached `COMPLETE_WITH_SHORTS`, and every wave in the reruns closed. |
| Lifecycle refresh aborts the pick | Fixed. No `InFailedSqlTransaction` in any rerun. |
| Location row lock serialises moves | Not fixed. 458 retries over 782 pick completions and 243 over 292 packing completions with one pack station. 4 calls still failed after 10 retries. |
| Contention returned as 400/422 | Fixed. Both routes now return 409. |
| Clustering deadlock | Not reproduced in the reruns. It was intermittent, so this doesn't show it's fixed. |
| Reallocation can't say why it declined | Fixed. 3 declines now report candidate stock in use. One decline (6 short, 18 free elsewhere, nothing skipped) is still unexplained. Two short-pick holds on the same product landed within 2 seconds of it, so a concurrent hold is the likely cause, but this isn't confirmed. |
| Trolleys claim work from any wave or owner | Not changed. The stress test's own guard prevented any foreign claims in these runs. |
| Database errors returned to callers | Fixed for task completion: database errors are logged and a generic message is returned. |
| Receipts lack `product_id` | Fixed. |
| Wave command errors lose their message | Fixed. An unknown profile now returns "Wave profile not found". |

## Retest after second round of changes (27 November 2026)

The same three scenarios on the current working tree, with the web (5012) and handset (8091) servers restarted. No new migrations. No scheduler process was running, so every concurrent transaction came from the stress script itself.

| Run | Scenario | Result |
| --- | --- | --- |
| `EST-1127092844` | Heavy short picks (8 API workers, 3 handsets, 250 pick shorts) | All checks passed, no failures. 1 warning: 2 reallocation declines with free stock elsewhere and nothing skipped. |
| `EST-1127093138` | One pack station for 8 API workers | Books balanced. 12 failures: 11 calls starved on location contention, 1 clustering deadlock. |
| `EST-1127093553` | Controlled reallocation | All checks passed, no failures. 38 API and 22 handset reallocations, 3 two-hop chains. The one decline with free stock was explained as busy. |

| Finding | Status |
| --- | --- |
| Location row lock serialises moves | Not fixed. With one pack station, 775 retries over 1,280 pick completions and 390 over 452 packing completions. 9 picks and 2 packing calls still failed after 10 retries, against 4 calls in the previous retest. |
| Clustering deadlock | Reproduced. `POST /api/waves/221/cluster` deadlocked while locking a `wms.orders` row. No scheduler was running, so the other transaction was one of the script's own calls, probably a pick completion or wave status change refreshing order status. The scheduler is therefore not needed to cause it. |
| Database errors returned to callers | Still present for clustering. The deadlock reached the caller in the clustering report's `errors`, with the full SQL statement. |
| Reallocation declines | Two declines in the heavy run (2 short with 26 free, and 1 short with 3 free) gave the plain "no full replacement" message with nothing skipped. Holds from concurrent shorts are still the likely cause, but this isn't confirmed. |
| Earlier fixes | Still holding: every wave closed, no `InFailedSqlTransaction`, contention returned as 409, and every handset trace check passed. |

## Retest after shared location locks (28 November 2026)

Stock writers now take `FOR SHARE` on locations, with a 300 ms bounded wait instead of `NOWAIT`. Counts, IN/OUT lock changes and dynamic replenishment's destination scope take `FOR UPDATE`. Migration `20261128_120001` adds an exclusion constraint for one owner per product per location. It was applied before the runs. The web and handset servers were restarted, and no scheduler was running.

| Run | Scenario | Result |
| --- | --- | --- |
| `EST-1128175010` | Heavy short picks (8 API workers, 3 handsets, 189 pick shorts) | All checks passed, no failures, no warnings |
| `EST-1128175339` | One pack station for 8 API workers | All checks passed, no failures |
| `EST-1128175641` | Controlled reallocation | All checks passed, no failures; 36 API and 18 handset reallocations |

| Endpoint, one pack station | 27 November (exclusive, `NOWAIT`) | 28 November (shared, bounded wait) |
| --- | --- | --- |
| Pick completion | 775 retries in 1,280 calls; 9 starved | 0 retries in 627 calls |
| Packing completion | 390 retries in 452 calls; 2 starved | 0 retries in 135 calls |
| Packing p95 / max | 277 ms / 2,165 ms | 409 ms / 508 ms |

Median latency is higher than before: pick completion 436 ms against 169 ms, and packing 256 ms against 123 ms. The earlier medians included many attempts that failed instantly on `NOWAIT`, so the figures don't compare directly. The worst case is much better, and no call needed a retry.

Other observations:

- **Merge race.** No live stock rows shared a merge key (location, container, product, owner, lot, expiry, condition and receipt) in any of the three runs. This was checked directly in `wms.inventory`, because the balance checks can't see duplicate rows.
- **Clustering deadlock.** Not seen in these runs. It is still unexplained.
- **Shorts.** A count on a held shelf still committed the hold while moves shared the lock: every held shelf was counted and no holds remained.

## Deadlocks on order rows (traced 28 November 2026)

The stress report showed one clustering deadlock (27 November). The PostgreSQL server log shows many more. There were 22 on 27 November, 29 in the 28 November runs and 9 in a traced rerun (`EST-1128181733`). The runs still passed because every one was absorbed: allocation treats a deadlock as contention and retries the queue row later, and the status refresh after picks and shipments runs in a savepoint that swallows errors. A traced copy of the web server recorded the Python stack of every `FOR UPDATE` on `wms.orders`, so each lock shape in the log can be matched to its code.

### Lock order in use

| Path | Order taken |
| --- | --- |
| Pick, short pick, pack, ship (`lock_line_commitments`, `_lock_shippable_orders`) | Orders sorted by id in one statement, then order lines |
| Lifecycle refresh (`_refresh_orders_and_waves`) | Orders sorted by id, then waves |
| Wave commands (`locked_wave`) | Orders sorted by id (`SKIP LOCKED`), then the wave |
| **Allocation (`_allocate_to_orderline`, `allocate_orders.py:593`)** | **One order at a time, in queue-row order (priority, retry, created), held until the chunk commits; then the lifecycle refresh** |
| **Clustering (`cluster_wave_by_order_container`)** | **The wave first (line 178), then its orders and lines (`lock_line_commitments`)** |

### Causes (checked in code and against the server log)

1. **Allocation locks orders unsorted.** A chunk of up to `ALLOCATION_CHUNK_SIZE` queue rows is one transaction. Each row's savepoint locks that row's order, and savepoints don't release locks, so the chunk builds up order locks in queue order. Two allocation runs at once deadlock with each other. Examples are the background opportunity worker (`opportunities._run_in_app`, triggered by counts and adjustments) and `POST /api/allocations/executions`. An allocation run also deadlocks with any pick, pack or ship that holds a sorted batch. This accounts for every single-row order lock in the log: allocation is the only code that takes one.
2. **Clustering locks the wave before its orders.** Every other path locks orders before the wave. A pick or shipment holds its orders and then waits for the wave in its status refresh, while clustering holds the wave and waits for those orders. This matches the reported deadlock: clustering was waiting on an order row while the other process waited on clustering's transaction. `update_wave_header` with release or cancel, and `mark_wave_cancelled`, also go from wave to orders through `_refresh_wave_orders`.
3. **Untraced:** two deadlocks between `SELECT … wave_orderlines … FOR UPDATE` and `UPDATE allocation_queue`, while locking an `orderlines` row.

### Effects

- Each deadlock stalls both transactions for PostgreSQL's `deadlock_timeout` (1 s) before one is cancelled. Allocation's `lock_timeout` is 5 s, so it does not cut in first.
- When the status refresh is the victim, the pick or shipment still succeeds, but the order or wave status is left stale until a later event recomputes it.
- When clustering is the victim, the wave is not clustered, and the error, with its SQL, is returned in the clustering report.

### Suggested fixes

1. **Allocation:** at the start of `_process_chunk`, lock the chunk's orders in one sorted statement with `FOR UPDATE SKIP LOCKED`. Process only the rows whose order was locked, and leave the rest unprocessed for the next run without counting an attempt. Allocation then never waits on an order, and the per-row lock becomes a re-read.
2. **Clustering:** read the wave unlocked, lock its orders and lines (`lock_line_commitments`), then lock the wave and validate it again. Apply the same order to `update_wave_header` with release or cancel, and to `mark_wave_cancelled`.
3. **Write the rule down** beside the stock lock order in `locking.py`: orders, then order lines, then waves; never a wave before its orders.
4. **Make swallowed failures visible:** count or log at warning level the refreshes that fail with a deadlock. The stress test could then fail on them, rather than this needing the server log.

## Retest after the order lock-order fix (28 November 2026)

**What changed:**
- **Allocation** (`_lock_chunk_demand` in `allocate_orders.py`): each chunk locks its orders, then their order lines, in one sorted `FOR UPDATE SKIP LOCKED` statement each, before any row is processed. A row whose order or line is busy stays UNPROCESSED for the next run, and no attempt is counted.
- **Clustering**: checks the wave without a lock, locks the wave's orders and lines, then locks the wave and checks it again. Any line added to the wave in between is locked too.
- **Wave release and cancel** (`update_wave_header` with `released_at` or `cancelled_at`, `mark_wave_released`, `mark_wave_cancelled`): lock the wave's orders, sorted, before the wave row is locked or written.
- **`locking.py`**: the docstring now states the order: orders, then order lines, then waves, all before stock locks.

**Runs:** EST-1128201354 (one pack station), EST-1128201608 (heavy), EST-1128201942 (reallocate).

| | Before (EST-11281750…, 1756…, 1817…) | After |
|---|---|---|
| Deadlocks in the PostgreSQL log | 29 across the day's runs, 9 in the traced run | **0** |
| `POST /api/allocations/executions`, slowest call | 14.7 s, 17.3 s, 6.1 s | 5.6 s, 6.2 s, 3.2 s |
| `PATCH /api/waves/{id}/status`, slowest call | 1,113 ms, 233 ms, 180 ms | 237 ms, 204 ms, 99 ms |
| Hard reconciliation checks | all passed | all passed |

**One warning check failed:** "reallocation used free stock on other faces when it existed (or said it was busy)", in the reallocate run.
- There were 6 declines with free stock on another face. 5 said the stock was in use by another operation; 1 gave the normal "no full replacement" message.
- This warning has failed on and off before (EST-1122134919, EST-1122145516, EST-1127092844).
- It concerns stock-row contention during inline reallocation, not order locks.

**Engine tests:** all pass. `test_scheduled_execution_is_also_the_sweep` used to expect `groups == 1` and get 39. The cause: the sweep's change-evidence query (`_EVIDENCE_SQL` in `opportunities.py`) was raw SQL with `wms.` and `engine.` written into it. `schema_translate_map` doesn't rewrite raw SQL, so inside an isolated schema the query read the real `wms` tables. It is now built from the models (`_evidence_query`) and compiles to the same SQL. On the real database it still runs and finds 45 groups.

## Retest with the sweep query fix (29 November 2026)

**Runs:** EST-1129093620 (one pack station), EST-1129093831 (heavy), EST-1129094333 (reallocate). The servers were restarted on the current working tree, with migrations at head (`20261128_120001`).

- **Checks:** all hard and warning checks passed in all three runs, and every run reported 0 failures. The reallocation warning that failed on 28 November passed this time.
- **PostgreSQL log:** no deadlocks, lock timeouts or other errors during the runs.
- **Endpoint errors are expected rejections:**
  - `PATCH /api/waves/{id}/status`: 15, 16 and 8 errors. These are deferral previews refused with 409 or 422 when nothing can be deferred.
  - `POST /api/inventory/adjust`: 5 errors, in the one-pack-station run. These are the test's deliberately bad adjustments being rejected.
- **Slowest `POST /api/allocations/executions`:** 4.6 s, 10.9 s and 2.2 s. No lock timeouts were logged, so the 10.9 s call was work, not waiting: a full batch on the heavy run. That compares with 14.7–17.3 s before the lock-order fix.
- **Packing and shipping:**
  - packing completion: median 175–257 ms, slowest 478 ms;
  - shipping: median 245–339 ms, slowest 585 ms.

## Scaled-up runs with more exceptions (29 November 2026)

**Exception rates used in all scaled runs:**

| Setting | Earlier runs | Scaled runs |
|---|---|---|
| loss rate | 0.15 | 0.25 |
| bad adjustments | 0.10 | 0.20 |
| short-pick sabotage | 0.3–0.4 | 0.5 |
| false shorts | 0.03 | 0.08 |
| handset mis-scans | 0.05 | 0.10 |

Pick faces were set to 160, top-up share to 1 and top-up units to 60. All short-pick policies were used.

| Run | Orders | Products | Purchase orders | Workers | Handsets | Orders per wave | Chaos events per phase | API calls | Time | Checks | Failures |
|---|---|---|---|---|---|---|---|---|---|---|---|
| EST-1129093831 (earlier heavy run, for comparison) | 150 | 20 | 20 | 8 | 3 | 40 | 40 | 8,870 | 301 s | 26/26 | 0 |
| EST-1129115936 (2×) | 400 | 40 | 40 | 12 | 4 | 80 | 80 | 16,703 | 476 s | 26/26 | 0 |
| EST-1129120733 (4×) | 800 | 60 | 80 | 16 | 6 | 100 | 160 | 27,482 | 898 s | 26/26 | 0 |
| EST-1129122355 (2× again, with lock sampling) | 400 | 40 | 40 | 12 | 4 | 80 | 80 | — | — | 25/26 (reallocation warning) | 0 |

**Balances:** every hard check passed at both scales.
- The PostgreSQL log shows no deadlocks.
- One `NOWAIT` refusal on `orders` was retried and succeeded.
- The endpoint errors are the test's deliberate rejections. In the 4× run, 48 bad adjustments were refused and 27 wave deferrals were refused.

**Latency as the load grew:**

| Endpoint | Before scaling | 2× | 4× |
|---|---|---|---|
| `POST /api/task-details/{id}/complete` (API pick), p50 | 561 ms | 779 ms | **1,674 ms** |
| `POST /api/task-details/{id}/complete` (API pick), p95 | 1,361 ms | 1,621 ms | 2,515 ms |
| `POST /api/outbound-shipments/{id}/ship`, p50 | 339 ms | 440 ms | 644 ms |
| `POST /api/containers/{id}/packing-completion`, p50 | 257 ms | 287 ms | 295 ms |
| `POST /api/waves/{id}/allocate`, p50 | 583 ms | 1,000 ms | 2,966 ms |
| `POST /api/replenishments/generate-dynamic`, slowest | 11.3 s | 22.7 s | **61.8 s** |
| `POST /api/allocations/executions`, slowest | 10.9 s | 12.4 s | **30.6 s** |

**Picks queue on the wave row (traced).** A sampler polled `pg_locks` every 200 ms during the second 2× run.
- About 95% of the time sessions spent waiting on locks was on `wms.waves`. The waiters were all at `recompute_wave_status`'s `SELECT … FROM waves … FOR UPDATE`, in the lifecycle refresh after every pick. The holder was running the wave's signal queries (`demand_assignments`, `demand_lines`, allocation and task counts) under that lock until it committed.
- The signal queries themselves are cheap: 10–110 ms on a 100-order wave. The cost is the queue. Every pick in a wave takes its turn through that part of its transaction, so pick latency grows with the number of pickers working the same wave.
- No location, stock or order lock waits showed up in the sample.

**Replenishment and allocation are slow from work, not locks.** Neither showed lock waits in the sample.
- `generate-dynamic` isn't scoped to an owner: it reads wave demand for the whole warehouse, and its slowest call grows with demand.
- The long allocation executions are full batches.
- Neither has been profiled yet.

**Suggested fix for the wave queue.** Refresh wave status after the pick commits instead of inside the pick's transaction. Note the wave as changed, and let a background refresher recompute it in its own short transaction, merging bursts of picks into one refresh. The allocation opportunity worker already works this way. Wave status would then lag a pick by milliseconds rather than being exact at commit. Order status can stay in the pick's transaction: order locks are per order and taken sorted, so they don't queue across a wave.
