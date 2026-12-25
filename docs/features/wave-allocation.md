# Wave and allocation API

Wave domain operations use `/api/waves`. The wave screen and operational callers invoke the same transactional commands; unused duplicate wave mutation routes have been removed. SQL profile authoring and preview remain internal administration interfaces.

## Wave operations

| Method and path | Purpose |
| --- | --- |
| `GET /api/waves` | Discover waves by status and strategy. |
| `POST /api/waves` | Create an empty `CREATED` wave from `wave_profile_id` (copying its strategy), with optional `priority`. `auto_allocate`, `auto_cluster` and `auto_release` default to the profile's choices. Names are unique ignoring case and surrounding spaces. |
| `GET /api/waves/{id}` | Read the wave and order progress. |
| `GET /api/waves/{id}/orders` | Read membership and progress. |
| `POST /api/waves/{id}/orders` | Select line quantities for `order_ids` atomically through the profile SQL; at most 500 orders. |
| `DELETE /api/waves/{id}/orders` | Remove draft responsibility for `order_ids`; preserve assignment identity and history. Optional `deallocate: true` releases unused stock. |
| `POST /api/waves/{id}/allocate` | Request missing allocation for this wave’s assignments, including retries after release. |
| `GET /api/waves/{id}/allocation-status` | Read allocation progress. |
| `GET /api/waves/{id}/allocations` | Read this wave’s reservations; `uncovered_only=true` selects stock still needing pick work. |
| `POST /api/waves/{id}/release` | Validate readiness and release pick tasks. |
| `POST /api/waves/{id}/cancel` | Cancel an unreleased wave without linked tasks and release its allocations. |
| `PATCH /api/waves/{id}/status` | Request `CLUSTERING`, `READY`, `RELEASED`, `CANCELLED`, `DEFER_REMAINDER`, or `FINISH`; all other statuses are derived. |

Release, cancel and status requests accept `expected_current_status`. A mismatch returns 409. Release requires valid assigned quantities, full allocation, completed clustering and current pick work. Cancelled orders are rejected; an order with earlier shipments can still supply its remaining assignments. Cancelled waves cannot reopen. Released waves support shortage retry, supplemental clustering and explicit deferral, while their original release date remains. Removing orders is prohibited once they have linked pick tasks. Auto-allocation on membership changes occurs in the same transaction, so a queueing failure cannot leave a misleading success response.

Concurrent allocation or order changes can also return 409; retry the wave command after the competing operation completes. Cancelled queue work retains its ID and history as a completed entry with a cancellation log, so existing allocation references and integration tracking remain valid.

Wave mutations preserve the installed wave workflow's page grants. Bulk picking can request clustering through its existing process permission. API keys use the normal operational authorization policy.

## Assignment selection and shortage commands

A profile has one `filter_sql` query. It selects from `wave_candidates` and must return `orderline_id`; `quantity` is optional and defaults to the full available balance. Preview and saving use the same query. Saving rechecks balances under locks and rejects duplicates, fractions, negative or excessive quantities.

```sql
SELECT orderline_id, LEAST(available_quantity, 4) AS quantity
FROM wave_candidates
WHERE customer LIKE '%ACME%'
```

Each assignment has one current `quantity`. Allocated, picked and shipped totals are calculated from its work records. The same line can have concurrent assignments in different waves.

`DEFER_REMAINDER` and `FINISH` use the existing status endpoint. First submit `preview: true` to see affected assignment IDs, quantities and `expected_versions`; submit those versions to confirm. `FINISH` covers the whole wave and rejects picked stock or open shipments still awaiting dispatch. Deferring stops only the selected unpicked work and makes that balance eligible for normal waving; it does not create another wave. Existing command records retain quantity changes without a new history table.

## Request and execute allocation

Outbound demand is defined in `Web/engine/orders/demand.py`. Order-level reports use its scoped query;
SQL-backed allocation pages read `wms.orderline_demand`, generated from the
same definition. Migration `20261010_120001` installs that view. Assignment calculations in `Web/engine/waves/demand.py` are exposed by migration `20261018_120001` as `wms.wave_assignment_demand` and `wms.unassigned_orderline_demand`; fresh schema
bootstrap installs it too. Publish the corresponding page catalog updates
after applying the migration.

`fulfilment_quantity` remains the agreed total target, including units already
shipped. Shipping does not decrement it. `remaining_to_ship` subtracts completed
shipments; `unallocated_quantity` then subtracts active allocations. Lifetime display values are floored at zero, while assignment mutations validate raw balances and reject inconsistencies. Coverage is capped per line before aggregating an order, so
excess reservations or shipments on one line cannot hide another line's shortage.
Released allocations and cancelled/open shipment lines do not cover demand.

`POST /api/allocations/requests` accepts exactly one of `order_ids`, `orderline_ids` or `assignment_ids` (1–500 IDs), plus optional `priority`, `allocation_template_id`, and `retry_failed` (default false). It returns 202 with selected order IDs, queue IDs and counts. It locks orders, rejects missing/cancelled orders, and subtracts active reservations and completed shipments from demand. Repeated requests reuse active queue rows. An explicit failed retry retains its queue ID and attempt history.

```json
{"order_ids": ["ORDER-100", "ORDER-101"], "retry_failed": true}
```

`POST /api/allocations/executions` processes existing demand. Its controls are `batch_size` (1–500, default 100), `max_batches` (1–20, default 1), `retry_failed` (default false), and optional `order_ids`, `allocation_type`, or `allocation_template_id` filters. Failed entries are made eligible once before execution, never repeatedly inside the same run. Each batch commits independently. The response reports partial successes, errors and `pending_count`/`has_more`; an execution with engine errors returns HTTP 500 with the report. Continue pending work with another bounded execution.

```json
{"batch_size": 100, "max_batches": 5, "retry_failed": false}
```

Read progress through `GET /api/allocations/queue` and `GET /api/allocations/queue/{id}`. Read successful reservations through `GET /api/allocations`. Collections accept `filter[order_id]`, `filter[orderline_id]`, `filter[wave_assignment_id]`, `filter[status]`, `filter[product_id]`, `after_id`, and `limit` (1–500). Follow `meta.next_after_id` while `meta.has_more` is true. Queue records expose named statuses, attempt counts, last-attempt timestamps and diagnostic logs. Allocation records are current reservations; shipped outcomes belong to shipment history.

Allocation request, public wave mutation and task priority endpoints accept `Idempotency-Key`. Wave mutations also generate a durable server key when none is supplied, so assignment changes always have actor, time and before/after quantities in existing command history. A key replays its original response for the same actor, operation and payload; a changed payload returns 409. `Idempotency-Replayed` identifies a replay. Queue executions intentionally process the next eligible work on each call and do not replay.

## Task priorities and migration

`PATCH /api/tasks/{id}` accepts `priority` and optional `expected_priority`. `POST /api/tasks/priorities` accepts those fields with 1–1000 `task_ids` and optional `only_raise`. Both update open tasks atomically and reject stale expected values or terminal tasks. The failed-allocation replenishment priority policy lives in the scheduling service, which uses the same priority mutation service.

Queue processing uses `POST /api/allocations/executions` with an explicit `max_batches`; check `summary_report.has_more` and call again to continue.

The bundled allocation/retry and priority pages use these APIs instead of SQL mutations. The wave screen uses the canonical domain routes. Existing installed page versions require the normal catalog upgrade/publishing workflow to receive page configuration changes.

## Automatic steps

A wave's own state decides what comes next, so no step or job starts another one directly. `Web/engine/waves/automation.py` holds the rule:

1. Any saved change that updates a wave passes through `recompute_wave_status`. If the wave is due a step it may take by itself, the wave is registered for the worker that already allocates after a commit.
2. The worker locks the wave, checks the rule again and makes the same status request as the **Manage Wave** buttons. The command history records it under `automatic-wave-steps`.
3. The clustering jobs look for waves waiting to be clustered, whoever asked. When a job creates the pick tasks, that change registers the wave for release.
4. The scheduled **Allocation Queue Processor** also takes any step that was missed, for example because the web server restarted.

To add another automatic step, add a choice to the profile and the wave, and a line to `next_step`. The existing steps and jobs do not change.
