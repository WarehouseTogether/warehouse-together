# Movement

A movement changes where stock is. It does not change how much you have. Operatives move stock on the handset for putaway, tidying and consolidation.

Moving stock by hand is different from doing assigned work. Use [replenishment](../../replenishment/README.md) and [picking](../../outbound/picking.md) for tasks the system has created, so that the task and its reservation are completed too.

## Choose the right process

| What you are moving | Handset process | Guide |
| --- | --- | --- |
| A whole container and everything in it | **Inbound → Put Away → Put Away LP** (the entry may show as **Move LP**) | [Move Container](move-container.md) |
| Some or all of the loose stock of one product | **Inbound → Put Away → Move Loose** (the entry may show as **Put Away Loose Stock**) | [Move Loose](move-loose.md) |
| Everything in a location | **Move → Bin to Bin Move** | [Move everything in a location](#move-everything-in-a-location) |

Your menu may use different names or show only some of these. An administrator can change that in **Admin → Handset Apps**.

For stock that has just been received, start with [Putaway](../../putaway/README.md).

## What every move checks

- The destination must exist.
- An OUT lock on the source or an IN lock on the destination stops the move. See [location locks](../holds-and-traceability.md).
- A location can hold only one owner's stock of a product. A move that would mix owners is refused.
- Lot, expiry, receipt, condition and serial number travel with the stock.
- Damaged or blocked stock can be moved. Its condition does not change.

When stock arrives at a location that already holds matching stock, the two lines may be joined into one. The total does not change.

## Move everything in a location

Use **Bin to Bin Move** to empty one location into another, for example before a repair.

1. Open **Move → Bin to Bin Move**.
2. At **Scan FROM Location**, scan the location to empty. The handset tells you if it has no stock.
3. At **Scan TO Location**, scan the destination.
4. Read the confirmation. If some of the stock is allocated, the message says how many units and what will happen to them.
5. Choose **Confirm**, or **Back** to change the destination.
6. Check the result, which shows how many units moved.

An administrator chooses what happens to allocated stock with `allocated_stock_policy`:

| Value | Effect |
| --- | --- |
| `BLOCK` | Refuse the whole move. This is the default. |
| `MOVE` | Move everything. Allocations and their pick work follow the stock. |
| `DEALLOCATE` | Release the allocations, then move everything. |
| `UNALLOCATED_ONLY` | Move only free stock and leave allocated stock behind. |

With `DEALLOCATE`, `committed_stock_policy` decides about stock that is already picked or packed: `BLOCK` refuses the move and `MOVE` takes that stock with its allocation.

For example, a location holds 40 units, 10 of them allocated. With `BLOCK`, nothing moves. With `UNALLOCATED_ONLY`, 30 units move and 10 stay.

## Check a move

1. Use **Other → Inventory → Stock Enquiry** on the handset and scan the destination.
2. On the platform, **Stock → Inventory → Inventory By Location** shows the new location, and **Inventory Transactions** shows the from and to locations.

If the connection fails during a move, check where the system says the stock is before you try again. The move may already be saved.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| The move is blocked because stock is allocated | Ask the supervisor to check the open work. Do not move the goods without the system. |
| The location is locked | Use another destination, or ask Stock Control about the lock. |
| The handset shows less free stock than you can see | Some is allocated or held for a count, or it is recorded in a container. Check **Stock Enquiry**. |
| Goods are already in the wrong place | Move them in the system to where they are, or [count both locations](../counting-and-reconciliation.md) if the quantity is also in doubt. |

## Related guides

- [Putaway](../../putaway/README.md)
- [Configure directed putaway](../../putaway/directed-putaway.md)
- [Exception handling](../../exceptions.md)
