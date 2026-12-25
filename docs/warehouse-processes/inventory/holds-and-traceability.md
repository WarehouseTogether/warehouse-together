# Location locks and traceability

A location lock stops stock moving into or out of a location while you investigate a problem. Traceability records let you follow stock from its receipt to its shipment. **Stock Control** owns the reason for a lock and its review. Shift Manager and Superuser can also apply and release locks.

## Choose a lock or a condition

| Situation | Use |
| --- | --- |
| The location is unsafe, damaged or being reorganised | A location lock |
| Everything in the location must stay still | A location lock |
| Some units are damaged or waiting for a decision | A [stock condition](stock-conditions.md) on those units |
| The quantity is in doubt | A [count](counting-and-reconciliation.md) |

A lock belongs to the location. If stock leaves before an OUT lock is applied, the lock does not follow it. A condition stays with the stock.

## What each lock does

| Lock | Stops | Still allowed |
| --- | --- | --- |
| **IN lock** | Receiving, moves, putaway and adjustments that add stock | Picking and moving stock out |
| **OUT lock** | Moves out, dispatch, adjustments that remove stock, and allocation to orders | Adding stock |
| Both | All of the above | Looking up stock |

Allocation also depends on the location type, the stock condition and the allocation rules at your site. Test the locks you plan to use for quarantine, returns and damaged stock. A location's name has no effect.

## Hold and release a location

### Apply a lock

1. Locate the stock in **Stock → Inventory → Inventory By Location**. Note the products, containers, allocated quantities and open work.
2. If you need an OUT lock, finish or release open pick and replenishment tasks first. The lock is refused while tasks are open for stock in the location.
3. Open **Stock → Location Locks → Location Lock Status**. Select the location and choose **Lock Location**.
4. Tick **IN lock**, **OUT lock** or both.
5. Choose a **Reason Code** and enter a **Comment**. Add a **Reference** if you have one, such as an incident number.
6. Choose **Apply Location Lock**. The button stays unavailable until you tick a lock.
7. Check the location now shows `LOCKED` with the right IN and OUT movements.

When you apply an OUT lock, stock that is allocated but has no open task is released. The affected orders go back to look for stock elsewhere. Stock that is already picked or packed stays with its order. Tell the shift manager, who can check **Pick → Allocation → Allocation Queue**.

A location can have only one lock at a time. To change a lock from IN to IN and OUT, release it and apply a new one.

### Release a lock

1. Confirm the cause is resolved.
2. Open **Stock → Location Locks → Location Locks** and choose **Open details** for the lock.
3. Check the reason, comment and every location in the lock. One lock can cover several locations when it is applied through the API.
4. Choose **Unlock Location** to free only the selected location, or **Release Location Lock** to free every location in the group.
5. Check the location shows `AVAILABLE` on **Location Lock Status**.

When a lock is lifted, orders waiting for that stock can be allocated again. Releasing a lock does not change the condition of the stock. Damaged stock stays damaged.

### Worked example

Rack location `C04` (an example) has a bent beam. It holds 30 units, 8 of them allocated with no task yet, and 22 free.

1. Stock Control applies an IN and OUT lock with reason `DAMAGE` and a comment.
2. The 8 allocated units are released, and their order lines look for other stock.
3. `C04` still shows 30 on hand. Nothing can be added, moved or allocated.
4. After the repair, Stock Control releases the lock. The 30 units can be allocated again.

If the 8 units had an open pick task, the lock would be refused until the pick was finished or released. To empty the location, move the stock out before you apply the OUT lock.

## Trace a stock layer

A stock layer is stock that shares one product, owner, location, container, receipt, lot, expiry and condition.

### From a receipt to a shipment

1. Open **Inbound → Receiving → Receipts** and find the product, quantity, received date and purchase order line. **Received Attributes** shows the lot, expiry and other details recorded on receipt.
2. Open **Stock → Inventory → Inventory By Location** for the product to find what is left. The stock condition view shows the lot and receipt of each line.
3. Open **Inventory Transactions** and follow the moves, splits and picks. Use the from and to locations and containers. See the limits below for older stock.
4. For stock that has left, compare the order, the final carton contents and the shipment.
5. Add up the figures. Quantity received should equal quantity on hand plus quantity shipped, plus or minus adjustments.

For example, a receipt of 100 units could show 62 on hand, 35 shipped and an adjustment of -3. 62 + 35 + 3 = 100, so every unit is accounted for.

### From a shipment back to a receipt

Start with the order, find the carton that left, then look up that container in **Inventory Transactions**. Follow the entries back to the location, lot and receipt.

### Limits

- **Inventory Transactions** shows only the latest 1,000 changes across the warehouse. The column filters do not reach further back. For older history, an integrator can use `GET /api/inventory/transactions`, which can be filtered by product, owner, location, container, receipt, serial number and date.
- There is no single recall report. Work through the pages above and keep your own record of the result.
- Lot and expiry are only as good as what was captured at receipt. Set the product up to require them.
- For products that need unit-level history, use [serial numbers](serial-numbers.md).

Practise both directions during acceptance testing, with a split container and a repacked carton in the example.

## Damaged or returned stock

1. Separate the goods under your site's policy.
2. Apply a blocking [stock condition](stock-conditions.md) to the affected quantity. Moving stock to a location labelled "damaged" or "returns" does not record a decision or block its use.
3. Lock the location as well if nothing should enter or leave it.
4. Check outstanding allocations with the shift manager.
5. Use [adjustments](adjustments.md) to write off what cannot be sold, and [returns](../returns/README.md) for goods a customer sent back.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| **Cannot apply an OUT lock while open task details exist** | The supervisor completes or releases the picks and replenishments, then you try again. |
| **Location … is already locked** | Check the existing lock. Release it first if it needs to change. |
| A move is refused because the location has a lock | Check the reason on **Location Lock Status**. Use another location or ask Stock Control. |
| The reason is missing from the list | A Superuser links it to `LOCATION_LOCK`. See [reason codes](adjustments.md#reason-codes). |
| Stock is still not allocated after release | Check the stock condition, any quantity held pending a count, and the location type. |

## Related guides

- [Inventory overview](README.md)
- [Inspect stock](../inspections.md)
- [Exception handling](../exceptions.md)
