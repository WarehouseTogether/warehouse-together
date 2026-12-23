# Serial tracking proposal

Designed 8 November 2026. Delivery steps 1–9 implemented on branch `serial-tracking` (8 November 2026); step 10 and handset prompts for `FULL` are not yet built.

## Summary

- A serialised unit is **an inventory line with quantity 1 and a `serial_number`**. Lines without a serial behave exactly as today.
- Each product has a **capture mode**: `NONE`, `IN`, `OUT`, `IN_OUT` or `FULL`. It decides when serials are scanned and how long they stay on stock.
- **No new tables.** The changes are columns, constraints and indexes on `products`, `inventory`, `inventory_transaction_log`, `outbound_shipment_lines` and `count_results`, plus reserved keys in the receipt's existing `received_attributes` JSON.
- History comes from the existing audit trigger, shipment line snapshots and receipts. One helper module reads them, so a serial master table can be added later without changing callers.
- **Mode changes are allowed at any time, including with stock on hand.** Lines with and without serials can sit side by side.

## Capture modes

| Mode | Serials scanned at | Serial on inventory lines | Serial counts | Typical use |
| --- | --- | --- | --- | --- |
| `NONE` | Never | Never | No | Most products |
| `IN` | Receipt | Never | No | Supplier and warranty claims |
| `OUT` | Pack | Pack to shipment | No | Record which serial went to which customer |
| `IN_OUT` | Receipt, pack and any write-off or found stock | Pack to shipment | No | Know which serials are in the warehouse, but not where |
| `FULL` | Receipt, then every pick, pack and count | Receipt to shipment | Yes | High-value stock tracked unit by unit |

In every mode except `IN`, a serial is on a quantity-1 inventory line before its shipment line is created. So shipping, the audit log and the uniqueness index work the same way for `OUT`, `IN_OUT` and `FULL`. The modes differ only in **when** the serial is put on the line.

`IN_OUT` records serials on everything entering or leaving the warehouse, so the warehouse knows which serials it holds. The one gap is count gains and losses, which don't name serials. See [The serial status helper](#the-serial-status-helper).

`FULL` is the only mode where stock in a location is known serial by serial. Keep it strict: a count by quantity alone can't say which serial is missing.

The UI shows plain labels, such as "Capture on receipt" or "Track every unit in stock".

## Schema changes

All changes are additive. Every new column is nullable or has a default, so existing data is unaffected and the migration needs no backfill.

### Complete migration

```sql
-- 1. Products: capture mode
ALTER TABLE wms.products
    ADD COLUMN serial_capture varchar(10) NOT NULL DEFAULT 'NONE',
    ADD CONSTRAINT ck_products_serial_capture
        CHECK (serial_capture IN ('NONE', 'IN', 'OUT', 'IN_OUT', 'FULL')),
    ADD COLUMN serial_capture_changed_at timestamptz,  -- set by a trigger on every mode change
    ADD COLUMN serial_clear_requested_at timestamptz;  -- set by that trigger on leaving FULL, reset by the sweep job

-- 2. Inventory: the serial on a line
ALTER TABLE wms.inventory
    ADD COLUMN serial_number text,
    ADD CONSTRAINT ck_inventory_serial_number
        CHECK (serial_number IS NULL OR (length(btrim(serial_number)) BETWEEN 1 AND 50)),
    ADD CONSTRAINT ck_inventory_serial_quantity
        CHECK (serial_number IS NULL OR quantity BETWEEN 0 AND 1),
    ADD CONSTRAINT ck_inventory_serial_number_ascii
        CHECK (serial_number IS NULL OR serial_number ~ '^[\x20-\x7e]+$');

CREATE UNIQUE INDEX uq_inventory_product_serial
    ON wms.inventory (product_id, upper(serial_number))
    WHERE serial_number IS NOT NULL;

-- 3. Audit log: searchable serial, set by the audit trigger functions
--    (public.inventory_insert_log / _update_log / _delete_log) to
--    COALESCE(NEW.serial_number, OLD.serial_number) of the inventory row
ALTER TABLE wms.inventory_transaction_log
    ADD COLUMN serial_number text;

CREATE INDEX ix_inventory_transaction_log_serial_number
    ON wms.inventory_transaction_log (COALESCE(to_product_id, from_product_id), upper(serial_number))
    WHERE serial_number IS NOT NULL;

-- 4. Outbound shipment lines: serial dispatched, copied like the other snapshots
ALTER TABLE wms.outbound_shipment_lines
    ADD COLUMN serial_number_snapshot text,
    ADD CONSTRAINT ck_outbound_shipment_lines_serial_ascii
        CHECK (serial_number_snapshot IS NULL OR serial_number_snapshot ~ '^[\x20-\x7e]+$');

CREATE INDEX ix_outbound_shipment_lines_serial_number_snapshot
    ON wms.outbound_shipment_lines (product_id_snapshot, upper(serial_number_snapshot))
    WHERE serial_number_snapshot IS NOT NULL;

-- 5. Count results: serial counted
ALTER TABLE wms.count_results
    ADD COLUMN serial_number text;

-- 6. Receipts: index the reserved serial key in received_attributes
CREATE INDEX ix_inbound_receipts_serial_keys
    ON wms.inbound_receipts USING gin ((received_attributes -> 'serial_keys'))
    WHERE received_attributes ? 'serial_keys';
```
Changes should be applied in Alembic however and models.py updated, so the above is just indicative of what the changes are required.

### Deploying the migration

Migration `20261108_120001` is built to run while the warehouse is live, without a maintenance window. The migration policy still requires an explicit review before a release skips maintenance mode. Take the usual verified backup first, run `alembic upgrade head`, then start the serial-capable application version. Don't start it before the migration finishes: the serial uniqueness index is only enforced once it's built.

- **Forward behaviour.** Additive only. Every `ADD COLUMN` is catalogue-only on PostgreSQL 11+ (nullable without a default, or the constant default `serial_capture DEFAULT 'NONE' NOT NULL`), so no table is rewritten. The audit log column is a plain `text` column that the audit trigger functions fill, so the existing log is never rewritten. The shipment-line integration event gains the additive `serial_number_snapshot` field.
- **Backfill.** None. Serials didn't exist before this migration, so every existing audit, stock, shipment-line and count row is correctly NULL.
- **Steps, locks and duration.** Each step is its own short transaction:

  | Step | Lock | Duration |
  | --- | --- | --- |
  | Add columns, `CHECK ... NOT VALID`, install the products triggers, replace the audit functions (with the log column, in one transaction) and the shipment-line outbox trigger. One table per transaction. | ACCESS EXCLUSIVE on that table | Milliseconds each |
  | `VALIDATE CONSTRAINT` for each check | SHARE UPDATE EXCLUSIVE: reads and writes continue | One scan of the table, typically under a second |
  | `CREATE INDEX CONCURRENTLY` for the four serial indexes, `ix_wms_inventory_location_id` and `ix_wms_allocations_inventory_id` | SHARE UPDATE EXCLUSIVE: reads and writes continue | The audit log index is longest, roughly a second per million log rows. Each build also waits for transactions already open on its table |

  On a test copy with 4 million audit rows and writers running throughout, the whole migration took 5 to 10 seconds and no writer waited more than 130 ms. The old generated-column version held ACCESS EXCLUSIVE on `inventory` and the audit log for 38 seconds, and deadlocked with writers that insert stock.
- **Lock timeouts.** The brief exclusive-lock steps run with `SET LOCAL lock_timeout = '2s'`. Behind a long transaction a step gives up, rolls back, and retries with back-off, up to 10 attempts (about two minutes). So writers wait at most about 2 seconds behind a waiting step, instead of queueing behind it indefinitely. If every attempt fails, the migration stops. Find the long transaction in `pg_stat_activity`, let it finish or end it, and re-run.
- **Interrupted run.** Finished steps stay committed and `alembic_version` stays at the previous revision. Every step is idempotent, so re-running `alembic upgrade head` completes the rest. An interrupted concurrent build leaves an INVALID index, which the re-run drops concurrently and rebuilds. An advisory lock stops two runs overlapping. Objects left by an earlier draft of this revision are reconciled rather than skipped by `IF NOT EXISTS`. A generated audit `serial_number` becomes a plain column (`DROP EXPRESSION`, PostgreSQL 13+). Checks and indexes whose definition differs are replaced. A column of any other shape stops the run with an error. The partly applied state is safe for the running application, because it only adds unused columns, checks and triggers.
- **Recovery.** `downgrade()` reverses everything online (indexes dropped concurrently, previous audit functions and outbox trigger restored) but refuses once any serial data exists. Production rollback uses the previous application version and the verified pre-upgrade backup.

### What each change is for

| Table | Change | Purpose |
| --- | --- | --- |
| `products` | `serial_capture` | The product's mode. |
| `products` | `serial_capture_changed_at` | When the mode last changed. A trigger sets it for every writer. |
| `products` | `serial_clear_requested_at` | Set by the same trigger when the mode leaves `FULL`. The serial sweep job clears that product's loose serials, then resets it. |
| `inventory` | `ix_wms_inventory_location_id` | Not serial-specific. Stock is locked by location several times per pick and count, and the column had no index. |
| `allocations` | `ix_wms_allocations_inventory_id` | Not serial-specific. Every inventory delete's foreign-key check looks up allocations by `inventory_id`, and only a partial index for `ALLOCATED` rows existed. Merging 4,791 lines went from 5.9 to 1.2 seconds. |
| `inventory` | `serial_number` | The serial on a quantity-1 line. Null on all other lines. |
| `inventory` | `ck_inventory_serial_quantity` | A serial line holds 0 or 1 units. 0 is allowed because the engine can hold an empty line briefly before deleting it, and check constraints can't be deferred. A serial line can never be negative. It only applies to lines that have a serial, so switching a product to any mode never affects its existing stock. |
| `inventory` | `uq_inventory_product_serial` | A serial can be on hand only once per product, ignoring case. It also stops one serial being packed into two cartons. |
| `inventory_transaction_log` | `serial_number` | Makes the audit log searchable by serial. The audit trigger functions set it from the inventory row: the new serial, or the old one when the change clears or deletes it. |
| `outbound_shipment_lines` | `serial_number_snapshot` | The serial shipped. Matches `lot_code_snapshot`, `expiry_date_snapshot` and `condition_code_snapshot`. One per line, because each serial has its own line and allocation. |
| `count_results` | `serial_number` | Which serial was found or missing in a `FULL` count. |
| `inbound_receipts` | Index only | Fast lookup of the serials received. |

### Reserved keys in `inbound_receipts.received_attributes`

`received_attributes` is the receipt's own record of what was received. It already holds keys such as `purchase_order_id` and `expected`, and isn't copied to lot attributes. Serial receipts add two keys:

```json
{
  "serial_numbers": ["SN0001", "sn0002"],
  "serial_keys": ["SN0001", "SN0002"]
}
```

- `serial_numbers`: as scanned. Used for display and messages to partners.
- `serial_keys`: upper-cased. Used for matching. A GIN index on a JSON array can't ignore case, so the matching form is stored too.

These are written for `IN`, `IN_OUT` and `FULL` receipts. `FULL` writes them as well as creating serial lines, so a later switch from `FULL` to `IN_OUT` keeps an accurate list of serials received.

Expected serials from an ASN use the same `serial_numbers` key in the existing `inbound_shipment_lines.expected_attributes`.

### Tables that don't change

| Table | Why |
| --- | --- |
| `allocations`, `task_detail` | They already point at one inventory line, so they become serial-precise automatically. |
| `inventory_lots` | Serials sit below lots. A serial line can still carry a `lot_id`. |
| `containers` | `packing_close` already stores the carton close request, so the serials in it are part of the existing replay check. |
| `count_submissions` | The `result` JSON already holds the submitted lines. |
| `inbound_shipment_lines` | Expected serials go in `expected_attributes`. |

## Business logic

### The line decides; the mode only asks for scans

Two separate inputs drive the logic, and they must not be confused:

- **The line's `serial_number`** decides how that line is handled. A line with a serial never merges or splits, is counted by serial, is removed only by naming its serial, and copies its serial to the shipment line. This holds whatever the product's mode is now.
- **The product's `serial_capture`** only decides whether a process must **ask for serials** for units that don't have one yet: at receipt, pick, carton close, write-off, found stock and count. It also decides whether an unpick clears serials and whether the `IN_OUT` status check runs.

Code must never infer a line's handling from the product's mode. A `FULL` product can have lines without serials, from before the switch. A `NONE` product can have serial lines in a packed carton, from before a switch away from `OUT`. Both are normal and must work.

This is what makes mode changes safe. Switching a mode on doesn't touch existing lines: they have no serial, so the quantity check and unique index don't apply to them, and they're handled as ordinary stock until a process stamps a serial on a unit.

### Serials by mode and process

This table is the reference for what each process requires. The sections after it give the details.

| Process | `NONE` | `IN` | `OUT` | `IN_OUT` | `FULL` |
| --- | --- | --- | --- | --- | --- |
| Receipt | — | Scan one per unit; save on receipt | — | Scan one per unit; save on receipt | Scan one per unit; save on receipt; one line per serial |
| Putaway and moves | — | — | — | — | No scan; lines move whole |
| Pick | — | — | — | — | Scan; may swap to another unit |
| Carton close | — | — | Scan one per unit | Scan one per unit; check status | Rescan optional; scan any unit without a serial |
| Unpick: stock leaves its carton or loses its allocation | — | — | Serials cleared | Serials cleared | Serials kept |
| Shipment | — | — | Serial copied | Serial copied | Serial copied |
| Write-off | — | — | — | Scan one per unit | Scan one per unit |
| Found stock | — | — | — | Scan one per unit | Scan one per unit |
| Condition change | — | — | — | — | No scan |
| Count | Quantity | Quantity | Quantity | Quantity | Serial |
| Production consumption | — | — | — | Scan one per unit | Scan one per unit |

"—" means no change from today. The table covers units **without** a serial. Lines that already have a serial follow the line's rules in every mode (see [The line decides](#the-line-decides-the-mode-only-asks-for-scans)).

### Serial normalisation

Every serial passes through one function, whatever its source: handset, API, import or count.

1. **Parse GS1 barcodes.** If the scan is a GS1-128 label or a GS1 DataMatrix, take application identifier `(21)` as the serial. If `(01)` is present and the product has active barcodes, check the GTIN against them and reject a mismatch. A product with no barcodes skips the check.
2. **Clean.** Trim whitespace and remove control characters, including the GS1 group separator.
3. **Keep the case.** Store the serial exactly as scanned. GS1 allows lower-case letters, and serials are sent back to clients and partners exactly as encoded.
4. **Check the length.** Reject serials over 50 characters. A long value is usually a whole barcode that wasn't parsed.
5. **Check the characters.** Accept printable ASCII only. GS1 serials are an ASCII subset, and ASCII makes upper-casing the same in the application and the database. A check constraint enforces it on the stored serial.
6. **Make the key.** The matching key is the upper-cased serial. All comparisons and uniqueness checks use the key, so "ab1" and "AB1" are the same serial.

Within one request, duplicate keys are rejected.

### Receiving

`receive()` and its callers gain `serial_numbers: list[str]`.

For `IN`, `IN_OUT` and `FULL` products:

1. Require exactly one serial per unit received.
2. Normalise each serial.
3. If the ASN line's `expected_attributes` lists serials, compare them with what was scanned. An unexpected serial blocks or warns, depending on a client setting. Record any override in the receipt's existing `overridden` flag.
4. Look up each serial with the [serial status helper](#the-serial-status-helper). Reject any that are `ON_HAND`. Warn on `IN_WAREHOUSE`: the serial is already recorded as received and hasn't left.
5. Write `serial_numbers` and `serial_keys` to `received_attributes`.
6. Include the serials in the `receipt_requests` payload hash, so a retry with different serials isn't treated as the same request.

Then, for `FULL` only: create one inventory line per serial, all with the same `receipt_id`, lot, expiry and condition. For `IN` and `IN_OUT`, create inventory as normal. A configured inspection starts once per line.

### Merges and splits

Lines with a serial never merge and never split.

- **Merging.** Skip serial lines in `merge_inventory_records`. Add `serial_number` to every grouping key as well, so no other path combines them. That includes `_inventory_adjustment_group_key`, `_count_key` in the counts service, and similar keys in production, inspection and the page-system helpers. Searching for `lot_id` finds them. If a path is missed, the quantity check rejects the merged line.
- **Splitting.** `_create_split_from_row` copies every column, so splitting a serial line would duplicate the serial. Refuse to split a line with a serial. A move of a quantity-1 line always moves the whole line, which the engine already handles by moving the line itself rather than splitting.

Lines without a serial merge and split as today, including for `FULL` products that still hold stock without serials.

### Stamping a serial

Several processes need to put a serial on one unit of a line that has none: packing, write-offs, found stock and converting `FULL` stock. They all use one engine function:

1. Split one unit from the source line onto a new line.
2. Set `serial_number` on the new line before it's saved.
3. Carry on with the operation on that new line.

The unique index rejects a serial already on hand. The audit trigger records the new line with its serial, so every stamp appears in the serial's history.

Writers of the same serial take turns. Receipts, write-offs, found stock, stamps, carton closes and serial counts hash each serial into one of 16 buckets per product and take one transaction-scoped advisory lock per bucket, in sorted order, so a transaction holds at most 16 such locks per product. These locks come before any stock, allocation or location lock in every process.

### Putaway, moves and condition changes

No change and no scans. `FULL` lines move whole, so a container or full-bin move carries every serial without scanning, the same as SAP EWM's bin-level mode.

### Allocation and picking

The allocator doesn't change. For `FULL` stock, allocating 5 units creates allocations against 5 lines, as it already does when stock spans several lines.

For `FULL` products, the handset pick step asks for the serial:

- **Matches the allocated line:** confirm as today.
- **A different serial line that's equivalent stock in the same location:** swap the allocation to the scanned line, then confirm. This uses the general [pick inventory swap](pick-inventory-swap.md) with `picked_serial`. For `FULL` products, swapping onto an unallocated serial is always allowed, because pickers take the unit at the front of the bin. Exchanging with another order's serial needs the install's `allow_inventory_swap` setting.
- **The allocated line has no serial** (stock from before the switch to `FULL`): stamp the scanned serial onto one unit, then confirm.
- **Anything else:** reject.

Other modes pick as today. Serial lines in other modes are only ever in packed cartons, which aren't picked.

As built (`Web/engine/tasks/serial_pick.py`):

- Pick requests take `picked_serials`, one per unit picked (`picked_serial` is the one-unit form). Each unit gets its own quantity-1 allocation on the line that holds it, then moves, all in one transaction. A multi-unit pick of stock without serials can mix swaps and stamps.
- Stamping a unit at pick moves it onto a new line at the destination carrying the serial, so the audit log records it arriving with its serial.
- A `FULL` pick of a **serial line** must scan its serial; naming the line with `picked_inventory_id` doesn't count, because the serial is what the picker has in hand. A pick of `FULL` stock **without** a serial may still be confirmed by quantity; the unit gets its serial at carton close or count.
- In a batch, a scanned serial that is a detail's own allocated line goes to that detail; the rest fill the remaining units in order. Every unit must still match the batch's stock group.
- A short pick may name serials for the units picked, but only to confirm or stamp; it never swaps.
- Serials named for a product that isn't `FULL` may only confirm the allocated serial line.
- Serial locks are taken before the commitment, detail, allocation and stock locks, including in the API views that lock before calling the engine.

### Carton close

`close_carton` in `Web/engine/packing.py` already calls `move_allocated` once per allocation. Each move in the request gains `serial_numbers`.

Serials are required for `OUT`, `IN_OUT` and `FULL` units that don't already have a serial:

1. Require one serial per unit without a serial, and normalise them.
2. For `IN_OUT`, look up each serial with the status helper:
   - `IN_WAREHOUSE`: accept.
   - `UNKNOWN`, `SHIPPED` or `REMOVED`: block. A supervisor can override; the override is saved in the close request.
   - While the product has more units on hand than serials whose status is `IN_WAREHOUSE` or `ON_HAND`, warn instead of blocking. Some unit on hand has no recorded serial, such as stock from before the switch or a count gain. Only serial events since `serial_capture_changed_at` count, because serials recorded under another mode, such as `IN`, never record leaving. If unnamed count losses leave more known serials than units, the check blocks and a supervisor can override.
3. Call `move_allocated` once per serial with quantity 1. It already splits the allocation and the line when moving part of an allocation. Set `serial_number` on each new line in the carton.

For `FULL` lines that already have serials, a rescan against the carton contents is optional. Mismatches use the existing packing recovery flow.

The serial requirement is checked here, at carton close, using the product's mode at that moment. Registering the carton to a shipment doesn't re-check it. That way a mode change can't strand cartons that were packed correctly under the old mode.

### Unpicking

There's no separate unpack operation. Stock leaves a packed carton by being moved out of the container, or stops being outbound stock when its allocation is released or cancelled. Both count as an unpick.

For products that aren't `FULL`, a serial stamped at carton close is only valid while the line is in its packed carton and still allocated. Clear `serial_number` on the line when either stops being true:

- **Moved out of the carton:** any move whose destination container isn't the packed carton the line is in. Moving the whole carton, for example to a dispatch lane, keeps the line in the carton, so its serial stays.
- **Allocation released or cancelled:** `deallocate_allocation`, `deallocate_container_allocations` and any wave or order cancellation that releases the allocation.

Put the check in one helper in the serial module and call it from the move and deallocation functions, rather than in each caller. Once cleared, the lines merge with ordinary stock. The audit log keeps the serial in the history, and the status helper shows it as `IN_WAREHOUSE`.

`FULL` lines keep their serials on unpick.

### Shipment

`add_lines_from_containers` sets `serial_number_snapshot = row.serial_number` beside the other snapshots, in every mode. Shipping deletes the inventory line as today, and the audit log records the delete, tagged `SHIPMENT`.

### Adjustments

**Write-offs** (negative adjustments that remove stock) for `IN_OUT` and `FULL` products:

- Require one serial per unit removed.
- `FULL`: remove the lines with those serials. A bare quantity is rejected.
- `IN_OUT`: stamp each serial onto one unit of the stock being removed, then remove those lines. The audit log records each removal with its serial and change type `ADJUSTMENT`.

**Found stock** (positive adjustments) for `IN_OUT` and `FULL` products:

- Require one serial per unit added.
- `FULL`: create one line per serial.
- `IN_OUT`: create the stock, stamping each unit with its serial, then clear the serials so the stock merges normally. The audit log has recorded each unit arriving with its serial.

**Bare quantity adjustments** never take stock from serial lines, in any mode. When an adjustment, reconciliation or count posting selects stock by quantity, it skips lines with a serial. Removing a serial line always requires naming its serial.

**Suspense moves**, where a negative adjustment moves stock to the suspense location, are moves and don't need serials.

**Suspense write-offs** don't need serials either, because the stock reached suspense through count losses or suspense moves that don't name serials. Serials are used if supplied. Like `IN_OUT` count variances, unnamed write-offs are reported (`unnamed_serial_quantity`), so a supervisor can record serials if they're known.

**Reconciliation** paths that would make a `FULL` line negative are rejected. Shortfalls of `FULL` stock go through a count, so missing serials are named. As built: a bare-quantity `SUSPEND` increase of a `FULL` product that suspense can't cover (which would drive suspense negative) is rejected, except when a count posts the quantity part of a serial count. A `FULL` write-off that names a serial no line holds stamps it onto stock without a serial first, as for `IN_OUT`.

`NONE`, `IN` and `OUT` products adjust as today.

### Counting

A count splits each product's expected stock in the location into two parts, following [the line decides](#the-line-decides-the-mode-only-asks-for-scans):

- **Serial lines**, counted by serial.
- **Lines without a serial**, counted by quantity, as today.

`_count_key` includes `serial_number`, so each serial line is its own expected entry with quantity 1. The lines without a serial group as they do today.

A count submission that names no serials for a product compares all of that product's lines by quantity, serial lines included, so a correct quantity count of a packed carton matches as before. Posting its variance never adjusts a serial line: it uses lines without a serial, and if the shortfall is more than they hold, the count is rejected and must be done by serial.

**Which products ask for serials.** The handset asks for serials when the product is `FULL`, or when any expected line for the product in the location has a serial. Otherwise it asks for a quantity only, as today. So a `NONE` product with serial lines left in a packed carton is still counted correctly.

**When serials are asked for**, the operator scans each serial and can also enter a quantity of units that have no serial label. Then:

1. Each scanned serial is matched to an expected serial line in the location. Matches have variance 0.
2. An unmatched scan is resolved in this order:
   1. If the product is `FULL` and the location holds lines without a serial, from before the switch to `FULL`, stamp the serial onto one of those units. Variance 0 for that unit.
   2. If the serial is on hand elsewhere, it's misplaced. Move its line to the counted location. Variance 0 here.
   3. Otherwise it's found stock. Create a serial line with variance +1.
3. Expected serial lines not scanned are missing, with variance −1. If the count posts, they're removed as a write-off.
4. Lines without a serial, less any units stamped in step 2.1, are compared with the entered quantity of unlabelled units. The difference is a quantity variance, posted as today. It never takes stock from serial lines.

Example: a product has just been switched to `FULL`, and the location holds 10 units with no serials. The operator scans 8 serials and enters 1 unlabelled unit. The 8 serials are stamped onto 8 units. The remaining 2 expected units are compared with the 1 unlabelled unit, giving variance −1.

Each result row in `count_results` carries its `serial_number`, or null for the quantity part.

As built, for `FULL` products:

- **Quantity-only counts are rejected.** A line without a serial counts units with no serial label, and is accepted when the submission scans serials for that product or the line says `unlabelled: true`. A count of 0 needs no serials. Otherwise an unlabelled unit could hide a missing serial.
- `FULL` products are always counted by serial, even when the submission names none for them; other products keep the quantity fold above.
- Each serial result carries `serial_resolution`: `MATCHED`, `STAMPED`, `MISPLACED` (with `from_location_id`), `FOUND` or `MISSING`. A misplaced serial is reported with expected 1, counted 1, variance 0.
- Stamps take only unallocated units, choosing a line that fits the scan's container, lot, expiry, condition and receipt when the scan gives them. A matched serial in another container of the same location is matched; it isn't moved.
- Check counts write nothing. A misplaced serial in a check count raises the follow-up committing count, like a variance.
- Committing counts post stamps, then misplaced moves, then found and missing serials as `DIRECT` adjustments (found stock and write-offs with change type `ADJUSTMENT`), then the quantity variance as today. A misplaced serial that is allocated or in a packed carton rejects the posting.
- The **serialisation count** is a committing count of the location: scanning every unit stamps the stock from before the switch.

Products that aren't `FULL` keep the earlier rules: a scan must match an expected serial line, and a missing one moves to suspense by naming it.

**`IN_OUT` count variances** don't name serials, so the status helper can't see them. Report them, so a supervisor can record a write-off or found stock with serials if they're known.

### Production

Consuming `IN_OUT` or `FULL` components needs one serial per unit, using the same rules as write-offs. Producing `IN`, `IN_OUT` or `FULL` finished goods follows the receiving rules.

As built, a completion takes `serial_numbers` for the finished goods and `component_serials` (`{product_id: [serials]}`) for components. Named serial lines must be unallocated eligible stock at the kitting location; serials that no line holds are stamped onto stock without a serial, then consumed.

Which component serial went into which finished serial isn't recorded in this version. If that becomes a requirement, record it in the completion's existing data first.

### Returns

Returned units are received with their serial. The status helper shows whether the serial shipped from this warehouse and on which order. Whether a match is required is a client setting.

### The serial status helper

All serial lookups go through one module, `Web/engine/inventory/serials.py`. Nothing else reads serial history directly. This is what lets a serial master table be added later without changing callers.

`serial_status(product_id, serial)` returns the serial's status, the record that decided it and when it happened.

1. If an inventory line has the serial key, the status is **`ON_HAND`**, with its location and container.
2. Otherwise, take the latest of these events for the serial key:

   | Event | Source | Resulting status |
   | --- | --- | --- |
   | Received | `inbound_receipts.received_attributes -> 'serial_keys'`, at `received_date` | `IN_WAREHOUSE` |
   | Arrived on stock, such as found stock, a stamp or a pack | Audit log row with the serial and `quantity_change > 0`, at `changed_at` | `IN_WAREHOUSE` |
   | Shipped | `outbound_shipment_lines.serial_number_snapshot` with `shipped_at` set | `SHIPPED`, with the order |
   | Removed | Audit log row with the serial, `quantity_change < 0` and a change type other than `SHIPMENT` | `REMOVED` |

3. If there are no events, the status is **`UNKNOWN`**.

Using the latest event means a returned serial counts as in the warehouse again after its return receipt. An unpick shows as `IN_WAREHOUSE`, because its latest event is the pack.

Each lookup uses the indexes on all four tables, so checking one serial is fast. Bulk reports across many serials should be tested on production-sized data. If they're slow, add the serial master table (see [Later: serial master table](#later-serial-master-table)).

Other functions in the module: `normalise_serial`, `serial_key` and `stamp_serial`.

## Mode changes

The mode can change at any time, including with stock on hand. Each process reads the product's mode when it runs, and lines with and without serials can coexist.

| Change | Effect on existing stock |
| --- | --- |
| Among `NONE`, `IN`, `OUT` and `IN_OUT` | None. Packed cartons keep their serials and ship with them. |
| Into `IN_OUT` | The carton close check warns instead of blocking while units without a recorded serial are on hand. It starts blocking automatically once every unit on hand has a known serial. |
| Into `FULL` | Existing lines stay without serials. Each unit gets its serial at its next pick, carton close or count. An optional serialisation count converts a whole location at once. The product screen shows how many units still have no serial. |
| Out of `FULL` | A background job clears `serial_number` on lines that aren't in packed cartons (containers with `packing_close` set), in batches, then merges those lines. Packed cartons keep their serials. Receipts still hold the serials received, so a switch to `IN_OUT` keeps an accurate list. |

As built, the mode change itself only stamps the product: the `stamp_serial_capture_change` trigger sets `serial_capture_changed_at` and, when the mode leaves `FULL`, `serial_clear_requested_at`. This covers every writer (API, page-system SQL, imports), and the switch takes milliseconds whatever the stock. An earlier `clear_serials_leaving_full` trigger cleared the lines inside the switch's own transaction. For a product with 205,000 serial lines that took 34 seconds and held the product row the whole time, so it was replaced.

The clearing is the scheduled job **Clear Serials After Leaving FULL** (`Scheduler/tasks/clear_serials_leaving_full_task.py`, logic in `Web/engine/inventory/serial_mode_sweep.py`). It runs every 30 seconds, and a supervisor can run it at once from the scheduler (`POST /jobs/{id}/run`). For each product with `serial_clear_requested_at` set and not back in `FULL`, it walks the product's serial lines in the order of `uq_inventory_product_serial`, 250 per transaction (the `batch_size` setting). Each batch takes the product's 16 serial bucket locks, then the product's mode (`FOR SHARE`), then the stock rows, the same order as serial writers. So it never races a writer of that product, and blocks one only for the length of a batch. A line is kept when its container or any ancestor has `packing_close`. The job then merges the affected locations, one transaction per location (the `merge_locations` setting; when off, cleared lines merge at their location's next merge), and resets `serial_clear_requested_at` if no newer switch has set it again. If the product goes back to `FULL` before the job reaches it, the job stops and leaves its lines alone. Each batch commits on its own, so a run that stops part-way loses nothing and the next run carries on. Until the job reaches a line, the line behaves as a serial line, because the line decides, not the mode. The product screen count is `GET /api/serials/{product_id}` (`units_without_serial`).

Measured on a test copy (205,000 `FULL` lines of one product across 2,000 locations, with writers of that product running throughout): the switch took 0.06 seconds, against 66 seconds with the old trigger, during which that product's serial writers waited the whole time. Clearing took about 2 minutes in 821 batches of 250. The longest batch took 0.9 seconds, and serial writers of the product waited 0.3 seconds at the 99th percentile. With merging on, merging the 2,000 locations took another 31 minutes. Each `merge_inventory_records` call locks every row in its location, and writers of the product saw waits of up to 5.5 seconds. Merge cost per location is the thing to improve before switching very large products out of `FULL`.

Writers that create or stamp serial lines because the product is `FULL` (receipts, production output, found stock and write-offs, pick stamps and swaps, count stamps and found serials) read the mode with `lock_product_serial_mode`: `SELECT … FOR SHARE` on the product row, after their serial locks and before any stock lock, held until commit. A mode change waits for writers in flight. The switch is now a one-row update, so this costs little and is kept. The sweep, which always runs after the switch commits, then sees and clears what those writers committed. Writers that start later see the new mode. A writer that acted on a mode read before its lock is rejected if the locked mode differs, and can retry. The lock order is serial buckets, then the product row, then stock rows. The sweep follows the same order, so it can't form a cycle with a writer.

This is deliberately more flexible than SAP EWM, Dynamics 365 and Oracle, which block or warn on these changes once stock exists.

## API and integration

- Inventory schemas in `Web/api/schemas.py` expose `serial_number`.
- Product schemas expose `serial_capture`.
- Receipt, adjustment, carton close and count endpoints accept `serial_numbers` (counts: `serial_number` per line, plus `unlabelled`). Pick step and batch endpoints accept `picked_serial` / `picked_serials`; work-order completions accept `serial_numbers` and `component_serials`.
- Unique-serial and lock-contention failures on these paths answer 409.
- Serial rejections keep their message and add `errors.serial_numbers`: one `{index, serial, message}` entry per rejected serial (`index` and `serial` are null when the problem is the request as a whole). Carton close entries also carry `allocation_id` and `move_index`. The `IN_OUT` carton-close block carries `code: "SERIAL_OVERRIDE_REQUIRED"` and `status`.
- Locations from `GET /api/locations` and `GET /api/locations/{id}` carry `is_suspense`.
- Outbound shipment confirmations and events include `serial_number_snapshot`, as scanned.
- New endpoint: `GET /api/serials/{product_id}/{serial}` returns the result of `serial_status`, plus the audit history.

## Performance

| Area | Risk | Mitigation |
| --- | --- | --- |
| Inventory row count | `FULL` stock has one line per unit. `OUT` and `IN_OUT` only add lines in packed cartons. | Test with realistic `FULL` volumes before rollout. |
| Wave selection and allocation | The work in `wave-selection-performance.md` assumes few lines per product and location. | Total quantities per product and location before working line by line. |
| Inventory screens | Long lists of quantity-1 lines. | Group serial lines by product, location and container by default, with a drill-down. |
| Container moves and carton close | Touch every line. | Test with a pallet of several hundred serials. |
| Audit log | One row per serial per movement. | The serial index is partial, so it only covers serial rows. |

## How other systems do it

The modes follow how the main ERP and WMS products split serial tracking. Körber and Manhattan don't publish their serial documentation, so they aren't included.

| System | Options | Closest mode here |
| --- | --- | --- |
| SAP EWM | Set per product and warehouse. **A**: serials on inbound and outbound documents only, with no record of where the unit is. **B**: serials required on every goods receipt and issue, known at warehouse level. **C**: tracked at bin level; every movement needs serials. | A → `IN` or `OUT`; B → `IN_OUT`; C → `FULL` |
| Dynamics 365 SCM | Serial is an inventory dimension on stock. "Active in sales process" records serials on outbound only, at picking or packing. "Blank receipt allowed" and "blank issue allowed" relax enforcement. An optional serial master holds serial details. | Sales process → `OUT`; full → `FULL` |
| Oracle WMS Cloud | Level 0: none. Level 1: serials prompted at packing and tied to inventory from packing. Level 2: end to end. | 1 → `OUT`; 2 → `FULL` |
| Oracle EBS / Fusion | No control; predefined; at receipt; at sales order issue. Serials are held in a separate serial table beside quantity stock. | At issue → `OUT`; at receipt or predefined → `FULL` |
| Extensiv, Hopstack | Serials captured at pack, per item. Hopstack doesn't check them against stock. | `OUT`, without the uniqueness check |

Two designs are common:

- **The serial on the stock record**, as in Dynamics 365. This design takes that approach.
- **A separate serial table beside quantity stock**, as in Oracle and SAP. Every stock movement must also update the serial rows, which is much more work to keep correct.

What this design takes from them:

- **Serials put on stock at pack.** Oracle WMS Cloud's level 1 does the same.
- **Pack as the default outbound capture point.** Oracle, Extensiv and Hopstack capture at pack; Dynamics offers pick or pack.
- **Serials on every removal for the middle mode.** SAP's level B requires them on all goods issues, which keeps its list of serials in the warehouse accurate. `IN_OUT` does the same.
- **Block-or-warn settings.** Like Dynamics' "blank issue allowed".
- **A length limit.** Oracle WMS Cloud caps serials at 25 characters; this design uses 50.
- **Whole moves without scans.** As in SAP's bin-level mode.

What this design does differently: **mode changes are allowed with stock on hand.** The other systems restrict this, which makes master data changes painful.

Sources, checked 8 November 2026: [SAP EWM serial numbers](https://learning.sap.com/courses/processes-in-sap-s-4hana-ewm/employing-serial-numbers), [SAP EWM serial number requirement](https://help.sap.com/saphelp_ewm94/helpdata/en/17/cbcb53ad377114e10000000a174cb4/content.htm), [SAP Community on partial picks](https://answers.sap.com/questions/47302/ewm-rf-serial-number-entry.html), [Dynamics 365 serialized items](https://learn.microsoft.com/en-us/dynamics365/supply-chain/sales-marketing/register-serial-numbers-sales-process), [Dynamics 365 serial capture](https://learn.microsoft.com/en-us/dynamics365/supply-chain/warehousing/serial-number-capturing), [Oracle WMS Cloud serial tracking](https://docs.oracle.com/en/cloud/saas/warehouse-management/25d/owmol/serial-number-tracking.html), [Oracle WMS Cloud tracking levels](https://docs.oracle.com/en/cloud/saas/warehouse-management/22d/owmol/barcode-type-configuration.html), [Oracle EBS serial control](https://docs.oracle.com/cd/E18727_01/doc.121/e13450/T291651T427994.htm), [Extensiv outbound serialization](https://help.extensiv.com/using-outbound-serialization), [Hopstack serial capture at packing](https://help.hopstack.io/home/outbound-serial-capture-during-packing).

## Keeping it contained

Few clients are expected to use serials, so the design keeps the cost low for everyone else:

- **No cost for products that don't use it.** `NONE` products never have serial lines, so every serial branch is skipped. The extra columns are nullable, and the new indexes are partial, so they only hold serial rows.
- **The database enforces the rules that matter.** The quantity check and unique index stop serial lines merging, splitting or duplicating, even if a future code path forgets about serials. Mistakes fail loudly instead of corrupting stock.
- **One module owns serial logic.** Normalisation, stamping and status live in `Web/engine/inventory/serials.py`. Elsewhere, the engine only needs small hooks: skip serial lines when merging, refuse to split them, copy the serial to shipment lines, and ask for serials where the mode requires it.
- **`FULL` is the expensive part, and comes last.** `IN`, `OUT` and `IN_OUT` touch receiving, carton close, adjustments and shipping, but not picking, counting or allocation. `FULL` adds serial scans at pick, serial counts and many more inventory rows. Build it when a client needs it, not before.
- **Tests cover the rules, not every mode in every flow.** Test the line rules (serial lines never merge, split or go negative, and bare quantities never take them) once in the engine. Then test each process with one serial product and one ordinary product.

## Later

### Serial format

Not part of this version. A per-product rule for valid serials, such as a regular expression `^SN[0-9]{10}$`, can be added later as a nullable `products.serial_format` column and one more step in normalisation. It would apply to new scans only.

### Serial master table

Not part of this version. Add it if `IN_OUT` is widely used and bulk serial reports are slow, or if clients need details stored against each serial, such as manufacture date or warranty end.

Sketch:

| Field | Purpose |
| --- | --- |
| `product_id`, `serial_key` | Primary key |
| `serial_number` | As first scanned |
| `status` | `IN_WAREHOUSE`, `ON_HAND`, `SHIPPED` or `REMOVED` |
| `last_event_at` | When the status last changed |
| `receipt_id`, `shipment_line_id` | Latest receipt and shipment |
| `attributes` | Serial details |

It would sit **beside** `inventory.serial_number`, not replace it. Stock identity stays on the inventory line, so moves, merges, allocations and picks don't change. The table would be written only at receipt, pack, shipment, write-off, found stock and unpick. It can be backfilled by running `serial_status` for every known serial. Only `Web/engine/inventory/serials.py` changes to read it.

## Delivery order

1. **Schema migration**, as above.
2. **Serial module:** normalisation, GS1 parsing, `serial_key`, `stamp_serial` and `serial_status`.
3. **Engine guards:** merge skip, grouping keys, split guard. These must be in place before any product uses `OUT`, `IN_OUT` or `FULL`.
4. **`IN`:** receipt capture.
5. **`OUT` and `IN_OUT`:** carton close capture and status check, unpick clearing, the shipment snapshot, `IN_OUT` write-offs and found stock, and the serial lookup endpoint.
6. **`FULL` receiving and adjustments.**
7. **`FULL` picking,** including stamping units without serials. Needs the [pick inventory swap](pick-inventory-swap.md) line swap first; it can ship on its own beforehand.
8. **`FULL` counts,** including the serialisation count.
9. **Mode change handling,** including the bulk clear when leaving `FULL`.
10. **As needed:** packing rescan for `FULL`, return matching rules and production genealogy.

## Decisions

Agreed 8 November 2026:

| Topic | Decision | Reason |
| --- | --- | --- |
| Model | A serial is a quantity-1 inventory line with `serial_number`. No serial table yet. | Allocations, tasks and shipment lines already target one line. Matches Dynamics 365. |
| Modes | `NONE`, `IN`, `OUT`, `IN_OUT`, `FULL`, on `products.serial_capture`. | Covers the same range as SAP EWM, Dynamics 365 and Oracle. `FULL` rather than `STRICT`, because "strict" also describes the block-or-warn settings. |
| Shipment column | `serial_number_snapshot text`, one serial per line. | Shipment lines are copies of inventory lines, and every shipped serial is on its own line. No arrays. |
| Case | Store as scanned; compare by upper-cased key. | GS1 serials can contain lower case and must be sent back unchanged. |
| Uniqueness | Per product, among stock on hand. | Manufacturers reuse serial ranges across models. |
| `IN_OUT` removals | Write-offs and found stock need serials; the carton close check blocks, with a supervisor override. | Follows SAP EWM's warehouse-level mode, so the list of serials in the warehouse stays accurate. |
| Length | 1 to 50 characters. | Catches barcodes that weren't parsed. |
| Serial format | Not in this version. | Can be added later as one column and one normalisation step. |
| Line handling | Decided by the line's `serial_number`, never by the product's mode. The mode only decides when to ask for serials. | Keeps mixed stock safe after a mode change. |
| Mode changes | Allowed at any time, with stock on hand. | Lines with and without serials coexist; avoids painful master data restrictions. |
| History | Derived by one helper from receipts, shipment lines and the audit log. | No new tables. A master table can be added later behind the same helper. |
