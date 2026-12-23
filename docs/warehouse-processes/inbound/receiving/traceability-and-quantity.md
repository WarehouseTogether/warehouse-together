# Traceability, quantity, containers, and follow-up

This page applies to PO, shipment/ASN, and blind receipts.

## Traceability prompts

The handset only asks for fields configured on the product:

- **Lot-tracked products** require **Scan or Enter Lot Code**.
- **Expiry-tracked products** require **Enter Expiry Date** in `YYYY-MM-DD` format. If a minimum life on receipt is configured, that requirement is shown beside the prompt and the date is checked.
- **Custom receipt attributes** are shown in display order when they are configured to be captured or required on receipt.
  - Text accepts a value (or blank when optional).
  - Date uses `YYYY-MM-DD`.
  - Number must be numeric.
  - Boolean uses **yes** / **no**, plus **skip** when optional.
  - Select presents the configured allowed values, plus **skip** when optional.

Required fields cannot be blank. Invalid dates and numbers are rejected with an alert. Use **back** to return to SKU selection (or owner selection in blind receiving).

## Quantity and UOM

The quantity prompt shows product ID and description. It starts with the product’s configured `default_inbound_uom`, then falls back to the product default/base UOM. Entered quantity is converted to the product base quantity before the receipt is saved. The application rejects blank, invalid, negative, zero (unless explicitly allowed by another process), and non-representable conversions.

PO and shipment receiving add a second limit: the receipt cannot make the selected line exceed its expected quantity.

## Containers and locations

When LPN capture is on, the handset checks the scanned container against the receiving location. A container already holding stock must already be in that location; an empty container may be accepted when the process allows it. A container that is missing can only be used when the process allows automatic creation.

For PO and shipment receipts, the receiving location is configured on the process. For blind receipts, the operator can scan the location unless a valid default is configured.

## After receiving

The platform **Receipts** page is the audit trail. It can show receipt ID, product, quantity received, received date, shipment line, purchase order, purchase order line, and receipt status. The receipt and the inventory record share the traceability and container information used for subsequent putaway.

The Inbound Process Overview shows the intended hand-off from receipt to **Stock Awaiting Putaway** and then the putaway process. Receiving does not, by itself, complete putaway.

## Receipt confirmation and errors

The handset submits a receipt when the operator confirms the captured data. A
successful response shows confirmation and allows any configured inspection or
purchase-order closure to follow.

If the connection fails while saving, the handset makes up to three attempts using the same submission reference. If an earlier attempt saved successfully, that retry returns the original receipt without adding stock again. A definite rejection is shown immediately so you can correct the cause.

If confirmation still cannot be obtained, stop and check **Receipts**, the container and inventory with the supervisor. The receipt may have saved even though its confirmation was lost. Do not start a fresh receipt for the same goods until the result is known.

Reopening the process does not replay the previous submission. A new intentional receipt is treated as new work, even when the product and quantity match. Once receipt and physical quantity agree, continue with [putaway](../../putaway/README.md) or the configured inspection.

Integration maintainers should follow the [receipt retry contract](../../../components/receipt-retries.md).
