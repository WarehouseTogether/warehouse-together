# Packing

Packing moves picked stock from totes into outbound cartons. Packers use **Pack → Packing Bench** in a web browser. This guide covers the standard bench, mixed totes, closing a carton, recovery after a lost connection, and reprinting labels.

## Before packing

- Picking is complete and the tote is at staging. The installed location is `PACK_IN`.
- Shorts on the order are settled, or the supervisor has agreed to pack what there is.
- The bench has a scanner, and cartons of the configured type are ready.
- The packing destination exists. The installed value is `PACK_OUT`.

**Pack → Pack In Containers** lists the totes waiting. Use **View Contents** if a tote is not what you expected.

The installed bench works like this. Your site may have changed it.

| Setting | Installed behaviour |
| --- | --- |
| Carton number | Generated from the `PackageNo` sequence |
| Carton type | `PKG` |
| Destination | `PACK_OUT`, confirmed without a scan |
| Quantity | One scan stages all that remains of the product |
| Weight | Not asked for |
| Packing more than required | Not allowed |
| Mixed totes | Allowed |
| Carton label printing | Off |
| Delivery note after each carton | Off |

## Pack a tote with manual carton completion

1. Open **Pack → Packing Bench**.
2. Scan the tote. The table shows **Code**, **Product**, **Required**, **Packed** and **Remaining**.
3. Check the order shown against the goods.
4. Scan a product. As installed, all that remains of it is added to the carton on screen.
5. Count the goods into the real carton. If you are putting in fewer, select the **×** quantity beside the item and correct it. To take the item out, select its **X**.
6. Repeat until the carton is full or nothing remains.
7. Select **Complete Carton**. Enter a weight or scan a destination if your site asks for it.
8. Wait for the carton to be confirmed. Mark the real carton with its ID and put it at the destination.
9. If goods remain, scan them into the next carton.
10. At **Packing Complete!**, check the items packed and cartons created. Then select **Pack Next Tote**.

Until you complete the carton, the screen says **Not committed yet - complete carton to save**. Scanning alone does not move stock. If you change tote or refresh the page before completing, those scans are lost. Take the goods back out and start that carton again.

If the site asks for a quantity after each scan, type what you put in. If it uses pre-printed carton barcodes, scan the barcode on the carton to save its contents.

### Example: one tote, two cartons

An order needs 6 of product A and 4 of product B. The figures are examples.

| Action | Carton 1 | Carton 2 | Remaining |
| --- | --- | --- | --- |
| Scan the tote | | | 10 |
| Scan A | 6 of A | | 4 |
| Scan B, then change the quantity to 1 | 6 of A, 1 of B | | 3 |
| **Complete Carton** | Saved with 7 | | 3 |
| Scan B | | 3 of B | 0 |
| **Complete Carton** | | Saved with 3 | 0 |

The cartons hold 7 + 3 = 10 units. The tote is empty.

### Serial numbers

For products that need a serial on the way out, the bench asks "Scan serial … of …" for each unit. **Undo last** removes the last scan. A unit already identified at picking does not need scanning again.

If a serial does not match, set the unit aside. **Back to carton** returns to the carton. A supervisor can use **Supervisor override** with a reason. See [Serial numbers](../inventory/serial-numbers.md).

## Separate a bulk or mixed tote

A bulk container holds goods for several orders. The bench shows **Multi order tote** and asks you to scan any item.

1. Scan a product.
2. If more than one order needs it, choose the order. Each button shows the order and its remaining quantity.
3. Check the quantity and press Enter to confirm.
4. Put those units in that order's carton.
5. If the order has only one line, the carton closes by itself when the line is complete.
6. If the order has more lines, scan the rest and then select **Complete Carton**.
7. Mark the carton and take the next item.

A carton holds one order. If you see "Complete the current carton before packing a different order", close the current one first.

For single-line orders, confirming the quantity saves the carton at once. Count the goods before you confirm.

### Example

A bulk container holds 5 units of one product. Order 1 needs 2, order 2 needs 2 and order 3 needs 1. You scan the product three times, choosing a different order each time, and three cartons close with 2, 2 and 1. The total is 5 and the bulk container is empty.

## What happens when you close a carton

The carton and all its contents are saved together. Either everything is saved or nothing is. After a successful close:

- the carton exists with its own ID, at the packing destination
- the stock has moved from the tote to the carton
- the stock is still reserved for the order
- the order has not shipped, and the stock on hand has not changed.

A closed carton stays closed. The bench cannot reopen it. To take goods back out, use [Unpick Stock](picking.md#unpick-stock).

## Recover after a lost connection

The bench keeps the close request in the browser before it sends it. This makes it safe to try again.

| What you see | What it means | What to do |
| --- | --- | --- |
| "Carton …: close not confirmed. Retry this same carton; its contents save together." | The bench did not hear whether the close worked. | Select **Retry Carton**. |
| "Carton … is closed. Retry to finish confirmation or label printing." | The stock is saved. A later step did not finish. | Select **Retry Carton**. |
| "Finish the current carton before changing totes…" | A carton is still waiting for its result. | Finish it before you scan another tote. |
| A message that gives a reason | The close was refused and nothing was saved. | Correct the carton and complete it again. |

Retrying uses the same carton ID. If the first attempt did work, you get the original carton back. Stock never moves twice.

**The page was refreshed or the browser closed.** Open the same bench page in the same browser. The waiting carton comes back with **Retry Carton**. Scans that you had not completed are gone.

**You are on another workstation, or the browser data was cleared.**

1. Scan the source tote.
2. Look at **Closed cartons**. It lists the cartons already closed from that tote, even when the tote is empty.
3. Match each ID to a real carton and mark it.
4. If the carton you were closing is not listed, it was not saved. Put the goods back in the tote and pack them again.

Do not close a second carton for the same goods until you have checked. Cartons made in another way, not with this bench, do not appear in the list.

## Reprint labels and notes

**Closed cartons** shows these actions for each carton:

| Button | When it appears | What it does |
| --- | --- | --- |
| **Print label for …** | When the bench has label printing on | Sends the carton label to the print queue again. |
| **Print delivery note for …** | Always | Opens the browser's print window with one note for each order in the carton. |

To reprint later, scan the source tote again. Reprinting never moves stock.

If the message says that label printing was not confirmed, look in **Admin → Printing → Print Queue** first. The label may already be waiting. Then retry. If it asks for a label printer and template, an administrator must [set them up](../../user-guide/admin/labels-and-printers.md).

You can also print a delivery note from **Pick → Orders → Orders → Delivery Note**. To print it after every carton, an administrator turns on the delivery note in the bench settings.

For labels already on a carton, see [stock enquiry and label reprinting](../handset-enquiry-print-arrival.md).

## Completion and shipment handoff

1. Open **Pack → Pack Out Containers** and check that the cartons are listed.
2. Use **View Contents** to check the product and quantity.
3. Give the shipper the carton IDs, the order numbers and any problem.
4. Assign the new carton IDs to a shipment. A carton does not take on a shipment planned for its tote.

Continue to [loading and dispatch](loading-and-dispatch.md) for a single shipment, or [journeys](journeys-and-directed-loading.md) for a planned vehicle.

To put closed cartons on a cage or pallet, use handset **Pack → Pack Parcel To Cage**. Scan the parent container and then each carton, and select **Complete**. **Move Cage** moves it with everything on it.

## Exceptions and printing

| Problem | Action and completion check |
| --- | --- |
| "Container … not found" or "is empty" | Check the barcode. If the tote is empty, look at **Closed cartons**. |
| "Product … not expected in this tote" | Set the item aside. Check the tote and the order. Do not swap it for another product. |
| "Product … already fully packed" or "Only … needed" | Count the carton. Return extra units to the supervisor. |
| "Multiple products match this code. Select the product scanned." | Choose the product in your hand. Ask for the shared barcode to be corrected. |
| "Container has unallocated inventory. Cannot pack." | The tote holds stock that belongs to no order. Ask a supervisor to move it out. |
| "Container inventory in multiple locations. Contact supervisor." | The stock record needs correcting first. |
| "Complete the outstanding pick work before closing this carton" | Finish or resolve the pick task, then complete the carton. |
| "Stock has left this tote; recover its existing carton before packing again" | Look at **Closed cartons**. The goods may already be packed. |
| "Carton ID already exists with different contents; do not reuse it" | Use a new carton ID. |
| The order remains incomplete | Check **Problem Orders** and the pick tasks with the supervisor. |

## Limits

- The bench does not weigh goods or book a carrier.
- It needs a connection. You cannot pack offline.
- Unfinished scans are kept only on the screen in front of you.

## Related guides

- [Bulk and trolley picking](bulk-and-trolley-picking.md)
- [Labels and printers](../../user-guide/admin/labels-and-printers.md)
- [Exceptions](../exceptions.md)
