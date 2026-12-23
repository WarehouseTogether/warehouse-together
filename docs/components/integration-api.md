# Integration API and compatibility

The supported integration interface uses warehouse resources and business commands under `/api`. Browser page names, handset scripts, database models and SQL authoring are internal implementation details. Business commands retain their validation, authorization and transaction boundaries.

## Documents and master data

`POST /api/orders` creates an outbound order and its optional `lines` in one transaction. Supply stable order and line IDs from the source system. Header and line amendments, line deletion and `POST /api/orders/{id}/cancel` are permitted only before processing begins. Allocation, wave or shipment history blocks ordinary amendments; physical warehouse work must be resolved through its own workflow. Quantities are positive whole base units.

`POST /api/inbound-shipments` creates a delivery or ASN with optional lines. Line maintenance uses `/api/inbound-shipments/{id}/lines`. Linked inbound order quantities, product/client/owner relationships, schedule capacity and receipt history are validated by shared services. Creation and multi-line planning are atomic.

`/api/inbound-orders` is the inbound document interface for every type, including purchase orders (`type: PURCHASE_ORDER`). Returns remain typed inbound documents. Purchase orders and physical inbound shipments remain separate resources.

Inbound expected quantities can be corrected below historical receipts when no outstanding shipment quantity remains, preserving the existing API behaviour. Receipt identities and actual quantities remain unchanged. Outstanding shipment plans prevent reducing demand below their combined committed quantity. Built-in pages now follow this same contract.

Product barcode maintenance uses `/api/products/{id}/barcodes`, with detail PATCH/DELETE by barcode ID. Primary barcode selection is serialized per product, duplicate identifiers are rejected and ownership is validated. Product PATCH supports `active`. A barcode lookup is still a filter on the product collection.

See [wave and allocation API](../features/wave-allocation.md) for allocation requests, queue execution, wave commands and generic task priorities.

## Printing and reference lookups

`POST /api/print-jobs` submits either raw print content or a saved label template with parameters. `GET /api/print-jobs` and `/api/print-jobs/{id}` expose job status; `/api/printers` and `/api/printers/{id}` identify available destinations. The internal `/api/printing/jobs` queue route delegates to the same service. Printer administration and worker claim/acknowledgement remain separate contracts because they have different permissions and responsibilities. See [print worker](print-worker/overview.md).

`GET /api/lookups/{code}` supplies a single `{data, meta}` envelope for searching, listing options and resolving a saved value. Named sources hide database model names from consumers. `autocomplete` and `model_select` form fields require a `lookup_source`. Source configuration stays in the administrative API.

## Inventory and inspection

- `/api/inventory/transactions` and its detail resource expose business stock history. `/api/logs` continues to mean application diagnostics.
- `/api/counts/results` and `/api/counts/submissions` expose counted quantities, variance and durable results. New submissions include empty locations. Historical submissions cannot reconstruct whether adjustments were posted; unknown metadata remains null.
- `/api/containers/movements` supports one or many containers. Atomic mode is the default. Explicit best-effort mode returns each outcome, preserves allocation policy, and rolls back unsuccessful items. Whole-container, loose-stock and bin movement retain their different rules.
- Loose-stock movement accepts exact inventory-layer selectors and expected-state guards. Keep the original expectations when retrying an uncertain physical action.
- `/api/containers/{id}/packing-completion` creates a carton and moves its allocations atomically. The existing carton ID replay contract remains intact. Print submission is separate from stock mutation.
- `/api/inventory/{id}/condition-changes` is an explicit stock command, including partial layer changes. Legacy nested condition-change PATCH and carton-close creation payloads remain adapters.
- Inspection collection filters replace receipt-specific navigation; ordinary inventory selection replaces inspection-only stock reads. Profiles, types and assignments have independent collection reads. The legacy configuration bundle remains an internal UI adapter.

## Safe command retries

New document creation, allocation requests, supported wave mutations and task priority changes optionally accept `Idempotency-Key`. Existing callers may omit it; integrations should supply it whenever a lost response could cause duplicate work. Use 1–128 letters, digits, dots, colons, underscores or hyphens.

The shared replay record is keyed by authenticated actor, operation and key. The response is committed in the same transaction as the business changes. An identical retry returns the original JSON and status; a changed payload returns 409. The `Idempotency-Replayed` response header identifies replay. Failed transactions do not reserve the key. Successful keys are retained without automatic expiry. Integration operators must not delete replay records while an original submission may still be retried.

Receipt submissions continue to require their existing header; see [receipt retry semantics](receipt-retries.md). Production completion, condition changes, packing and task confirmation retain their established request identifiers and domain-specific expected-state guards. There is no blanket promise that every POST or PATCH is replayable. Allocation execution intentionally processes the next eligible work on each invocation.

## Warehouse events

`GET /api/events?limit=100&cursor=...` returns a durable feed of committed changes. Optional `filter[resource]`, `filter[resource_id]` and `filter[event_type]` narrow it. Save `meta.next_cursor` only after successfully processing a page, and retain the same filters and credential scope for that cursor. Restart from the beginning when changing those selections.

Events contain a stable ID, resource identity, event type, schema version, timestamp and an allowlisted payload. Database triggers write them in the same transaction as orders, products, inbound documents, receipts, shipment headers/lines, inventory history and production completions. Rollback removes the associated events. There is no historical backfill of business events before the migration.

The feed orders by transaction and event ID and waits for older active transactions to finish. This prevents a slower commit appearing behind a cursor that has already advanced. A long-running transaction can delay delivery; an empty response is not proof that all in-flight work is complete. Consumers should poll again. Events are notifications with resource snapshots; they are not universally additive quantity deltas. Shipment-line state and actual shipped quantities distinguish shipping from planning or packing.

Events and successful replay records are retained. Webhook delivery, delivery acknowledgements and dead-letter management are not installed by this change; a connector can poll the feed and maintain its own acknowledgement. The cursor provides replay after connector downtime.

## Reconciliation snapshots

`POST /api/inventory-snapshots` captures current inventory layers with optional `product_id`, `owner_id` and `location_id` filters. A snapshot is immutable and belongs to its authenticated creator. `GET /api/inventory-snapshots/{id}?page[number]=1&page[size]=50` reads stable pages even while live inventory changes. Snapshots are limited to 100,000 layers per selection; narrow the filter for larger warehouses.

The snapshot's event cursor is a conservative starting point. Subsequent events can already be reflected in the snapshot. Reconcile by resource identity and current state instead of blindly adding event quantities. Retain snapshots according to the site's reconciliation policy; there is no automatic deletion.

## Integration credentials

API keys support resource capabilities, an optional expiry, and optional client/owner restrictions. Examples include `orders:read`, `orders:write`, `inventory:read`, `receiving:write`, `events:read`, `printing:write` and `print-worker:write`. Read and write are independent capabilities. `<resource>:*` grants both; `*` grants all. An empty capability list grants nothing. Legacy null capabilities preserve existing access.

Client/owner restrictions currently permit reads of products (including barcode/UOM children), owners, clients, inventory (including transaction history), receipts, orders, inbound orders/purchase orders and events. Other resources, reconciliation snapshots, and all mutations fail closed with 403 for these restricted credentials. They are not a promise of complete multi-tenant write isolation. Use a separately controlled capability-only credential for warehouse writes. Unsupported restricted-key operations return 403. Mixed-owner order headers are excluded unless every line is within the allowed owner scope. Inventory history requires both sides of a movement to be authorized. Restricted inventory reads retain `container_id` but omit nested container metadata, because a physical container may mix owners and its packing/shipment payload is not tenant-scoped. Ownership-transfer events are hidden from owner-restricted keys; client-restricted keys can receive a transfer only when both owners belong to the permitted client. Events lacking verifiable scoped history are excluded. Expired or inactive keys cannot authenticate. Key administration exposes scope metadata but never stored credentials.

## Documentation and upgrade

The public OpenAPI schema contains warehouse contracts. The complementary engine schema contains internal UI and administrative contracts. Both use one classification registry; an unclassified registered blueprint fails configuration rather than silently becoming public. Compatibility routes are marked deprecated where applicable.

Apply migration `20261004_130001` using the normal upgrade process before starting the updated application. It adds scoped-key fields, command replay records, count submissions, immutable inventory snapshots and the transactional event feed. Fresh-database bootstrap installs the same event triggers before stamping the head. Existing count result rows are backfilled with explicitly unknown historical posting metadata.

Run the normal engine/page catalog upgrade to install new lookup sources and migrated page actions. Existing custom pages and external consumers can continue using compatibility routes during migration. The catalog preserves locally customised pages through its normal conflict workflow. No live page publishing or deployment is performed merely by editing these source files.

See [API conventions](api-conventions.md) for errors, resource naming and pagination, and [integration handoffs](../user-guide/integrations.md) for operational acceptance and reconciliation.
