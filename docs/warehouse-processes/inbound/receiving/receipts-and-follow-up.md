# Receipts and follow-up

Receiving is complete when the handset confirms **Success: Receipt recorded**, but the stock may still need putaway.

## Review the receipt

Open **Receiving → Receipts**. The page can be filtered by PO number and shows:

- Receipt ID
- Product ID
- Quantity Received
- Received Date
- Shipment Line
- Purchase Order
- Purchase Order Line
- Receipt Status
- Receipt Type
- **View Attributes** — opens an Attribute/Value table for that receipt, including PO number and line, lot, expiry, and captured attributes. Nested values appear as separate rows.

New PO-linked receipts save the PO number and line ID in their attribute snapshot, including receipts made through shipment and ASN receiving. Older receipts show the PO references from their existing links; their recorded attributes are not rewritten.

The links tell you how the receipt was made:

- A PO receipt has a purchase order and purchase order line.
- A shipment receipt has a shipment line; if the shipment line came from a PO, the PO and PO line are also shown.
- A blind receipt has no shipment line or PO line.

The platform also has a receipt search view for finding receipt activity by container and product. It can show the containers holding the received stock, the receipt quantity/date, receipt ID, and the linked inbound shipment reference where one exists.

## Continue to putaway

The Inbound Process Overview shows received stock moving to **Stock Awaiting Putaway** and then to the putaway handset process. Receiving places stock in the receiving location (and optionally an LPN); it does not move that stock to its final storage or pick location.

If a receipt is rejected, correct the product, quantity, traceability, owner, location, or container at the handset. If the issue is a line quantity or closed PO, correct the source PO/shipment or use the [supervisor exception process](../../exceptions.md) rather than trying to bypass the validation.
