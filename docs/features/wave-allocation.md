# Wave and allocation API

This reference is for integrators and developers who create waves, reserve stock or change task priorities through the API. Supervisors should use [waves and allocation](../warehouse-processes/outbound/waves-and-allocation.md) and [split orders across waves](../warehouse-processes/outbound/split-orders-across-waves.md).

The wave screen uses the same commands, so the API applies the same checks. The host, IDs and quantities in the examples are examples.

## How the parts fit together

1. An order line asks for a quantity.
2. A **wave** takes responsibility for some or all of that quantity. Each piece of responsibility is an **assignment**.
3. An **allocation request** joins the queue. The allocator looks for stock and creates an **allocation**, which reserves it.
4. The wave is clustered into pick tasks and released.
5. Shipping completes the demand.

An order can also be allocated without a wave.

## Access

| Work | API key capability |
| --- | --- |
| Read and change waves | `waves:read`, `waves:write` |
| Read and request allocation | `allocations:read`, `allocations:write` |
| Change task priority | `tasks:write` |

Keys limited to clients or owners cannot use these routes. Wave profiles contain SQL and are kept on administrator pages.

## Wave operations

| Method and path | Purpose |
| --- | --- |
| `GET /api/waves` | List waves by status and strategy |
| `POST /api/waves` | Create an empty `CREATED` wave from `wave_profile_id`, which sets its strategy. `priority` (0 to 1000) is optional. `auto_allocate`, `auto_cluster` and `auto_release` follow the profile unless you send them. |
| `GET /api/waves/{id}` | Read the wave and its order progress |
| `GET /api/waves/{id}/orders` | Read the orders in the wave and their progress |
| `POST /api/waves/{id}/orders` | Add up to 500 `order_ids`. The profile decides the quantity of each line. |
| `DELETE /api/waves/{id}/orders` | Remove `order_ids` from a wave. Send `deallocate: true` to release unused stock too. |
| `POST /api/waves/{id}/allocate` | Request stock that the wave is still missing. Accepts `retry_failed`. |
| `GET /api/waves/{id}/allocation-status` | Read counts of allocated, queued and unallocated lines |
| `GET /api/waves/{id}/allocations` | Read the wave's reservations. `uncovered_only=true` shows stock with no pick work yet. |
| `POST /api/waves/{id}/cluster` | Build pick work for the wave, with containers for each order. Needs `allowed_containers`. Accepts `created_task_subtype` and `full_pallet_subtype`; see [full pallets](../warehouse-processes/outbound/waves-and-allocation.md#full-pallets). |
| `POST /api/waves/{id}/release` | Check the wave and release its pick tasks |
| `POST /api/waves/{id}/cancel` | Cancel a wave that is not released and has no linked tasks, and release its stock |
| `PATCH /api/waves/{id}/status` | Request a status, or defer and finish work |

Wave names are unique. Capitals and spaces at either end do not make a name different.

Wave detail and command answers use `success` with named fields, not the `data` envelope. The list and `allocation-status` use `data`.

### Create and fill a wave

`WMS_KEY` holds your API key, as in the [API quick start](../components/api-quick-start.md).

```bash
curl -sS -X POST "https://wms.example.com/api/waves" \
  -H "X-API-Key: $WMS_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: wave-morning-1" \
  -d '{"name": "Morning 1", "wave_profile_id": "PROFILE-1", "priority": 60, "auto_allocate": true}'
```

Take `wave_id` from the answer, then add orders:

```bash
curl -sS -X POST "https://wms.example.com/api/waves/42/orders" \
  -H "X-API-Key: $WMS_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: wave-morning-1-orders" \
  -d '{"order_ids": ["ORDER-100", "ORDER-101"]}'
```

Held and cancelled orders cannot join a wave. With `auto_allocate`, the stock request is saved together with the new members, so you never get members without their request.

### Release, cancel and guard

Release, cancel and status requests accept `expected_current_status`. If the wave is in another status, the request returns `409`.

A wave can be released when:

- its assigned quantities are valid
- every assigned unit is allocated
- clustering is complete
- the pick work is up to date
- none of its orders is cancelled

An order that has already shipped in part can still supply its remaining assignments. A cancelled wave cannot be reopened. Orders with linked pick tasks cannot be removed from the wave.

A released wave can still retry a shortage, cluster extra work and defer what is left. A `409` can also mean that another command changed the wave or its orders at the same time. Wait for it, read the wave and try again.

### Automatic steps

A wave can allocate, cluster and release itself. `auto_allocate`, `auto_cluster` and `auto_release` turn on each step, and the wave's own state decides when it happens. No step or job starts another one directly. `Web/engine/waves/automation.py` holds the rule:

1. Any saved change that updates a wave passes through `recompute_wave_status`. If a clustering or release step is due, the wave is registered for the worker that already allocates after a commit.
2. The worker locks the wave, checks the rule again and makes the same status request as the **Manage Wave** buttons. The command history records it under `automatic-wave-steps`.
3. The clustering jobs look for waves waiting to be clustered, whoever asked. When a job creates the pick tasks, that change registers the wave for release.
4. The scheduled **Allocation Queue Processor** also takes any step that was missed, for example because the web server restarted.

`auto_allocate` works when orders are added, as described above.

To add another automatic step, add a choice to the profile and the wave, and a line to `next_step`. The existing steps and jobs do not change.

### Status requests

`PATCH /api/waves/{id}/status` accepts `CLUSTERING`, `READY`, `RELEASED`, `CANCELLED`, `DEFER_REMAINDER` and `FINISH`. Every other status is worked out from the work itself.

| Request | Effect |
| --- | --- |
| `DEFER_REMAINDER` before release | Keeps allocated stock and gives back only the part that is not allocated |
| `DEFER_REMAINDER` after release | Stops all unpicked work and gives it back |
| `FINISH` | Closes the whole wave. It is refused if picked stock or an open shipment is still waiting to leave. |

The quantity that is given back can join another wave. It does not create a new wave.

Do both in two steps:

1. Send the status with `preview: true`. The answer shows the affected assignments, quantities and `expected_versions`.
2. Send it again without `preview`, and with those `expected_versions`. If an assignment has changed since, you get `409`. Preview again.

## Assignment selection and shortage commands

A wave profile has one SQL query that chooses lines. It reads `wave_candidates` and must return `orderline_id`. `quantity` is optional and is the full available balance when you leave it out.

```sql
SELECT orderline_id, LEAST(available_quantity, 4) AS quantity
FROM wave_candidates
WHERE customer LIKE '%ACME%'
```

If a line has 10 available, this example puts 4 in the wave and leaves 6 for another.

| Column | Meaning |
| --- | --- |
| `order_id`, `orderline_id`, `customer`, `order_type` | Order details |
| `creation_date`, `ship_by_date` | Order dates |
| `client_id`, `owner_id`, `product_id` | Whose stock, and which product |
| `ordered_quantity`, `fulfilment_quantity` | The original and the agreed quantity |
| `shipped_quantity` | Already shipped |
| `assigned_remaining_quantity` | Already in waves and not finished |
| `available_quantity` | Free to join a wave |
| `unallocated_quantity` | Without reserved stock |

The query must be a single read-only `SELECT` or `WITH` statement, with no semicolon. The preview and the saved wave use the same query. The balances are checked again when the wave is saved. Repeated lines, fractions, negative numbers and quantities above the balance are refused.

One line can be in several waves at once. Each assignment has its own quantity, and its allocated, picked and shipped totals come from its own work.

## How demand is worked out

| Quantity | Meaning |
| --- | --- |
| `fulfilment_quantity` | The agreed total for the line, including units already shipped. Shipping does not reduce it. |
| Remaining to ship | `fulfilment_quantity` less completed shipments |
| `unallocated_quantity` | Remaining to ship, less active allocations |

For example, a line for 20 has shipped 8 and has 7 allocated. It has 12 remaining to ship and 5 unallocated.

Extra stock on one line never hides a shortage on another. Released allocations, and shipment lines that are cancelled or still open, do not count as covering demand.

## Request and execute allocation

### Request stock

`POST /api/allocations/requests` adds demand to the queue and returns `202`.

```json
{"order_ids": ["ORDER-100", "ORDER-101"], "priority": 60, "retry_failed": true}
```

| Field | Rule |
| --- | --- |
| `order_ids`, `orderline_ids` or `assignment_ids` | Send exactly one, with 1 to 500 IDs |
| `priority` | 0 to 32767, 50 unless you set it. Higher goes first. |
| `allocation_template_id` | Optional rules to use. Without it, a wave assignment uses the template set for its strategy in [`wave_allocation_templates`](../warehouse-processes/outbound/waves-and-allocation.md#choose-an-allocation-template-for-a-strategy), if there is one. |
| `retry_failed` | `false` unless you set it. `true` also reopens requests that are `FAILED`, `ERROR` or `HELD`. |

The answer lists the orders, the `queue_ids`, and counts of `newly_queued`, `already_queued` and `retried`. Existing reservations and shipments are taken off first, so asking twice does not reserve twice. The application normally tries to allocate straight after it saves the request. The scheduled processor picks up anything left.

### Queue statuses

| Status | Meaning |
| --- | --- |
| `UNPROCESSED` | Waiting for the allocator |
| `PROCESSING` | Being worked on now |
| `COMPLETED` | Finished or closed |
| `FAILED` | Not enough suitable stock. It is tried again when stock or rules change. |
| `ERROR` | Something went wrong. A person must look at it. |
| `HELD` | A supervisor took the stock back. It waits until someone releases it. |

### Run the queue yourself

`POST /api/allocations/executions` processes waiting requests. The scheduler does this for you, so you need it only for your own timing.

```json
{"batch_size": 100, "max_batches": 5}
```

| Field | Rule |
| --- | --- |
| `batch_size` | 1 to 500, 100 unless you set it |
| `max_batches` | 1 to 20, 1 unless you set it |
| `order_ids`, `allocation_type`, `allocation_template_id` | Optional limits on what is processed |
| `sweep_max_age_minutes`, `sweep_max_groups` | Also retry `FAILED` groups not tried for this long |

Each batch is saved on its own, so an answer can report part success. Read `summary_report`: it has the counts, `pending_count` and `has_more`. Call again while `has_more` is `true`. If a request ended in an error, the status is `500` and the report is still in the body.

`retry_failed` is accepted here but has no effect. To retry failed requests, use one of these:

| Route | Use |
| --- | --- |
| `POST /api/allocations/requests` with `retry_failed: true` | Retry for chosen orders, lines or assignments |
| `POST /api/allocations/queue-rows/retry` | Retry or release chosen `queue_ids`, up to 500 |
| `POST /api/allocations/queue-rows/dismiss` | Close `queue_ids` that no longer need stock |
| `POST /api/allocations/retry-sweep` | Retry `FAILED` groups across the warehouse |

### Read progress

`GET /api/allocations/queue` and `/api/allocations/queue/{id}` show requests, with status, attempt count, last attempt and log. `GET /api/allocations` shows reservations. Both lists accept:

- `filter[order_id]`, `filter[orderline_id]`, `filter[wave_assignment_id]`, `filter[status]`, `filter[product_id]`
- `limit` from 1 to 500, 100 unless you set it
- `after_id`: send `meta.next_after_id` while `meta.has_more` is `true`

Allocations show current reservations. For what has left the building, read the outbound shipments.

### Change a reservation

| Route | Effect |
| --- | --- |
| `POST /api/allocations/{id}/unpick` | Put picked stock back. `demand_action` says what happens to the demand: `HOLD` (the default), `REALLOCATE` or `CANCEL`. |
| `POST /api/allocations/{id}/deallocate` | Release one reservation. The line's request is then `HELD`. Send `status: "CANCELLED"` to lower the line's agreed quantity instead. |
| `POST /api/allocations/{id}/split` | Split one reservation into two |
| `POST /api/allocations/{id}/relocate` | Move a reservation to other stock |

These are supervisor or stock control actions. Check the fields in the API schema before you use them.

## Task priorities

`PATCH /api/tasks/{id}` changes the priority of one open task. `POST /api/tasks/priorities` changes 1 to 1,000 tasks in one transaction.

```json
{"task_ids": [501, 502], "priority": 90, "only_raise": true}
```

`priority` is 0 to 32767. `only_raise` leaves a task alone if its priority is already higher. `expected_priority` refuses the change if a task has moved on. Finished tasks are refused.

## Retries

Allocation requests, wave commands and task priorities accept `Idempotency-Key`. The same key and content return the first answer, with `Idempotency-Replayed: true`. Different content returns `409`. Executions are not replayed: each call works on the next requests.

## Problems and what to do

| Problem | What to check |
| --- | --- |
| Release returns `409` | Read the wave, then its `allocation-status`. A line may be short, or its pick work out of date. |
| A request stays `FAILED` | Read its log. Look for stock of the right owner and condition, location locks and expiry dates. |
| A request stays `HELD` | A supervisor took the stock back. Retry the queue row when the line should be allocated again. |
| Execution finds nothing | The requests are `FAILED`, `ERROR` or `HELD`, not `UNPROCESSED`. |
| An order adds no quantity to a wave | The profile query does not return its lines, or its full balance is already in another wave. |

## Related guides

- [Waves and allocation](../warehouse-processes/outbound/waves-and-allocation.md)
- [Split orders across waves](../warehouse-processes/outbound/split-orders-across-waves.md)
- [Scheduled jobs](../user-guide/admin/scheduled-jobs.md)
- [Integration API](../components/integration-api.md)
