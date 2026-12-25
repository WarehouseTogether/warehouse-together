# Order management

An outbound order identifies the customer and the date it must ship. Its order lines identify the product, stock owner and quantity to allocate and pick. This guide is for shift managers and customer service leads who maintain orders.

Most orders should arrive through an [integration](../../user-guide/integrations.md). Orders can also be [imported from a spreadsheet](../../user-guide/import-and-export.md) or entered by hand.

## View and maintain orders

Open **Pick → Orders → Orders**. The table shows the order, customer, status, hold, ship-by date, total lines, total units and creation date.

Open an order number to see its lines. Select an order to use:

| Button | What it does |
| --- | --- |
| **Create Order** | Enter an order by hand. |
| **Edit Order** | Change the order before work starts. Afterwards, change only its delivery details. |
| **Manage Order Lines** | Add lines while the order is `NEW`. |
| **Put On Hold** and **Take Off Hold** | Pause an order with a reason, and let it carry on. |
| **Cancel Order** | See [cancel an order](#cancel-an-order). |
| **Delivery Note** | View and print the note. |
| **Import** | Load orders from a file. |

The order-lines page shows these quantities:

| Column | Meaning |
| --- | --- |
| **Ordered** | What the customer asked for. It does not change when a short is accepted. |
| **To Fulfil** | What the warehouse still intends to supply in total. |
| **Accepted Short** | The difference accepted as not being supplied. |
| **Allocated Quantity** | Stock reserved now. |
| **Allocation Status** | Whether the line is unallocated, partly allocated or fully allocated. |

## Create a manual order

You need an active client and owner, and products that belong to that client.

1. On **Orders**, select **Create Order**.
2. Enter the details below and save. The line screen opens.
3. Choose **Product** and **Owner**, enter **Quantity**, and select **Add Line**.
4. Repeat for each line, then check the lines and total units on **Orders**.

| Field | Required | Notes |
| --- | --- | --- |
| **Order Number** | Yes | Must be unique. |
| **Owning Client** | Yes | Must be active. |
| **Customer / Recipient** | Yes | Used as the delivery name when **Deliver to** is blank. |
| **Ship By** | Yes | Shown on the order, problem and wave screens. |
| **Customer's reference** | No | Prints on the delivery note. |
| **Order type** | No | Shown when choosing orders for a wave. |
| **Deliver to**, **Phone**, address fields, **Email** | No | The country is a two-letter code, such as `GB`. |
| **Carrier service** | No | Must be compatible with the shipment that carries the order. |
| **Delivery instructions** | No | Free text for the delivery. |

Quantity must be a positive whole number. The product and owner must belong to the order's client. The line is refused if the owner is inactive or work on the order has started.

The manual screens add lines but do not change or delete one. An integration can change or delete a line while the order is `NEW`. If you entered a wrong line by hand, cancel the order and create it again.

### Example

The customer orders 10 of one product and 6 of another. You create the order, add two lines, and see **Total Lines** 2 and **Total Units** 16. If 2 units of the first product are later accepted as short, that line shows **Ordered** 10, **To Fulfil** 8 and **Accepted Short** 2.

## Change an order

Open **Edit Order**. While the order can still be edited, the button is **Save Order**. Once work has started, only the delivery section can change and the button is **Save Delivery Details**.

Delivery details cannot change after the order is shipped or cancelled. They also cannot change while the order is planned to a shipment. If you see "Take the order off its shipment before changing its delivery details", unassign it first. See [journeys and directed loading](journeys-and-directed-loading.md#assign-work-to-a-shipment).

## Put an order on hold

Select **Put On Hold** and answer **Why is it on hold?**. A held order:

- takes no new stock
- cannot join a wave
- cannot ship.

Released pick tasks that nobody has started, and that hold only this order's stock, go back to `PLANNED`, so pickers cannot take them. Picking that has started carries on, and so does a bulk task shared with other orders.

**Take Off Hold** returns the waiting tasks to `RELEASED`. The order carries on from where it was.

## Cancel an order

Select **Cancel Order** and answer **Why is it cancelled?**. This cannot be undone. The order leaves its waves, reserved stock becomes free, and picking that has not started is cancelled.

| The order cannot be cancelled when | Do this first |
| --- | --- |
| Someone is picking it | Let them finish, or stop the task. |
| Stock has been picked | Return it with [Unpick Stock](picking.md#unpick-stock). |
| Stock is on an open shipment | Take the stock off the shipment, then unpick it. |
| It has shipped | Use a [return](../returns/README.md). |

## Order status

The system works out the status from allocation, wave, pick and shipping activity. You do not set it by hand.

| Status | Meaning |
| --- | --- |
| `NEW` | The order exists but allocation has not started. |
| `ALLOCATING` | At least one line is waiting for stock to be allocated. |
| `ALLOCATED` | Every line has enough reserved stock. |
| `RELEASED` | The allocated order belongs to a released wave. |
| `PICKING` | At least one linked pick task is in progress. |
| `PICKED` | The quantity to fulfil has been picked. |
| `PICKED_WITH_SHORTS` | The reduced quantity has been picked and is below the ordered quantity. |
| `PACKING` | Picking is complete and stock is on an open shipment. Closing a carton does not set this status. |
| `SHIPPED` | Everything to fulfil has shipped. |
| `SHIPPED_WITH_SHORTS` | The rest shipped after one or more accepted shorts. |
| `SHORTED` | Every line was accepted as short, so there is nothing to ship. |
| `CANCELLED` | The order was cancelled. |

An administrator can change these rules in **Admin → Global Settings → Lifecycle**, so your site may differ.

## Find allocation problems

Open **Pick → Orders → Problem Orders**. It lists waved orders with a quantity not covered by a reservation or a completed shipment. It shows the wave, ship-by date, covered and short quantities, problem lines, failure reason and time of the last failure.

1. Select the order and open **View Problem Lines**.
2. Select a line and open **Diagnose**. It shows the fulfilment, allocated, shipped and unallocated quantities, with the latest attempt log.
3. Use **View Inventory** to check where the stock is, or **Out Of Stock Report** to see other demand for it.
4. Correct the cause.
5. Select **Retry Line**, or **Retry Allocation** for the whole order.
6. Check that the short quantity has gone.

The retry form can queue the work again and can also run allocation now. Running it now processes the whole queue, not only your order.

| Common cause | What to do |
| --- | --- |
| Not enough stock | Receive, replenish or count the product. |
| Stock is in a location that cannot be picked from | Move or replenish it to an eligible location. |
| Stock is locked, held or in a blocked condition | See [location locks](../inventory/holds-and-traceability.md) and [stock conditions](../inventory/stock-conditions.md). |
| Wrong owner, or lot and expiry rules exclude it | Correct the order or use other stock. |
| The allocation template finds nothing | Ask an administrator to check the template and its rules. |

If the stock will not arrive in time, [defer the balance](split-orders-across-waves.md) so the rest can go. Before release you can also use **Remove From Wave**. It takes the whole order out of the wave and frees its stock. It is refused once the wave is released or pick tasks exist.

## Monitoring pages

| Page | Shows |
| --- | --- |
| **Pick → Orders → Orders** | Order headers, totals, holds and status |
| **Pick → Orders → Allocation Status** | Ordered, allocated and picked quantities by order |
| **Pick → Orders → Problem Orders** | Waved orders that are still short |
| **Pick → Allocation → Unallocated Orders** | All orders with uncovered quantity, waved or not, with **Queue for Allocation** |
| **Pick → Allocation → Allocation Queue** | Allocation requests and their log |
| **Pick → Allocation → Allocations List** | Stock reserved now |
| **Pick → Allocation → Out Of Stock Products** | Products that open demand is waiting for |

## Current limitations

- The available stock shown on a problem line is a product total. It does not promise that the stock has the right owner, condition, lot, expiry or location. Use **Diagnose** first.
- Manual entry does not offer every order field that an integration can send.
- Lines cannot be changed or deleted on the manual screens.

## Related guides

- [Waves and allocation](waves-and-allocation.md)
- [Split orders across waves](split-orders-across-waves.md)
- [Exceptions](../exceptions.md)
