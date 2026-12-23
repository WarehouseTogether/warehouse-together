# Kits and work orders

Kitting uses ordinary products and inventory. A released bill of materials (BOM) defines the quantities needed for a batch. A work order fixes the recipe, stock owner, kitting location and quantity. Recording a **work order completion** consumes components and creates finished inventory at that location in one transaction.

The [database design and endpoint list](kitting-api-and-schema-proposal.md) includes the schema diagram. Implementation is in `Web/engine/production/service.py`; the shared UI/integration API is in `Web/api/production.py`.

## Operator workflow

1. In **Manufacturing → Bills of Materials**, create a BOM for the finished product. Set its output batch quantity and add component products in base units. Release the recipe once it is correct. To change a released recipe, use **Create New Revision**.
2. In **Manufacturing → Work Orders**, create an order using the released recipe, owner, kitting location and quantity. Edit the draft if needed, then release it.
3. Use the existing move processes to bring components to the kitting location. **Component Requirements** shows total demand, actual consumption, remaining demand and staged availability. Availability is indicative; completion also rechecks holds, containers and traceability.
4. Record the quantity actually completed. Partial completions are supported. Supply a finished lot when the product requires one, an expiry when needed, and optionally an existing output container at the kitting location.
5. Review **Completion History → Stock Transactions**. Move the finished stock away using the normal move processes.

Work orders become `IN_PROGRESS` after partial production and `COMPLETED` when the ordered quantity is reached. A draft or released order with no production can be cancelled with a reason. An in-progress order can be closed short with a reason. Closure does not move or dispose of remaining staged components.

BOM pages and APIs accept the existing `configurator`, `inventory_controller` and `supervisor` roles. Work-order execution accepts `inventory_controller` and `supervisor`, with existing administrator/API authentication conventions. Page permissions do not replace server-side command checks.

## Stock rules

- All quantities are positive whole base units. The exact ratio `completion quantity × component quantity ÷ BOM output quantity` must be integral. There is no rounding, scrap allowance or overproduction.
- Eligible components come from the order's owner and location. Existing active allocations are deducted. Blocked conditions, expired stock, packed component containers and incomplete required traceability are excluded. Existing location holds apply.
- Components are selected by earliest expiry, then creation date and inventory ID. Partial stock layers are supported. Empty layers use the existing retirement behavior.
- Finished inventory uses condition `GOOD` and an internal `PRODUCTION` receipt. This is not an inbound supplier receipt and does not initiate inbound inspection.
- Kit expiry defaults to the earliest consumed component expiry and cannot exceed it. An expiring component requires expiry tracking on the finished product. Existing minimum-life and lot-attribute rules also apply.
- Each completion is atomic: receipt, component decreases, finished stock, inventory audit and order progress commit together. Missing or inconsistent production audit causes the entire operation to roll back.
- Released recipes are immutable. Existing orders can finish against a retired recipe, but new orders/releases cannot use it. Product base units are checked against those captured on the recipe.
- Components form a shared pool at the kitting location; they are not reserved by work order. Site allocation-query owners remain responsible for excluding staging when required.

## Integration examples

Use the same authenticated APIs as the dynamic pages. Successful single-record results are wrapped in `data`; collection responses use `data` and `meta.page`. Creation returns HTTP 201, including creation/completion replays. Validation returns 400, missing records 404, and stale versions, shortages or conflicting retries 409.

Create a recipe with two components:

```http
POST /api/boms
Content-Type: application/json

{
  "code": "REPAIR-KIT",
  "product_id": "REPAIR-KIT",
  "output_quantity": 1,
  "instructions": "Pack two levers with one patch pack.",
  "lines": [
    {"product_id": "LEVER", "quantity": 2},
    {"product_id": "PATCH", "quantity": 1}
  ]
}
```

Release using its returned ID and version:

```http
PATCH /api/boms/1
Content-Type: application/json

{"expected_version": 1, "status": "RELEASED"}
```

Create and release a work order atomically, or omit `release` to create a draft:

```http
POST /api/work-orders
Content-Type: application/json

{
  "id": "WO-1001",
  "bom_id": 1,
  "owner_id": "OWNER-1",
  "location_id": "KIT-01",
  "quantity": 10,
  "external_source": "ERP",
  "external_reference": "1001",
  "release": true
}
```

Read `/api/work-orders/WO-1001` for the current version, progress and component requirements. Stage components using existing movement APIs, then post a partial completion:

```http
POST /api/work-orders/WO-1001/completions
Content-Type: application/json

{"request_id": "WO-1001-run-1", "expected_version": 1, "quantity": 6}
```

This consumes 12 `LEVER` and 6 `PATCH`, produces 6 `REPAIR-KIT`, and returns the completion ID, output receipt/inventory IDs, remaining quantity, order status and new version. Use that new version and a new request ID for the next intentional completion.

For traced output, add `expiry_date` (`YYYY-MM-DD`), `output_container_id` and/or `lot: {"lot_code": "BATCH-1001", "attributes": {...}}`. Flat `lot_code` and `lot_attributes` are also accepted for configured forms; do not mix the two lot representations. The standard screen collects lot code and expiry. For products with mandatory custom lot attributes, supply them through the API or choose a lot already containing the required attributes.

**Retries:** keep the same work-order ID and original creation payload after a creation timeout. Keep the same completion request ID and entire payload, including `expected_version`, after a completion timeout. A committed completion returns its stored response without producing stock again. Reusing a key with different data conflicts. Reloading the completion screen creates a new submission identity; inspect history before re-entering a completion whose outcome is uncertain.

Administrative edits require `expected_version`. For line deletion, pass it as a query parameter, for example `DELETE /api/boms/1/lines/LEVER?expected_version=2`. Copy a recipe with `POST /api/boms` and `{"copy_from_id":1}`. Released recipes support retirement only; draft headers support output-quantity/instruction edits.

Work-order PATCH accepts draft recipe/owner/location/quantity edits, notes/due date, and lifecycle transitions. Cancellation and short closure use `status: "CANCELLED"` or `"CLOSED_SHORT"` plus `reason`. Progress is derived from completions and cannot be set by clients.

Collection pagination uses `page[number]`, `page[size]` and `sort`. BOM filters are `filter[status]`, `filter[product_id]`, `filter[client_id]`, `filter[code]`; work-order filters are `filter[status]`, `filter[owner_id]`, `filter[product_id]`, `filter[external_reference]`. Completion detail includes linked audit snapshots, including the consumed lot code and attributes as they were at production time.

## Installation

For an existing database, apply Alembic revision `20260928_120001` after `20260927_120001` using the normal deployment migration workflow. It adds four tables plus the nullable indexed `inventory_transaction_log.completion_id` foreign key, replaces the existing three audit functions, and updates their saved automation definitions. It does not rewrite stock. Schedule the DDL during the usual maintenance window and retain a verified backup; automatic downgrade intentionally refuses to destroy production history.

After deploying the application and migration, synchronize the page catalog:

```sh
python -m Web.page_system.catalog sync
python -m Web.page_system.catalog sync --apply
```

The dry run identifies local page conflicts. Resolve those without blindly overwriting site customizations. The catalog adds thirteen pages under **Manufacturing**. Audit automation resynchronization and fresh installations load the new canonical functions. Retain production-linked audit records as part of completion history.

Fresh empty databases use the existing `python -m Web.page_system.catalog bootstrap-fresh-db` workflow, followed by normal seed/catalog/automation setup. The historical initial migration chain has an unrelated missing-owner-table dependency when run from an empty database; this feature does not rewrite old migrations.

## Verification and first-release limits

PostgreSQL tests cover partial/full completion, normal moves of finished stock, atomic rollback, existing reservations, stock eligibility, lot/expiry history, immutable recipes, exact batch ratios, stale versions, duplicate requests, concurrent work orders, role checks, audit context isolation and the actual additive migration. Run with `STOCK_POSTGRES_TESTS=1` against a dedicated test database; tests own disposable schemas.

Browser verification used a separate test database to create/release a recipe and work order and record two completions (six plus four kits) through the dynamic forms. The screens showed the expected component consumption and a completed order with ten finished kits. All 173 targeted feature and surrounding regression tests passed; catalog validation and lint checks passed. The warehouse's existing application database is not migrated by this implementation task.

This release covers physical assembly with manual staging. It does not implement sales-only bundle expansion, directed staging picks, recursive production, work-order reservations, scrap/by-products, production costing, or completion reversal. Completion records cannot be edited/deleted, and reversal payloads are rejected. Existing inventory movements remain the route for staging and putaway.

The repository-wide Alembic drift check still reports existing differences for `engine.page_catalog_state` and redundant unique IDs on older tables. It reports no kitting-table differences; the targeted migration test passes independently.
