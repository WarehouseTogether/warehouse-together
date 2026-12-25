# Receiving

Receiving records stock arriving at the warehouse and places it in a receiving location, usually inside a container (LPN). Warehouse Together supports four receiving patterns:

1. [PO Receipts](po-receipts.md): receive against a purchase order. This is the simplest and most common approach.
2. [Shipment Receipts](shipment-receipts.md): receive against a known delivery. Lines can link back to a PO.
3. [ASN Receipts](asn-receipts.md): receive a whole pre-advised container from one scan.
4. [Blind Receipts](blind-receipts.md): receive stock when there is no PO or shipment to match. This gives less control than the other options, so use it only when agreed.

All four are completed on the handset. For the wider flow from planning to putaway, see [Inbound](../README.md).

## Choosing a process

| What is known at the dock? | Use | Handset menu in the base installation |
| --- | --- | --- |
| A PO number, and the goods should be checked against the order | [PO Receipt](po-receipts.md) | **Inbound → Receive → Purchase Order Receive** |
| A shipment with a container number already assigned to every line | [ASN Receipt](asn-receipts.md) | **Inbound → Receive → Receive ASN** |
| An inbound shipment reference and shipment lines | [Shipment Receipt](shipment-receipts.md) | **Inbound → Receive → Pre-Advised Receipt** |
| No PO or shipment reference | [Blind Receipt](blind-receipts.md) | **Inbound → Receive → Blind Receive** |
| A customer return with an RMA | [Customer returns](../../returns/README.md) | **Inbound → Returns → Receive Return** |

Your menu may differ. An administrator chooses the names, positions and permissions in [handset processes](../../../user-guide/admin/handset-processes.md).

## Before you start

- Sign in to the handset with your own account. Receipts are recorded against you.
- Know the receiving location. The base installation uses `INB` for all four processes and `RETURNS-IN` for returns. The location must exist and must not have a lock that blocks stock moving in.
- Have container labels ready, or a label printer you can scan.
- Check the paperwork against the goods before the first scan.

## What every process has in common

1. Identify the document or container.
2. Identify the product.
3. Enter lot, expiry and other details if the product needs them.
4. Enter the quantity. Check the unit shown beside the box.
5. Scan serial numbers if the product records them on receipt.
6. Scan or print the container label.

**There is no final confirmation screen in PO, shipment or blind receiving.** The receipt is saved as soon as the last step is entered, which is normally the container scan. Only ASN receiving shows a summary first. Use **back** before that point to correct a mistake. See [Traceability, quantity and containers](traceability-and-quantity.md).

## Receiving access

The Operative, Stock Control, Shift Manager and Superuser groups can receive stock, and so can Admin. A custom group can receive if it is assigned to an active receiving handset process. The same rule protects the receipt API, so a user without receiving access cannot create receipts another way. Integration API keys keep their application-wide access.

Shipment and ASN receipts linked to a PO count towards the same PO quantity as direct receipts. Receiving rejects quantities above the remaining demand, and receipts against closed or cancelled documents.

## After Receiving

Every successful receipt creates a receipt record and stock. The receipt carries the product, quantity, date and owner, with lot, expiry and serial numbers where captured. Stock is put into the receiving location and, when an LPN is used, the container.

- If an [inspection](../../inspections.md) applies, the stock is held as `INSPECTION_HOLD` until the inspection is finished. Inspect it before you put it away.
- Otherwise the stock is `GOOD`. It appears in **Inbound → Putaway → Stock Awaiting Putaway**.

Use the [Receipts](receipts-and-follow-up.md) page to check the transaction, then continue to [putaway](../../putaway/README.md).

## Receiving screens on the platform

The **Inbound → Receiving** menu includes:

- **Inbound Process Overview**: the visual map from PO or shipment, through a handset receipt, to stock awaiting putaway.
- **Purchase Orders**: find and create POs, manage their lines, edit the header, close them, or print a receiving worksheet.
- **Inbound Shipments**: find and create shipments, edit their details, and view or add lines.
- **Inbound ASNs**: shipments of type `ASN`, at every stage of preparation.
- **Receipts**: review receipts, with links to the PO and shipment line where they apply.

## Messages common to all processes

| Message | Meaning | What to do |
| --- | --- | --- |
| **Product not found** | The code is not a known product or barcode | Check the label. Ask for the product or barcode to be set up. |
| **Multiple products match. Select the product scanned.** | A barcode is shared | Choose the product, or **Scan again** |
| Location already contains the product for another owner | One location cannot hold the same product for two owners | Put away the first owner's stock, or ask the supervisor for a separate receiving location |
| Location has a lock | Stock is not allowed in | Ask stock control to review the [location lock](../../inventory/holds-and-traceability.md) |
| Configured default receiving location was not found | The process setting names a location that does not exist | Ask the administrator to correct the setting |
| Receipt confirmation was not received | The result is unknown | Stop and check before receiving again. See [Receipt confirmation and errors](traceability-and-quantity.md#receipt-confirmation-and-errors). |
