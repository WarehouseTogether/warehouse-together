
# Order management

An outbound order identifies the customer and required ship date. Its order lines identify the product, stock owner, and quantity that must be allocated and picked.

Most operational orders should be supplied through an integration. Orders can also be [imported from a spreadsheet](../../user-guide/import-and-export.md), or entered by hand.

## View and maintain orders

Use **Orders → All Orders** to review orders. The table shows the order ID, customer, creation date, current status, number of lines, and total quantity.

Open an order number to inspect its lines and allocation totals, including after processing has started. Select an order to use:

- **Manage Order Lines** — open the add-line workbench while the order is `NEW`.
- **Edit Order** — change any detail while the order is `NEW`. After that only its delivery details can change, until it ships.
- **Put On Hold** and **Take Off Hold** — pause an order, with a reason.
- **Cancel Order** — see [cancel an order](#cancel-an-order).
- **Delivery Note** — view and print it.
- **Create Order** — enter an order by hand.

The order-line page shows the ordered and allocated quantities and describes each line as unallocated, partially allocated, or fully allocated.

## Create a manual order

From **All Orders**, select **Create Order** and enter:

- A unique order ID.
- An active client.
- The customer name.
- The ship-by date.
- Optionally the customer's reference, delivery name and address, contact details, carrier service and delivery instructions. The country is a two-letter code, such as `GB`.

After the order is created, the platform opens the line workbench. Choose a product, an active owner, and the quantity, then select **Add Line**. The ordered and fulfilment quantities start equal; an accepted short can later reduce the fulfilment target without losing the originally ordered quantity.

The product and owner must belong to the same client as the order, and quantity must be a positive whole number. Warehouse Together rejects the line when either belongs to another client, the owner is inactive, or order processing has already started. Manual lines can only be added while the order is `NEW`.

The manual screens add lines but do not edit or delete an existing one.

## Put an order on hold

A held order takes no new stock, joins no wave and cannot ship. Pick tasks that hold only its stock cannot be started. Picking that has already started will finish. **Take Off Hold** lets it carry on from where it was.

## Cancel an order

**Cancel Order** needs a reason and cannot be undone. Reserved stock goes back on sale and picking that has not started is cancelled.

An order cannot be cancelled while someone is picking it, or once stock has been picked. Put the stock back with the **Unpick Stock** handset process first, then cancel.

## Order status

Order status is derived from the order's allocation, wave, pick, packing, and shipping activity. The normal progression is:

| Status       | Meaning                                                  |
| ------------ | -------------------------------------------------------- |
| `NEW`        | The order exists but has not progressed into allocation. |
| `ALLOCATING` | At least one order line is in the allocation queue.      |
| `ALLOCATED`  | Every order line has enough reserved stock.              |
| `RELEASED`   | The fully allocated order belongs to a released wave.    |
| `PICKING`    | At least one linked pick task is in progress.            |
| `PICKED` | The fulfilment quantity has been picked. |
| `PICKED_WITH_SHORTS` | The reduced fulfilment quantity has been picked and is below the ordered quantity. |
| `PACKING` | Picking is complete and an outbound shipment is open. |
| `SHIPPED` | Every fulfilment quantity has been shipped. |
| `SHIPPED_WITH_SHORTS` | The remaining fulfilment shipped after one or more accepted shortages. |
| `SHORTED` | Every order line was accepted as short, so there is nothing to ship. |
| `CANCELLED` | The order has been cancelled. |

The lifecycle rules are configurable, so a local installation may use a different progression.

## Find allocation problems

Use **Orders → Problem Orders** for waved orders whose quantity is not covered by an active allocation or completed shipment. The page shows the wave, order, ship-by date, covered and short quantities, problem-line count, latest failure time, and a summarized failure reason.

Select a problem order to:

- **View Problem Lines** — compare ordered, covered, short, and available quantities by line.
- **Retry Allocation** — reset failed queue rows, queue any remaining quantity, and optionally run an allocation batch immediately.
- **Allocation Status** — inspect the order's allocation details.
- **Open Wave** — return to the wave-management screen.
- **Remove From Wave** — remove and deallocate the order when the wave has not been released and no pick task exists.

At line level, **Diagnose** provides allocation diagnostics, **Retry Line** re-queues one line, and **View Inventory** opens the inventory view for the product.

Correct the cause before retrying. Common causes include insufficient stock, stock held or locked, the wrong owner, lot or expiry constraints, no stock in an eligible pick location, and allocation-template configuration.

## Monitoring pages

- **Orders → All Orders** — order headers, totals, and lifecycle status.
- **Orders → Allocation Status** — ordered, allocated, and picked quantities by order.
- **Orders → Problem Orders** — waved orders that are still short.
- **Allocation → Unallocated Orders** — all orders whose quantity is not covered by an active allocation or completed shipment, whether waved or not.
- **Allocation → Allocation Queue** — pending, processing, and failed allocation requests, including the processing log.
- **Allocation → Allocations List** — inventory currently reserved against demand.

## Current limitations

- Manual entry is an exception path and does not offer every order field available to integrations.
- The Problem Order line's **Available Stock** total is product-based and is not a promise that the stock has the correct owner, status, lot, expiry, or pick eligibility. Use **Diagnose** and **View Inventory** before deciding that allocation should succeed.
