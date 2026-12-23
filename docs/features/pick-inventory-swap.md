# Pick inventory swap proposal

Designed 8 November 2026. Not implemented.

Let a picker take equivalent stock instead of the exact line or licence plate (LP) the allocation points at. The allocation is moved to the stock actually taken, in the same transaction as the pick.

Use cases:

- **Block stacking.** The allocated pallet is behind others in the lane. The picker takes the front pallet.
- **Mixed or messy bins.** The picker scans whichever LP or carton is reachable.
- **Serial-tracked stock.** The picker takes the unit at the front of the bin and scans its serial (see [serial tracking](serial-tracking-proposal.md)).

No schema changes.

## How it works today

`complete_pick_step` in `Web/engine/tasks/service.py` reads the allocation through `_get_allocation_source` and moves exactly that inventory line with `move_allocated`. If the picker can't find it, the only route is a short pick, and possibly a short reallocation to another location. Neither fits "the right stock is here, just not that pallet".

## The swap

`complete_pick_step` and `complete_pick_steps_batch` gain optional arguments naming the stock actually picked:

- `picked_inventory_id`: a specific inventory line, or
- `picked_container_id`: an LP or carton, or
- `picked_serial`: a serial, for serial-tracked products.

If the stock named is the stock already allocated, the pick goes ahead as today. Otherwise the engine calls a new function, `swap_allocation_source`, then completes the pick against the new source.

### Equivalent stock

The stock picked must match the allocated stock on everything the allocator could have chosen by:

| Field | Rule |
| --- | --- |
| Product, owner | Same |
| Location | Same. Swaps across locations are a short pick plus reallocation, which already exists. |
| Lot, expiry, condition | Same |
| Lot attributes | Same, using the existing `_source_attributes_key` |
| Receipt | Same, if the product is receipt-tracked |
| Location lock | The location isn't locked for picking |

Matching on the same fields means order requirements such as lot or shelf life can't be broken by a swap. Relaxing this, for example allowing a different lot when the order line doesn't ask for one, can be added later as a separate setting.

### Line swap

When `picked_inventory_id` or `picked_serial` names a line:

- The line's unallocated quantity must cover the allocation's quantity.
- Move the allocation's `inventory_id` to the picked line.
- Update the task detail's `from_container_id` to the picked line's container.

### Container swap

When `picked_container_id` names an LP:

- For a **container pick**, every allocation against the original container moves to the picked container. Its contents must match the original allocated contents line for line: same product and the fields above, with enough quantity on each.
- For a **pick from a container**, find a line in the picked container that matches, then do a line swap.

### Exchange with another order

In a block stack, the front pallet is often allocated to a different order. If the picked stock is allocated elsewhere, the two allocations can **exchange** sources when:

- the other allocation is for an order, not replenishment or production,
- it hasn't been picked, and its task detail hasn't started,
- both sources are equivalent by the rules above, and
- the quantities match.

Both allocations and both task details are updated in one transaction. If any condition fails, the swap is rejected and the picker can short pick or pick the original.

### Settings

One setting covers every kind of swap:

| Setting | Where | Default | Effect |
| --- | --- | --- | --- |
| `allow_inventory_swap` | Pick handset install, in the existing `handset_process_installs.settings` JSON | Off | Allows line swaps, container swaps and exchanges with another order's allocation. |

API callers pass the same flag with the pick request.

For serial-tracked (`FULL`) products, a line swap by serial onto **unallocated** stock is always allowed, even with the setting off, because otherwise pickers would have to hunt for one exact unit. Exchanging with another order's serial still needs the setting, because it changes that order's pick.

### Locking and concurrency

- Lock both allocations in id order with `lock_pick_commitments`, then both inventory lines with `FOR UPDATE`, as the pick already does for one.
- Check the locked state again after locking. If anything changed, reject the swap with a "refresh the task" error, as `_get_allocation_source` does today.
- The swap and the pick are one transaction, so a failure leaves the original allocation untouched.

### Audit

Allocations aren't covered by the inventory audit trigger. Record each swap:

- as a note on the task header, using the existing `_append_header_note`, and
- as an integration event, so hosts that care which LP was shipped can see the change.

The inventory audit log already records which line was moved by the pick itself.

### What it doesn't do

- No swaps for replenishment or production allocations in this version.
- No swaps across locations.
- No change to how the allocator chooses stock.
- No change to short picks or short reallocation.

## Delivery

1. `swap_allocation_source` with line swaps, and the `picked_inventory_id` argument.
2. Container swaps and `picked_container_id`.
3. Exchange with another order's allocation.
4. Serial swaps (`picked_serial`), as part of `FULL` serial picking.

Steps 1 to 3 don't depend on serial tracking and can ship on their own.

## Decisions

Agreed 8 November 2026:

| Topic | Decision | Reason |
| --- | --- | --- |
| Scope | Same location only. | Covers block stacking where a lane is one location. Cross-location cases already go through short pick and reallocation. |
| Settings | One setting, `allow_inventory_swap`, for swaps and exchanges. | Sites that allow one want the other; two settings add configuration without a real use case. |
| Equivalence | Same product, owner, location, lot, expiry, condition, lot attributes, and receipt if receipt-tracked. | A swap can never break what the allocator chose by. |
