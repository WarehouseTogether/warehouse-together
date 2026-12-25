# PO Receipts

Use a PO receipt when the supplier delivery should be checked against a purchase order. The handset process is **Receive Purchase Order**. In the base installation it is at **Inbound → Receive → Purchase Order Receive**.

## Before receiving

A purchase order needs a header and at least one line before anyone can receive against it.

### Create a purchase order

1. Open **Inbound → Receiving → Purchase Orders**.
2. With no row selected, choose **Create Purchase Order**.
3. Select the **Owner**. If there is only one active owner, it is filled in.
4. The **PO Number** is generated and read only. Select a **Supplier** if you want one. The list shows the active suppliers of that owner's client.
5. Choose **Create PO**. The new PO is `OPEN`.
6. Select the PO and choose **View Order Lines**, then **Add PO Line**. Enter the product and quantity in base units, then choose **Add**. Repeat for each line.
7. To record when it is due, select the PO and choose **Edit Purchase Order**, then set **Expected Arrival Date**.

Integrations can create POs with their own numbers. See the [API quick start](../../../components/api-quick-start.md).

### Work with the list

Open POs come first, in order of expected arrival. The list shows **Purchase Order**, **Status**, **Lines**, **Expected Arrival**, **Supplier**, **Expected Units** and **Received Units**. Select a PO to use:

| Button | What it does |
| --- | --- |
| **View Order Lines** | Shows each line's product, expected quantity, received quantity and status. Add or edit lines here. |
| **Print Receiving Worksheet** | Opens a printable sheet with the PO number as a barcode, the supplier, and each product, description, quantity and unit |
| **Edit Purchase Order** | Changes the **Supplier** and **Expected Arrival Date** |
| **Close Purchase Order** | Closes the PO. It cannot receive any more stock. |

Rules for changing lines:

- Lines cannot be added to a closed or cancelled PO.
- The product cannot be changed once the line has a receipt or a planned shipment.
- While a shipment is still outstanding, the quantity cannot go below what is planned and received.
- There is no button to delete a line or cancel a PO on this page.

## Handset steps

1. At **Enter or Scan PO Reference**, scan or enter the PO number. The barcode on the worksheet works here.
2. At **Enter or Scan Product Code**, scan the product or its barcode.
   - If the PO has the same product on more than one line, choose the line. The choices show **Exp**, **Rcvd** and **Rem** (expected, received and remaining).
   - If enabled, **List PO contents** lets you choose a line without scanning. Each choice shows the remaining quantity.
3. Complete the lot, expiry or other prompts, if any. See [Traceability and quantity](traceability-and-quantity.md).
4. Enter the quantity. If **Show outstanding quantity** is on, the prompt shows **Due** and the quantity remaining, in base units. Use **Change UOM** to enter cases or another unit.
5. Scan a serial number for each unit, if the product records them on receipt.
6. If **Capture LPN** is on, use **Scan Container**. A container number that does not exist yet is created for you. **Print New Container Label** generates a number, asks you to scan the printer, prints the label and uses that number for the receipt.
7. The receipt is saved and the handset shows **Success: Purchase Order receipt recorded**. If any line is still outstanding, you return to product scanning.
8. When every line is fully received, the handset asks **Would you like to close PO** with the reference. Choose **Yes** to close it or **No** to leave it open. Both return to the PO scan. If the closure cannot be confirmed, the receipt is still recorded. Check the PO before trying to close it again.

The total received can never exceed the line's expected quantity. If more has arrived than was ordered, receive up to the expected quantity and set the rest aside for the supervisor.

## Worked example

`PO00000012` has one line of 240 mugs. The product is received in cases of 24. The values are examples.

1. Scan `PO00000012`, then the mug barcode. The prompt shows **Due 240**.
2. Enter `3` with **Case** shown beside the box. That is 3 x 24 = 72 each. Scan container `LP00000101`.
3. Scan the mug again. The prompt now shows **Due 168**. Enter `4` cases, which is 96, into `LP00000102`. **Due** drops to 72.
4. Only 2 more cases are on the vehicle. Enter `2` cases, 48, into `LP00000103`.

Received: 72 + 96 + 48 = 216. Outstanding: 240 - 216 = 24. The PO stays open, and the handset does not offer to close it. The supervisor asks the supplier about the missing case.

## Close a PO on the handset

An administrator can install a separate **Close Purchase Order** process. It is not in the base handset menu.

Open it, scan the PO reference, and choose **Yes** or **No**. If quantities are outstanding, the handset warns you first: **This PO still has outstanding or unconfirmed quantities.** Choose **Yes** only when the supervisor has agreed that the balance is not coming. Closed or cancelled POs are not changed.

After installing it, check its roles so that the right operators can see it.

Closing a PO also stops receipts on any shipment lines linked to it. Close it last.

## PO process settings

| Setting | Key | Process default | Base installation | Effect |
| --- | --- | --- | --- | --- |
| Default receiving location | `default_receiving_location` | `INB` | `INB` | Where stock is received. Checked before receiving starts. An empty or unknown location stops the process with a message. |
| Capture LPN | `capture_lpn` | On | On | Adds the container step. When off, stock is received loose. |
| Show Print New Container Label | `show_print_new_container_label` | On | On | Offers label printing at the container step |
| New container label template | `new_container_label_template` | `container_label` | `lbl_licence_plate` | Label page to print. It receives the new `container_id`. |
| New container sequence code | `new_container_sequence_code` | `ContainerLpn` | `InboundContainerNo` | Number sequence for new containers. The base sequence gives numbers such as `LP00000001`. |
| Allow select PO lines | `allow_select_po_lines` | Off | On | Adds **List PO contents** |
| Show outstanding quantity | `show_outstanding_quantity` | Off | On | Shows **Due** in the quantity prompt |
| Inline inspection | `inline_inspection` | Off | Off | Continues straight into a configured inspection. See [Inspect stock](../../inspections.md#handset-and-receiving). |
| Required inbound order type | `required_inbound_order_type` | `PURCHASE_ORDER` | `PURCHASE_ORDER` | The document type accepted. The return process uses `CUSTOMER_RETURN`. |
| Document label, short label | `document_label`, `document_short_label` | `Purchase Order`, `PO` | Same | Words used in prompts |

If you install the process again yourself, it starts with the process defaults. Set the label template and sequence code to values that exist on your site, or label printing will fail.

## When a receipt is complete

- **Purchase Orders** shows the new **Received Units**. Select that number to open the receipts for the PO.
- **Inbound → Receiving → Receipts** shows a `PO` receipt with its PO and PO line. **Shipment Line** is blank.
- The stock appears in **Stock Awaiting Putaway**, or in **Inspections in progress** if a check is required.
- The PO status does not change by itself. It stays `OPEN` until someone closes it.

## Problems

| Message or problem | What to do |
| --- | --- |
| **Purchase Order Not Found** | Check the full PO number. Part of a number does not match. |
| **This document is not a Purchase Order.** | It is probably an RMA. Use **Receive Return**. |
| **This purchase order is closed and cannot be received.** | Ask the supervisor. Extra goods normally need a new PO. |
| **SKU not on purchase order** | Check the product. If the supplier sent something else, set it aside. |
| **Quantity exceeds the outstanding quantity of ...** | Check the unit first. Entering 72 cases instead of 72 each is a common cause. |
| **Total would exceed inbound order quantity** | Another operator received stock on the same line. Scan the product again to see the new balance. |
| The wrong quantity was received | See [Correct a mistake](receipts-and-follow-up.md#correct-a-mistake) |
