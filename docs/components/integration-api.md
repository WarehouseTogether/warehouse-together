# Integration API

This reference describes the parts of the API that connected systems use: documents, stock commands, printing, events, snapshots and credentials. New to the API? Follow the [API quick start](api-quick-start.md) first. Paging, errors and dates are in [API conventions](api-conventions.md).

Integrate with the warehouse resources and commands under `/api`. Page names, handset scripts, database tables and page SQL are internal and can change between versions. [Versions and compatibility](../operations/versioning.md) lists what stays stable.

## Contents

- [Choose a route](#choose-a-route)
- [Documents and master data](#documents-and-master-data)
- [Printing and reference lookups](#printing-and-reference-lookups)
- [Inventory and inspection](#inventory-and-inspection)
- [Task completion](#task-completion)
- [Safe command retries](#safe-command-retries)
- [Warehouse events](#warehouse-events)
- [Reconciliation snapshots](#reconciliation-snapshots)
- [Integration credentials](#integration-credentials)
- [Limits](#limits)

## Choose a route

| You want to | Use |
| --- | --- |
| Create or change products and barcodes | `/api/products`, `/api/products/{id}/barcodes` |
| Send a purchase order or an expected return | `/api/inbound-orders` |
| Send a delivery or ASN | `/api/inbound-shipments` |
| Record received stock | `POST /api/receipts` |
| Send, change, hold or cancel a sales order | `/api/orders` |
| Read what was shipped | `/api/outbound-shipments` |
| Read or adjust stock | `/api/inventory` |
| Build kits | `/api/boms`, `/api/work-orders`: see [kits and work orders](../features/kitting.md) |
| Allocate orders and run waves | [Wave and allocation API](../features/wave-allocation.md) |
| Follow changes | `GET /api/events` |

## Documents and master data

### Sales orders

`POST /api/orders` creates an order and its `lines` in one transaction. Use order and line IDs from your own system. Quantities are positive whole base units.

| Change | Route | Allowed |
| --- | --- | --- |
| Change the order header | `PATCH /api/orders/{id}` | While the order is `NEW` and has no allocation, wave or shipment history |
| Change delivery details, customer reference or carrier service | `PATCH /api/orders/{id}` | Later too, until the order goes on a shipment |
| Add a line | `POST /api/orders/{id}/lines` | Before processing starts |
| Change or remove a line | `PATCH` or `DELETE /api/orders/{id}/lines/{line_id}` | Before processing starts |
| Hold or release | `POST` or `DELETE /api/orders/{id}/hold` | Until the order is shipped or cancelled |
| Cancel | `POST /api/orders/{id}/cancel` | Until stock is picked |

A change that comes too late returns `409`. Send `expected_status` with a `PATCH` to refuse the change when the order has moved on.

**Hold.** Send a `reason`. A held order is not added to waves, allocated, picked or shipped. Pick work that has already started, or that is shared with other orders, carries on. The answer says how many tasks were paused.

**Cancel.** Cancelling takes the order out of its waves, gives reserved stock back and cancels pick work that nobody has started. It is refused with `409` when stock has been picked, someone is picking the order, or the order is on a shipment or shipped. Cancelling the same order twice is safe.

### Purchase orders and other inbound orders

`/api/inbound-orders` holds every expected inbound document. `type` is `PURCHASE_ORDER` unless you send another value. The physical delivery is a separate record, so one purchase order can arrive on several deliveries.

- `POST /api/inbound-orders/{id}/lines` adds a line and `PATCH .../lines/{line_id}` changes one. There is no route to delete a line.
- Send `status: "CLOSED"` to close the order. The closure date is set for you.
- You can reduce an expected quantity, but not below what is still planned on open deliveries.
- `GET /api/inbound-orders/{id}` shows `received_quantity` on each line.
- The create route does not support `Idempotency-Key`. Read the order back before you repeat a request.

### Deliveries and ASNs

`POST /api/inbound-shipments` creates a delivery and its lines in one transaction. Set `type` to `ASN` for an advance shipping notice. A line can point to a purchase order line with `inbound_order_line_id`. The product and owner must match, and the planned quantity must fit what is left on the line.

- Lines are kept at `/api/inbound-shipments/{id}/lines`. A line with receipts cannot be changed or deleted.
- Closed and cancelled deliveries cannot be changed.
- A `receiving_slot_id` books a goods-in slot, and needs a planned time. A booking that clashes is refused.
- `GET /api/inbound-shipments/{id}` accepts the ID or the reference.

### Products

`POST /api/products` and `PATCH /api/products/{id}` maintain products. The ID, client and base unit cannot be changed afterwards. Set `active` to `false` to retire a product.

Barcodes are at `/api/products/{id}/barcodes`. Each barcode is unique. Setting `is_primary` on one clears it on the others. To find a product from a scan, use `GET /api/products` with `filter[code]`, which matches the product ID or a barcode, or `filter[barcode]`.

### Read what was shipped

`GET /api/outbound-shipments` returns shipments with their lines. Useful filters are `filter[order_id]`, `filter[status]`, `filter[shipped_from]` and `filter[shipped_to]`. A line shows `orderline_id`, `quantity`, `shipped_at` and the product, owner, lot, expiry date and serial number as they were when the line was created. Only a shipment with a `shipped_at` time has left.

## Printing and reference lookups

`POST /api/print-jobs` prints raw content or a saved label page with parameters. `GET /api/print-jobs/{id}` shows the job status. `GET /api/printers` lists the destinations and `GET /api/printables` lists the label and document pages the key can use. See [print worker](print-worker/overview.md) for the fields and statuses.

`GET /api/lookups/{code}` reads a named list. Add `term` to search, or `value` to find one saved value, but not both. The answer has `data` and `meta.count`. An administrator maintains the sources under **Admin**.

## Inventory and inspection

| Route | Purpose |
| --- | --- |
| `GET /api/inventory` | Current stock layers |
| `GET /api/inventory/transactions` | Stock history: what changed, by how much, when and why |
| `POST /api/inventory/adjust` | Add or remove stock with a reason code |
| `POST /api/inventory/{id}/condition-changes` | Change the condition of all or part of a layer |
| `POST /api/move/move-loose` | Move a quantity of loose stock |
| `POST /api/move/bin-to-bin` | Move everything in a location |
| `POST /api/containers/movements` | Move up to 500 containers |
| `POST /api/containers/{id}/packing-completion` | Create a carton and move its packed stock into it |
| `GET /api/counts/results`, `GET /api/counts/submissions` | Counted quantities, variance and the saved result |
| `GET /api/inspections` | Inspection records |

Some points to know:

- **Adjustments** need `product_id`, `location_id`, `owner_id`, `quantity_change`, `reason_code` and `reconciliation_mode` (`DIRECT` or `SUSPEND`).
- **Condition changes** need a `request_id`. Repeating the same ID and content returns the saved result.
- **Container movements** are atomic by default: if one container cannot move, none do. Send `mode: "best_effort"` to move what is possible. The status is then `207` when any container failed.
- **Packing completion** uses the container ID as its repeat key. The same contents return the first result. Different contents return `409`.
- **Bin moves** leave allocated stock behind by default. `allocated_policy` can be `UNALLOCATED_ONLY`, `BLOCK`, `MOVE` or `DEALLOCATE`.
- **Printing is separate.** Packing or moving stock through the API does not print a label.
- Application diagnostics are not stock history. They are in the [logs](../features/logging.md).

## Task completion

`POST /api/task-details/{id}/complete` confirms one step of a pick, replenishment or move. It suits a connected device or automation, not a business system. It moves stock.

| Field | Meaning |
| --- | --- |
| `user_id` | Required. The person doing the work. |
| `actual_qty` | Required. The quantity you are confirming now. |
| `expected_actual_quantity` | The quantity already confirmed on the step before this one. It is zero if you leave it out. |
| `to_location_id` | Where the stock goes. Needed for moves when the step has no destination. |
| `from_location_id`, `scanned_product_id` | Optional checks. A mismatch returns `422`. |
| `to_container_id`, `reason_code` | The destination container, and the reason for a short pick |

For example, a step needs 4 units:

1. Confirm the first two with `actual_qty: "2"` and `expected_actual_quantity: "0"`.
2. Confirm the other two with `actual_qty: "2"` and `expected_actual_quantity: "2"`.

If you repeat step 1 while the step is part done, you get `409` and no stock moves. Keep the original expectation when you retry after a lost answer. On `409`, read the step and check the physical stock. Do not just change the expectation and send the old movement again.

## Safe command retries

Send an `Idempotency-Key` header when a lost answer could cause duplicate work.

| Work | Key |
| --- | --- |
| `POST /api/orders`, `POST /api/inbound-shipments` | Optional |
| Allocation requests, wave commands, task priorities | Optional |
| Stock commands: adjust, move, unpick, counts | Optional |
| `POST /api/receipts` | Required: see [receipt submissions and retries](receipt-retries.md) |
| `POST /api/inbound-orders` | Not supported. Read the order back. |
| Work order completions, condition changes | Use the `request_id` field |
| Packing completion | The container ID |

Use 1 to 128 letters, digits, dots, colons, underscores or hyphens.

- A key belongs to the API key or user, and to one kind of command.
- The answer is saved with the change. The same request returns the same status and body.
- Different content with the same key returns `409`.
- A request that fails does not use up the key.
- Keys do not expire. Do not delete the saved records while a message could still be retried.

Orders, deliveries, waves, allocation requests and task priorities also return an `Idempotency-Replayed` header of `true` or `false`. Do not assume that a route not listed here can be repeated safely. Allocation execution is never replayed: each call works on the next requests in the queue.

## Warehouse events

`GET /api/events` returns a lasting feed of saved changes. It needs `events:read`.

| Parameter | Use |
| --- | --- |
| `cursor` | Continue after this point. Leave it out to start from the beginning. |
| `limit` | 1 to 500 rows, 100 unless you set it |
| `filter[resource]` | One resource from the table below |
| `filter[resource_id]` | One record |
| `filter[event_type]` | One type, such as `orders.update` |

The type is the resource followed by `.insert`, `.update` or `.delete`.

| Resource | Record | Fields in `payload.data` |
| --- | --- | --- |
| `products` | Product | `id`, `description`, `client_id`, `active`, `base_uom_code` |
| `orders` | Sales order | `id`, `alias`, `client_id`, `status`, `customer`, `ship_by_date` |
| `order-lines` | Sales order line | `id`, `order_id`, `product_id`, `owner_id`, `ordered_quantity`, `fulfilment_quantity`, `is_shipped` |
| `inbound-orders` | Purchase order or other inbound order | `id`, `type`, `owner_id`, `status`, `supplier`, `expected_arrival_date` |
| `inbound-shipments` | Delivery or ASN | `id`, `reference`, `client_id`, `type`, `status`, planned times |
| `receipts` | Receipt | `id`, `product_id`, `owner_id`, `quantity`, `receipt_type`, `received_date`, the linked lines and received attributes |
| `outbound-shipments` | Shipment | `id`, `reference`, `status`, `journey_id`, `tracking_reference`, `shipped_at` |
| `shipment-lines` | Shipment line | `id`, `outbound_shipment_id`, `orderline_id`, `quantity`, `status`, `shipped_at`, and the owner, product, lot and condition |
| `inventory-transactions` | Stock history entry | The product, location, container, receipt and quantity before and after, with the reason |
| `production-completions` | Work order completion | `id`, `work_order_id`, `quantity`, `output_receipt_id`, `request_id`, `completed_at` |

There is one more type, `allocations.source_swapped`. It records that a picker took different stock from the stock that was reserved.

### Read the feed

1. Read a page and process every row. Make your processing safe to repeat, and skip an event `id` you have already handled.
2. Save `meta.next_cursor` only when the whole page is processed.
3. Read again at once while `meta.has_more` is `true`. Otherwise wait before the next poll.
4. Keep the same filters and key for a saved cursor. Start from the beginning if you change them.

If your connector stops, it continues from the saved cursor. Events are kept, so nothing is missed.

### What the feed does not tell you

- An empty page does not prove that nothing is in progress. The feed waits for older transactions to finish so that no event appears behind your cursor. A long transaction delays delivery.
- An event is a picture of the record after a change. It is not a quantity to add up. Read the record when you need the exact position.
- A shipment line is created when stock is planned or loaded. Look at `shipped_at` before you report a shipment.
- The feed starts when it was installed. It has no events for earlier changes.

## Reconciliation snapshots

A snapshot saves the stock at one moment so that you can page through it while the warehouse carries on.

1. Send `POST /api/inventory-snapshots`. Add `product_id`, `owner_id` or `location_id` in the body to narrow it. An empty object takes everything.
2. Keep `data.id`, `data.row_count` and `data.event_cursor` from the `201` answer.
3. Read `GET /api/inventory-snapshots/{id}` with `page[number]` and `page[size]` until you have every page.
4. Add up the rows by product, owner and any lot or condition you compare.

| Rule | Detail |
| --- | --- |
| Size | Up to 100,000 stock layers. A larger request returns `422`, so narrow it. |
| Access | Only the key or user that created it can read it. It needs `inventory:write` to create and `inventory:read` to read. |
| Lifetime | Snapshots are not deleted automatically |

Use `event_cursor` to follow changes from the snapshot onwards. It starts slightly early on purpose, so some events after it are already in the snapshot. Compare each record with its current state. Do not add event quantities to the snapshot.

## Integration credentials

An administrator creates keys under **Admin → Integration → API Keys**. The [quick start](api-quick-start.md#1-create-an-api-key) has the steps. Give each connected system its own key, so that you can stop one without affecting the others.

### Capabilities

Each capability is a family and an action. `:read` covers `GET`. `:write` covers everything else and does not include reading. `:*` covers both, and `*` covers every family.

| Family | Covers |
| --- | --- |
| `products` | Products, barcodes and units |
| `partners` | Clients and owners |
| `orders` | Sales orders |
| `receiving` | Inbound orders, deliveries, receiving slots and receipts |
| `inventory` | Stock, serial numbers, moves, containers, counts, inspections, replenishment and snapshots |
| `locations` | Locations, types, locks, zones and areas |
| `allocations` | Allocation requests, queue and reservations |
| `waves` | Waves and wave profiles. `waves:diagnose` reads only the wave diagnosis. |
| `tasks` | Tasks and equipment |
| `shipping` | Outbound shipments and journeys |
| `production` | Bills of materials and work orders |
| `printing` | Printers, print pages and print jobs |
| `print-worker` | The routes used by the print worker |
| `events` | The event feed |
| `reference` | Reason codes, condition codes and lookups |
| `admin` | Users, settings and any resource not listed above, including `/api/suppliers` |

A key with no capability ticked has full access. A key that lacks the capability gets `403` with a message such as "API key requires orders:write". Some administration routes also need a signed-in administrator, so a key cannot use them.

### Client and owner limits

**Client IDs** and **Owner IDs** limit what a key can see. A limited key:

- can only read
- can read products, owners, clients, inventory, receipts, orders, inbound orders and events
- gets `403` for everything else, including snapshots
- does not see an order that has lines for owners outside its limit
- sees the container ID on stock, but not the container's details, because a container can hold stock of several owners
- does not see an event when its owner cannot be established

An owner-limited key does not receive events for stock that moves from one owner to another. A client-limited key receives them only when both owners belong to that client.

These limits do not make a key safe for writes on behalf of one client. Use a separate key with narrow capabilities for writes, and keep it in a system you control.

### Expiry and replacement

A key that is inactive or past its expiry gets `401`. To replace a key without a gap, create the new one, move the system to it, check **Last Used** on both, then deactivate the old one. Saved `Idempotency-Key` values belong to the old key, so finish or check uncertain messages before you switch. A snapshot can be read only by the key that made it.

## Limits

- There is no webhook or other push delivery. Poll the event feed.
- There is no store for failed messages. Your connector must keep its own attempts, answers and unresolved messages.
- Work order completions cannot be reversed.
- Carrier booking and accounting are not part of these routes.

## Related guides

- [API quick start](api-quick-start.md)
- [API conventions](api-conventions.md)
- [Receipt submissions and retries](receipt-retries.md)
- [Integration handoffs and reconciliation](../user-guide/integrations.md)
