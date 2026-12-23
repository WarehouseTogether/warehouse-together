# Kitting API and database design

Status: implemented in the working tree, 28 September 2026. This four-table design replaces the earlier nine-table proposal. See [Kitting operation and integration guide](kitting.md) for installation, API examples, and first-release limits.

## Core approach

Use four new tables: `boms`, `bom_lines`, `work_orders`, and `work_order_completions`. Reuse existing products, inventory, receipts, inventory transaction history, locations and moves.

The finished kit and every component are ordinary products. A BOM line only expresses a relationship: this recipe needs this product in this quantity. It does not duplicate the product record. For example, the same pump product could appear once in a bicycle kit and twice in a workshop kit; that quantity belongs to the recipe line, not to the product.

Manufacturing changes the existing inventory table directly, through a single engine transaction. Existing inventory transaction logs record the component decreases and finished-stock increase. There is no separate production stock-entry table.

Physical kits/simple assembly, manual staging and partial completion remain the starting scope. Site allocation queries are responsible for staging exclusions. Production still checks existing reservations, stock eligibility and availability under locks.

## Four new tables

| Table | Purpose | Main fields |
| --- | --- | --- |
| `boms` | A specific recipe version producing an ordinary product. | `id`, `code`, `revision`, `product_id`, `output_quantity`, `base_uom_code`, `instructions`, `status`, `version` |
| `bom_lines` | Products and quantities required by that recipe. | `bom_id`, `product_id`, `quantity`, `base_uom_code` |
| `work_orders` | Instruction to make a quantity at a location for an owner. | `id`, `bom_id`, `owner_id`, `location_id`, `quantity`, `status`, `due_date`, `version`, external reference and creation fingerprint |
| `work_order_completions` | One partial/full build, including its retry identity and output receipt. | `id`, `work_order_id`, `quantity`, `output_receipt_id`, `request_id`, `payload_hash`, `response`, `completed_at`, actor |

Use `BIGINT` internal IDs and whole base-unit quantities, and `TEXT` work-order IDs consistent with existing orders. Creation, release and closure actor/time fields and a terminal reason are recorded where applicable. These fields cover the initial lifecycle without a separate event subsystem.

```mermaid
erDiagram
    products ||--o{ boms : "finished product"
    boms ||--o{ bom_lines : recipe
    products ||--o{ bom_lines : component
    boms ||--o{ work_orders : "fixed recipe version"
    owners ||--o{ work_orders : owns
    locations ||--o{ work_orders : "kitting location"
    work_orders ||--o{ work_order_completions : builds
    work_order_completions o|--|| inbound_receipts : "production output"
    inbound_receipts o|--o{ inventory : "existing provenance"
    products ||--o{ inventory : "existing stock"
    work_order_completions o|--o{ inventory_transaction_log : "consumption and output"

    boms {
        bigint id PK
        text code
        int revision
        text product_id FK
        bigint output_quantity
        text base_uom_code FK
        text status
        bigint version
    }
    bom_lines {
        bigint bom_id PK,FK
        text product_id PK,FK
        bigint quantity
        text base_uom_code FK
    }
    work_orders {
        text id PK
        bigint bom_id FK
        text owner_id FK
        text location_id FK
        bigint quantity
        text status
        bigint version
    }
    work_order_completions {
        bigint id PK
        text work_order_id FK
        bigint quantity
        text output_receipt_id FK,UK
        text request_id
        text payload_hash
        jsonb response
        timestamptz completed_at
    }
    inventory_transaction_log {
        bigint id PK
        bigint completion_id FK
        bigint inventory_id
        bigint quantity_change
        jsonb old_row
        jsonb new_row
    }
```

Products, owners, locations, receipts, inventory and the transaction log already exist. Only `completion_id` is new on the existing transaction log. Other standard metadata fields are omitted from the diagram for readability.

## Recipe versions without duplicate snapshots

Each `boms` row represents one version, with a unique `(code, revision)`. A recipe is editable in `DRAFT`. Releasing it freezes the header and lines; further changes create a new BOM row/version. Retiring a recipe prevents new releases against it but leaves existing work executable. The finished product for a recipe code is fixed.

A work order references that exact immutable BOM row. This removes both the separate `bom_revisions` table and the copied `work_order_components` table. Draft orders may switch recipes; release locks in the selected released version. Requirements are calculated from BOM quantities and the ordered quantity. Component identity/client alignment and positive quantities are validated on release; recipes cannot use their own output recursively.

BOM quantities are in frozen base units. Calculate ratios exactly as `build quantity × line quantity ÷ BOM output quantity`; reject fractional component results without rounding. A product's base-unit meaning cannot be redefined underneath existing stock or released recipes. Ordinary conversion-factor changes do not affect these stored base-unit quantities.

## Posting a build

For a recipe requiring two A and one B per kit, completing six kits performs the following in one transaction:

1. Lock the work order, serialize its request key, and recheck its remaining quantity.
2. Lock eligible stock layers at the kitting location; revalidate owner, holds, condition, lot/expiry and available quantities after existing allocations.
3. Create the completion record and its production output receipt, then associate the stock audit context with the completion ID.
4. Decrease component inventory by 12 A and 6 B; create 6 finished kits in ordinary inventory at the kitting location, using the output receipt.
5. Let the existing inventory audit record each change, with production consume/produce action types. Flush the correct changes under each action context.
6. Update work-order progress/status and save the original completion response, then commit everything together.

Any failure rolls back the entire build, including receipt, completion, stock changes and audit rows. Reuse shared stock helpers without internal commits. A replay returns the stored response and consumes nothing further. Normal move APIs then put the finished stock away.

Net completed quantity is initially the sum of completion quantities. No duplicated mutable component balances are required. Recipe demand comes from the immutable BOM; actual consumption comes from the linked transaction history.

## Reusing transaction history safely

The existing log already preserves before/after inventory snapshots and quantity changes when stock rows are changed or removed. Add a nullable, indexed `completion_id` foreign key and extend the existing audit context/trigger plumbing to populate it. This is internal audit work, not a new HTTP API. Scope and clear this context after the command so later unrelated stock changes cannot inherit it.

Finished stock retains its production receipt through moves and splits. The receipt has a unique link from its completion, so traceability follows:

`inventory → production receipt → completion → inventory transaction log → consumed component receipts/lots`.

Inventory rows can merge or disappear without losing the recorded build history. The log stores lot IDs and expiry in its row snapshots already; capture any mutable lot-code/custom-attribute values needed for historical traceability in the existing JSON audit payload at posting time as well. Do not reconstruct historical attributes solely from a current mutable lot record.

This makes the inventory audit a required part of production history. Verify its installation and recorded consume/produce rows before committing, retain production-linked audit records, and prohibit deleting referenced completions. Queries must distinguish consumption/output from merge or retirement housekeeping; summed quantity deltas must reconcile to the BOM and actual output. Test these cases against the migrated PostgreSQL schema and installed triggers.

## Retry handling without a separate request table

Work-order creation supplies a stable `id` and stores a normalized creation-payload hash on that row. The interface generates the ID once; integrations provide one or use their mapped reference. Identical authorized retries return the existing order; different creation data with the same ID conflicts. Paired external source/reference fields have a unique owner-scoped constraint when supplied.

Completions have unique `(work_order_id, request_id)`, a payload hash and the original response. Lock the work order and check for a committed replay before evaluating stale versions or remaining quantities. A changed payload with the same key fails. The client keeps the same key after a timeout and creates a new one only for an intentional new build.

Master-data edits use stable identifiers and `expected_version`, rather than promising replayable responses for every administrative write. Draft line edits and recipe release serialize on the same BOM header lock. No general production-request table is needed.

## APIs

Two API families, used by both dynamic pages and integrations. Standard envelopes, filtering, pagination, authentication and server-side permissions follow existing conventions.

| Methods | Endpoint | Purpose |
| --- | --- | --- |
| GET, POST | `/api/boms` | List recipe versions; create a draft recipe/version with optional component lines or copy an existing recipe. |
| GET, PATCH | `/api/boms/{id}` | Read/edit a draft recipe; release or retire it. |
| POST | `/api/boms/{id}/lines` | Add an existing product and quantity to a draft BOM. |
| PATCH, DELETE | `/api/boms/{id}/lines/{product_id}` | Edit/remove a draft recipe line. |
| GET, POST | `/api/work-orders` | List orders; create an order, optionally releasing it atomically. |
| GET, PATCH | `/api/work-orders/{id}` | Read requirements, availability and progress; edit drafts, release, cancel or close short. |
| GET, POST | `/api/work-orders/{id}/completions` | List builds or record completed quantity and backflush stock. |
| GET | `/api/work-orders/{id}/completions/{completion_id}` | Read a build and its linked consumption/output audit history. |

Creation accepts all BOM lines together for integrations; individual line endpoints support existing form/table pages. Work-order detail includes shortage/availability calculations, so neither a separate shortage API nor separate component requirement endpoints are needed. No new movement APIs. Production page mutations are REST-only actions, without preceding SQL writes.

The initial workflow still supports draft/released/in-progress/completed, cancellation before production and reasoned close-short after a partial build. Production determines progress; clients cannot set completed quantity directly. Completed records cannot be edited or deleted.

Reversal is outside this release. Completion requests reject unsupported fields such as `kind` and `reverses_completion_id`; completed records cannot be edited or deleted. A future reversal must restore the original component identities from audit history atomically and verify that identifiable, unallocated output is still available.

## Changes to existing structures

- **Inventory:** no schema change. Component decreases and finished-kit stock live here as usual.
- **Products:** no schema change. Kit and component products use the same master data.
- **Inventory transaction log:** add nullable `completion_id`, update audit plumbing, and capture any necessary lot attribute snapshot in existing JSON payloads.
- **Receipts:** use the existing receipt-type field for internal `PRODUCTION` receipts; no new columns. Every completion gets an output receipt, including for products not normally receipt-tracked. Keep supplier reports and inbound inspection routing distinct from production output.
- **Allocations/tasks/locations:** no schema changes for manual staging. Query authors configure staging exclusions.

This reduces nine proposed tables to four. It removes duplicate stock-history storage, separate recipe-version headers, copied work-order recipes, and dedicated request/event tables. The remaining foundations are atomic posting, audit correlation/retention, immutable referenced recipes and safe completion retries. The earlier foundation review's snapshot and separate history-table suggestions are superseded by this design where they conflict.
