# PO Receipts

Use a PO receipt when the supplier delivery should be checked against a purchase order. The handset process is **Receive Purchase Order**, normally found at **Receive → Receive Purchase Order**.

## Before receiving

On the platform, open **Receiving → Purchase Orders**. The list shows PO status, supplier, expected arrival, number of lines, expected units, and total received. Select a PO to use:

- **View Contents** — see each PO line, product, expected quantity, received quantity, and line/header status.
- **Edit PO Header** — change the PO header fields exposed by the installation.
- **Close PO** — close the PO. A closed PO cannot receive further stock.
- **Print Receiving Worksheet** — produce the configured worksheet for the selected PO.
- **Create New PO** — create a PO before receiving against it. The form selects an active **Owner** and generates a unique **PO Number**; a new PO starts **OPEN**.

PO lines can also be added or edited from the contents view. A PO line has a product and expected quantity; the receipt quantity is tracked against that line. The PO header edit form exposes **Supplier**, **Expected Arrival Date**, and the read-only PO number and creation date.

## Handset steps

1. At **Enter or Scan Purchase Order Reference**, scan or enter the PO reference. If it is not found, the handset shows **Error: Purchase Order Not Found**.
2. At **Enter SKU**, scan or enter the product.
   - If the SKU is not on the PO, the handset shows **SKU not on purchase order**.
   - If the PO contains the same SKU on more than one line, choose a line. The choices show **Exp**, **Rcvd**, and **Rem** (expected, already received, and remaining).
   - If enabled, **List PO contents** lets the operator choose a PO line without scanning its SKU first.
3. Complete the product’s traceability prompts, if any. See [Traceability and quantity](traceability-and-quantity.md).
4. Enter the quantity. If **Show outstanding quantity** is enabled, the prompt includes **Due n**, where *n* is the current remaining quantity for that PO line. The operator may use the configured inbound UOM and choose **Change UOM** when more than one UOM is available.
5. If **Capture LPN** is enabled, use **Scan Container**. The container must be valid for the receiving location. A scanned container that does not yet exist is created automatically by this process. The optional **Print New Container Label** action generates a container number using the configured sequence, prints the configured label, and then uses that container for the receipt.
6. Submit the receipt. The stock is recorded against the PO line, with the PO number and line ID saved in the receipt attributes. If any line still has an outstanding quantity, the handset returns to SKU scanning.
7. When every line is fully received, the handset asks **Would you like to close PO [reference]?** Choose **Yes** to close it through the PO closure process, or **No** to leave it open. Both choices return to the PO scan prompt. If closure cannot be confirmed, the receipt stays recorded; use **Close Purchase Order** to check the PO.

The application prevents the total received quantity from exceeding the PO line’s expected quantity. It also checks that the product matches the selected PO line.

## Close a PO on the handset

Open **Receive → Close Purchase Order**, scan the PO reference, and choose **Yes** or **No**. Standalone closure warns if quantities are outstanding or unconfirmed, allowing an operator to confirm a short closure. A successful closure records the closure date and prevents further direct PO receiving. Closed or cancelled POs are not changed.

The new process follows the catalog's default administrator access. Assign it to the appropriate receiving operators through handset process permissions when configuring an installation.

## PO process settings

These settings are configurable on the installed handset process:

| Setting                        | Default           | Effect                                                                             |
| ------------------------------ | ----------------- | ---------------------------------------------------------------------------------- |
| Default receiving location     | `INB`             | Location used for the receipt and for container validation. It is checked before receiving starts; an empty or unknown location stops the process with a configuration message. |
| Capture LPN                    | On                | Adds the container scan step. When off, inventory is received without a container. |
| Show Print New Container Label | On                | Shows the print option during container capture.                                   |
| New container label template   | `container_label` | Label page/template used; it receives the generated `container_id`.                |
| New container sequence code    | `ContainerLpn`    | Sequence used to generate the new container number.                                |
| Allow select PO lines          | Off               | Adds **List PO contents** to the SKU step.                                         |
| Show outstanding quantity      | Off               | Adds the current due quantity to the quantity prompt.                              |

## When a receipt is complete

Open **Receiving → Receipts** and filter by the PO if needed. A PO receipt shows its PO and PO line; its shipment-line field is blank unless the receipt was made through a shipment process. Received stock then appears in the stock-awaiting-putaway workflow.
