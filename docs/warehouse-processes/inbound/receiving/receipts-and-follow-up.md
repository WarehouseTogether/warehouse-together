# Receipts and follow-up

Each saved receiving step creates one receipt for one product. Use the **Receipts** page to check what was received, investigate a difference, and hand the stock over to putaway.

## Review the receipt

Open **Inbound → Receiving → Receipts**. To see one PO only, open **Purchase Orders** and select the number in **Received Units**. Use the filters on the column headings to narrow the list.

| Column | What it shows |
| --- | --- |
| **Product ID** | The product received |
| **Quantity Received** | The quantity in base units, whatever unit was scanned |
| **Received Date** | When it was saved |
| **Shipment Line** | Present for shipment and ASN receipts |
| **Purchase Order**, **Purchase Order Line** | Present when the receipt is linked to a PO, directly or through a shipment |
| **Receipt Status** | The status of the receipt record. It does not show whether the stock has been put away. |
| **Receipt Type** | How it was received. See below. |
| **Received Attributes** | **View Attributes** opens the lot, expiry and other captured values, with the PO number and line |

| Receipt type | Created by |
| --- | --- |
| `PO` | [PO receiving](po-receipts.md), and customer returns against an RMA |
| `SHIPMENT` | [Shipment receiving](shipment-receipts.md) |
| `ASN` | [ASN receiving](asn-receipts.md) |
| `BLIND` | [Blind receiving](blind-receipts.md) |
| `PRODUCTION` | Finished goods from [kitting](../../kitting.md) |

To see where the stock is now, use **Stock → Inventory → Inventory By Location**, or **Stock → Containers → Containers** for an LPN. To see who moved it and when, use **Stock → Inventory → Inventory Transactions**.

## Reconcile a delivery

Compare three numbers for each product:

1. The quantity on the supplier's paperwork.
2. The quantity physically counted.
3. **Received Units** on the PO or shipment.

For example, the paperwork says 240, the count is 216 and the receipts are 72, 96 and 48. The receipts add up to 216, so the system matches the goods. The supplier is short by 24.

| Result | What to do |
| --- | --- |
| All three agree | Close the PO or shipment |
| Count and receipts agree, paperwork is higher | Record a supplier shortage. Leave the PO open if the balance is coming. |
| Count is higher than receipts | Something was not received. Find it and receive it. |
| Count is lower than receipts | Something was received twice, or in the wrong unit. See below. |

## Correct a mistake

**There is no button to undo or edit a receipt.** Do this instead:

1. Stop and leave the goods where they are.
2. Check **Receipts** and the container to see exactly what was saved.
3. If too little was received, receive the rest.
4. If too much was received, or the wrong product, lot or owner, ask stock control to correct the stock with an [adjustment](../../inventory/adjustments.md) and record the receipt it relates to.

An adjustment changes the stock but not the receipt. The PO or shipment still counts the original receipt, so you cannot receive that quantity again on the same line. The supervisor may need a new PO line for the correct goods.

## Continue to putaway

Receiving puts stock in the receiving location, and in an LPN if one was used. It does not move it to storage.

1. If the goods need an inspection, finish it first. Open **Inbound → QC → Inspections in progress**. See [Inspect stock](../../inspections.md).
2. Open **Inbound → Putaway → Stock Awaiting Putaway** and find the container or product.
3. Follow [Putaway](../../putaway/README.md).

## If a receipt is rejected

Nothing is saved when the handset shows a clear rejection. Correct the product, quantity, lot, owner, location or container and try again. If the cause is a full line or a closed document, the supervisor must correct the PO or shipment. Follow the [exception process](../../exceptions.md) rather than using a blind receipt to get round the check.

If the result is unknown, for example because the connection was lost, see [Receipt confirmation and errors](traceability-and-quantity.md#receipt-confirmation-and-errors).
