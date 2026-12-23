# Condition-code schema proposal

Designed 25 September 2026; implemented in source 26 September 2026. See the [implementation and upgrade guide](condition-codes.md). The supplied migrations implement this design.

Use one small reference table and one required field on inventory. Each inventory line has exactly one condition. Reuse the existing inventory transaction log for history.

## Reference table

`wms.condition_codes`

| Field | Type | Rules | Purpose |
| --- | --- | --- | --- |
| `code` | `varchar(30)` | Primary key; uppercase letters, digits and underscores | Stable identifier, such as `GOOD` or `DAMAGED`. |
| `description` | `text` | Required, nonblank | Label shown to users. |
| `allocatable` | `boolean` | Required; defaults to `false` | Whether this condition permits normal order fulfilment, subject to all other stock controls. |
| `active` | `boolean` | Required; defaults to `true` | Whether operators may newly assign this code. |

Codes are shared across the installation, consistent with the existing shared reason-code catalogue. Owner-specific rules are outside this first version.

Seed only these two codes:

| Code | Description | Allocatable | Active |
| --- | --- | --- | --- |
| `GOOD` | Good stock | Yes | Yes |
| `DAMAGED` | Damaged stock | No | Yes |

Additional codes, such as `AWAITING_INSPECTION`, can be ordinary configuration records. Adding a code requires no new columns or enum migration.

`active=false` prevents new assignments; it does not change the eligibility of stock already carrying the code. Existing stock can still move with an inactive code, or be changed to an active code. Keep `GOOD` active because it is the default. Make `code` and `allocatable` immutable after creation through the configuration workflow; create a new code when different behaviour is needed. This avoids silently releasing or blocking existing stock through a configuration edit. Retire codes with `active=false` instead of deleting them.

## Inventory field

Add `wms.inventory.condition_code varchar(30) NOT NULL DEFAULT 'GOOD'`, referencing `wms.condition_codes.code`, with restrictive update/delete behaviour and an index.

Condition belongs to the inventory line: damage can affect part of a lot or container. It is independent of lot attributes, location locks and adjustment reason codes. A condition describes the stock; a reason code explains why a change was made.

Illustrative target DDL, not an executable deployment migration:

```sql
CREATE TABLE wms.condition_codes (
    code varchar(30) PRIMARY KEY,
    description text NOT NULL,
    allocatable boolean NOT NULL DEFAULT false,
    active boolean NOT NULL DEFAULT true,
    CONSTRAINT ck_condition_codes_code
        CHECK (code ~ '^[A-Z0-9_]+$'),
    CONSTRAINT ck_condition_codes_description
        CHECK (length(btrim(description)) > 0)
);

INSERT INTO wms.condition_codes (code, description, allocatable)
VALUES ('GOOD', 'Good stock', true),
       ('DAMAGED', 'Damaged stock', false);

ALTER TABLE wms.inventory
    ADD COLUMN condition_code varchar(30) NOT NULL DEFAULT 'GOOD',
    ADD CONSTRAINT fk_inventory_condition_code
        FOREIGN KEY (condition_code)
        REFERENCES wms.condition_codes (code)
        ON UPDATE RESTRICT ON DELETE RESTRICT;

CREATE INDEX ix_wms_inventory_condition_code
    ON wms.inventory (condition_code);
```

The FK validates existence. Active-code assignment, configuration immutability and operational eligibility require application validation; the DDL alone does not enforce them.

## Stock behaviour

For 3 damaged units out of a line of 100, retain 97 units on the original `GOOD` line and create a line of 3 with `DAMAGED`. Copy product, owner, location, container, receipt, lot, expiry and original stock age. Total physical quantity stays 100. A condition change does not change `last_moved`; no physical move has occurred.

Apply the split in one transaction under the existing stock locks. Require a positive whole quantity no greater than the stock available for the change, an expected current condition, and an active target code. A whole-line change updates the condition without splitting. Require a stable request identifier and use the existing audit request/operation/source identity to recognise committed retries, serializing this check with the stock change. Return the prior result for the same request; reject reuse with different quantity or target condition. Checking the current condition alone is insufficient for retries because a partial split leaves the source line's condition unchanged.

Include `condition_code` in every stock matching, grouping and merge key, including adjustment and count reconciliation. Moves, replenishment transfers, pick transfers and container changes must preserve it explicitly; they must not fall back to `GOOD` when creating a destination line. Different conditions must never merge.

`allocatable=false` blocks normal order allocation, replenishment supply, picking, packing, loading and dispatch. Recheck eligibility inside the transaction that performs each operation, including work created before the condition changed. Internal movements for segregation or investigation remain possible, subject to existing location and movement controls. A `GOOD` condition never overrides another restriction.

For existing reservations, keep the first version conservative:

- A whole-line change to a non-allocatable condition can block stock immediately while retaining its reservations. Outstanding work must fail its eligibility check and be resolved through the existing cancellation/reallocation workflow.
- A partial change may split only unallocated quantity that is not covered by open work. Do not silently transfer reservations or task references to the new line. If the affected quantity overlaps committed work, first block the whole line, then resolve that work before separating quantities.
- A condition change and an inventory operation must serialize on the same stock locks. An operation committed before the block is historical; the block cannot undo a completed shipment.

These requirements are implemented together with the migration. Applying this illustrative DDL alone without updating the stock operations would not make damaged stock safe from allocation or shipment.

## History and existing workflows

The current `wms.inventory_transaction_log.old_row` and `new_row` contain complete inventory-row JSON. They can record `condition_code` without new audit columns or another table. Use the existing actor, reason, source, request and transaction fields, with `change_type='CONDITION_CHANGE'`. A split's decrease and insert must share the audit context and transaction so their net quantity change is zero. Expose the condition from those snapshots in the existing transaction report.

The implementation carries condition into count-result and shipment-line snapshot columns and inspection/receipt JSON snapshots. Historical records predating this feature have an unknown condition unless independently evidenced; they are not inferred from today's stock row.

Receiving defaults to `GOOD` when no explicit condition is provided; workflows for damaged receipts or returns must supply their intended condition. Inspection outcomes must invoke the same validated stock-change operation to change a condition. An outcome label alone has no effect.

Keep existing location locks independent. This deliberately small model supports one condition at a time; it does not represent simultaneous independent recall and inspection holds. Do not advertise multiple-hold management or full tier-1 readiness from this schema alone.

## Implementation checks

The schema and stock enforcement use the existing service structure. The implementation extends the existing inventory PATCH, receiving and count payloads without introducing new endpoints.

Backfill existing inventory as `GOOD` only as a compatibility default, preserving all current location restrictions. This is not a quality certification: deployment must identify stock already known to be damaged or under review and assign the appropriate condition before enabling normal operations. Do not erase non-default conditions during rollback.

Acceptance checks for implementation:

1. Splitting 100 into 97 `GOOD` and 3 `DAMAGED` preserves quantity, traceability and original stock age; only 97 are eligible for normal fulfilment.
2. Moves, mixed containers, merging, adjustments and counts preserve the distinction.
3. A block applied after allocation prevents outstanding pick/pack/load/dispatch operations; concurrent changes cannot bypass it or oversubscribe stock.
4. Inactive codes cannot be newly assigned but do not lose their restrictions on existing stock.
5. Releasing a condition does not override a location lock; audit history records the user, reason and condition change, including both sides of a split.
6. Retrying a partial change cannot split the same quantity twice; receipt defaults do not overwrite an explicit condition.

Source anchors: [inventory and transaction models](../../Web/models.py), [inventory service](../../Web/engine/inventory/service.py), [stock locking](../../Web/engine/inventory/locking.py), [inventory audit snapshots](../../Web/alembic/versions/20260405_150001_fix_inventory_audit_function_resolution.py), and [inspection data model](inspection-data-model.md).
