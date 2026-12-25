# Loading and dispatch

The shipper prepares the containers that will leave, then confirms that the stock has gone. This guide covers a standalone shipment from start to finish.

There are two ways to ship:

| Use | When |
| --- | --- |
| A standalone shipment, on this page | A collection or parcel run where nobody needs to check the loading order |
| A [journey](journeys-and-directed-loading.md) | A vehicle with one or more drops, a confirmed dock, and loading by scan |

**Load & Ship → Outbound Shipping Overview** links to the pages for both.

## Before shipping

- The cartons are closed and at the packing destination.
- Pick tasks for the containers are complete.
- Shorts are settled.
- The order is not on hold.
- The containers are in a location whose type allows shipping.
- The carrier is booked and its paperwork is ready. The carrier and tracking fields are records only. They do not book anything.

## Ship a standalone shipment

You can do every step on the handset. Or use the web pages to create and confirm the shipment, and the handset to scan the containers.

### Step 1: create the shipment

On the web, open **Load & Ship → Shipping → Shipments** and select **Create Shipment**. On the handset, use **Ship → Create Shipment** and enter or scan a reference.

| Field | Notes |
| --- | --- |
| **Reference** | Required. The handset can generate one if your site turns that on. |
| **Type** | **Order**, **Transfer** or **Return**. |
| **Journey**, **Delivery Sequence** | Leave blank for a standalone shipment. |
| **Consignment Reference** | The carrier's or your own consignment number. |
| **Consignee**, **Delivery Address** | Where the goods are going. |
| **Delivery Window Start**, **Delivery Window End** | The agreed delivery time. |
| **Carrier**, **Service** | Must be compatible with the service on the orders. |
| **Tracking Reference** | Can also be added when you ship. |
| **Notes** | Anything the shipper should know. |

### Step 2: add the containers

1. On the handset, open **Ship → Add Containers To Shipment**.
2. Scan or enter the shipment.
3. Scan each container. Its contents are added to the shipment.
4. Select **done** when all are scanned.

This does not move the goods or reduce stock. If the contents of a container change afterwards, scan it to the shipment again.

### Step 3: check it

On **Shipments**, select the shipment and open **View Lines**. Compare the order, product, quantity and container with the real load. Count the containers.

### Step 4: ship it

Do this only when the goods are leaving.

1. On the web, select **Ship Standalone**. On the handset, use **Ship → Ship Shipment**.
2. Check the open containers, lines and quantity.
3. Enter the tracking reference if you have it.
4. Select **Confirm Ship** and confirm again.

The stock leaves the system and the lines close. You cannot undo this. If goods come back, use a [return](../returns/README.md).

### Example

Two cartons for one order hold 7 and 3 units. The figures are examples.

| Step | Open containers | Open quantity | Stock on hand |
| --- | --- | --- | --- |
| Create the shipment | 0 | 0 | 50 |
| Add both cartons | 2 | 10 | 50 |
| Confirm the shipment | 0 | 0 | 40 |

The shipment line quantities add up to 10 and the order becomes `SHIPPED`.

## Shipping rules

| Message or rule | What to do |
| --- | --- |
| A container holds stock not allocated to an order | Take that stock out of the container, or allocate it, before you scan. |
| "Complete the outstanding pick work in these containers before shipping" | Finish the pick task. |
| "Wave stock must be picked before it can be shipped" | Pick it first. Reserved stock on a shelf cannot be shipped. |
| "Order … is on hold and cannot be shipped" | Take the order off hold, or leave its container behind. |
| The location cannot ship | Move the container to a location whose type allows shipping. |
| Stock from different clients | Use one shipment for each client. |
| "Journey-controlled shipments must be loaded through directed loading" | Follow [journeys and directed loading](journeys-and-directed-loading.md). |

## Plan a journey

Create the journey, add a shipment for each drop, and assign the final cartons. [Journeys and directed loading](journeys-and-directed-loading.md#plan-the-journey) has the steps.

## Load on the handset

A journey is loaded with **Directed Loading**, one container scan at a time. See [load on the handset](journeys-and-directed-loading.md#load-on-the-handset). A standalone shipment has no loading step. Adding a container records what will go. It does not prove that the container is on the vehicle.

## Reconcile and dispatch

After shipping, check that:

1. The shipment on **Shipments** is no longer open.
2. **View Lines** shows the shipped time and the right quantity on every line.
3. The order is `SHIPPED`, or `SHIPPED_WITH_SHORTS` if a short was accepted.
4. **Stock → Inventory → Inventory Transactions** shows the issue.
5. Nothing is left at the packing or shipping location that should have gone.
6. Any connected system has the confirmation. See [integration handoffs](../../user-guide/integrations.md).

If an order was split across waves, it stays open until the balance ships. See [split orders across waves](split-orders-across-waves.md).

## Exceptions

| Problem | What to do |
| --- | --- |
| The answer was lost after **Confirm Ship** | Open the shipment and check its status before you do anything else. Confirming the same shipment again does not issue the stock twice. |
| The wrong container was added | Do not ship. The standard screens have no button to take a container off an open standalone shipment. Ask an administrator or integrator to remove its lines through the API. |
| The shipment was created by mistake | Use **Remove** if it is open and has nothing on it. Or set its status to **Cancelled** in **Edit Details**. |
| The wrong goods have gone | Record what left. Use a return and an approved stock correction. Do not edit the shipment to hide it. |

## Limits

- No carrier booking, rates or carrier labels.
- No proof of delivery.
- No undo after shipping.

## Related guides

- [Packing](packing.md)
- [Journeys and directed loading](journeys-and-directed-loading.md)
- [Exceptions](../exceptions.md)
