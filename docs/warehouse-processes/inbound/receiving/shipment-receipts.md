# Shipment Receipts

Use a shipment receipt when the dock is working from an inbound shipment (also called a delivery in the handset). The handset process is **Receive Delivery**, normally found at **Receive → Receive Delivery**.

## How shipments relate to POs

An inbound shipment is the physical arrival or delivery instruction. A shipment line may be linked to a PO line, but it does not have to be. When a line is linked, the platform carries the PO’s product/owner relationship into the shipment and the receipt can be traced through both records.

This makes the two processes complementary:

- **PO Receipt** starts with the PO and chooses a PO line.
- **Shipment Receipt** starts with the shipment and chooses a shipment line.
- A shipment line created from a PO line limits its planned quantity to the PO line’s remaining quantity.
- A shipment receipt for a linked line records both the shipment-line link and the linked PO-line link.

## Prepare the shipment on the platform

Open **Receiving → Inbound Shipments**. The list shows shipment reference, client, type, status, line count, expected units, and received units. The available actions are:

- **Add Inbound Shipment** — create a shipment with an ID, optional reference, and type (**Delivery**, **Return**, or **Transfer**); new shipments start **OPEN**.
- **Edit Details** — change reference, client, type, status, planned start/end, receiving slot, and indicative quantity.
- **View Contents** — inspect the shipment lines.

From the shipment contents, **Add Line From PO** opens the PO-selection flow. The platform shows PO status, supplier, expected arrival, line count, expected units, and received units. After selecting a PO, select a line and enter:

- Shipment line ID
- Optional container number
- Quantity to add

The platform shows the PO quantity, already planned quantity, and remaining quantity. Quantity must be greater than zero and cannot exceed the PO line’s remaining quantity.

## Handset steps

1. At **Enter or Scan Delivery Reference**, scan or enter the shipment reference. If it is not found, the handset shows **Error: Delivery Not Found**.
2. At **Enter SKU**, scan or enter a SKU on that shipment. A SKU not on the shipment shows **SKU not on delivery**.
3. If the SKU occurs on multiple shipment lines, select the line. Choices show expected quantity and the linked PO line, or **No PO** when the line is unlinked.
4. Capture traceability, enter quantity, and capture an LPN as configured. A scanned container that does not yet exist is created automatically by this process. These steps behave like PO receiving; see [Traceability and quantity](traceability-and-quantity.md).
5. Submit. The receipt is recorded against the shipment line and the handset returns to SKU scanning.

The application prevents the total received quantity from exceeding the shipment line’s expected quantity. If the shipment line is linked to a PO line, it also prevents the shipment and PO links from disagreeing about the product or owner.

## Shipment process settings

| Setting | Default | Effect |
| --- | --- | --- |
| Default receiving location | `INB` | Location used for receipt and container checks. It is checked before receiving starts; an empty or unknown location stops the process with a configuration message. |
| Capture LPN | On | Adds the container scan step. |

The shipment process does not expose the PO line-list option, outstanding-quantity prompt, or print-new-container-label option in its current configuration. Missing scanned containers are created automatically by design.

## Statuses

Shipment status can be **Open**, **Due**, **Arrived**, **Receiving**, **On hold**, **Closed**, or **Cancelled**. Status is operational information on the platform; the handset’s lookup still requires a valid shipment reference and line.
