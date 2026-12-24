# Shipment Receipts

Use a shipment receipt when the dock is working from an inbound shipment, which the handset calls a delivery. The handset process is **Receive Delivery**. In the base installation it is at **Inbound → Receive → Pre-Advised Receipt**.

## How shipments relate to POs

An inbound shipment is one physical arrival. A shipment line may be linked to a PO line, but it does not have to be. A linked line takes its product and owner from the PO, and the receipt can be traced through both records.

- **PO Receipt** starts with the PO and chooses a PO line.
- **Shipment Receipt** starts with the shipment and chooses a shipment line.
- A shipment line created from a PO line can only plan the PO quantity that is still unplanned and unreceived.
- Receiving a linked line updates both the shipment and the PO totals.

Use shipments when you want door times in the [goods in diary](../goods-in-diary.md), when one vehicle carries several POs, or when one PO arrives over several days.

## Prepare the shipment on the platform

Open **Inbound → Receiving → Inbound Shipments**. The list shows the planned times, receiving slot, reference, client, type, status, **Shipment Lines**, **Total Expected Units** and **Total Received**.

| Button | What it does |
| --- | --- |
| **Add Inbound Shipment** | Creates a shipment |
| **Edit Details** | Changes the reference, type, status, planned times, slot and indicative quantity |
| **View Contents** | Shows the lines, and lets you add more |

### Create it

1. Choose **Add Inbound Shipment**. The **Shipment ID** is generated.
2. Enter the **Reference** from the supplier's paperwork. It must be unique. The form allows a blank reference, but always enter one: the line pages and most operators find the shipment by it.
3. Select the **Client** and **Type** (**Delivery**, **Return** or **Transfer**), then choose **Create**. New shipments start `OPEN`.

You can also create the shipment from the diary, with its time and slot already filled in.

The client cannot be changed later. The type cannot be changed once the shipment has lines.

### Add lines from a PO

1. Select the shipment and choose **View Contents**, then **Add Line From PO**.
2. Select the PO and choose **Select PO**.
3. Select the line and choose **Select Line**. The list shows **PO Quantity**, **Already Planned** and **Remaining**. Lines with nothing left to plan are not listed.
4. Check **Remaining From PO**, then enter the **Container Number** and **Quantity To Add**. Choose **Add Line**.

Notes:

- This form requires a container number. If the supplier has not sent one, agree a site convention. The receiver can still scan a different container.
- **Already Planned** counts shipment lines only. Stock received directly against the PO also uses up the balance, so a quantity that looks available can be refused with **Quantity exceeds remaining inbound order line quantity**.
- The platform has no button to add a line without a PO, or to edit or delete a line. The [API](../../../components/api-quick-start.md) can do this until the line has a receipt or the shipment is closed.

## Handset steps

1. At **Enter or Scan Delivery Reference**, scan or enter the shipment reference or ID. If it is not found, the handset shows **Error: Delivery Not Found**.
2. At **Enter SKU**, scan or enter a product on that shipment. Any other product shows **SKU not on delivery**.
3. If the product is on several lines, select the line. Choices show the expected quantity and the linked PO line, or **No PO**.
4. Complete the traceability prompts, quantity, serial numbers and container as asked. A container number that does not exist yet is created. See [Traceability and quantity](traceability-and-quantity.md).
5. The receipt is saved and the handset shows **Success: Receipt recorded**. You return to product scanning. Use **back** to start another delivery.

The total received cannot exceed the shipment line's expected quantity, or the linked PO line's.

This process does not show the outstanding quantity. Check **View Contents**, or have a printed list to hand.

## Worked example

Shipment `DEL-610` carries two POs from one supplier. The values are examples.

| Line | Product | Linked PO | Expected |
| --- | --- | --- | --- |
| 1 | `MUG-WHITE` | `PO00000012` | 100 |
| 2 | `MUG-WHITE` | `PO00000015` | 50 |
| 3 | `BOWL-WHITE` | `PO00000015` | 60 |

1. Scan `DEL-610`, then a mug. Two lines match, so the handset asks which. Choose the line for 100.
2. Enter 100 and scan the container. Line 1 is full and becomes `CLOSED`.
3. Scan a mug again, choose the line for 50, and enter 50.
4. Scan a bowl. Only 45 arrived, so enter 45. Line 3 becomes `PARTIALLY_RECEIVED`.

The shipment shows 195 received of 210 expected, with 15 bowls outstanding. The supervisor decides whether to keep it open or close it short.

## Shipment process settings

| Setting | Key | Default | Effect |
| --- | --- | --- | --- |
| Default receiving location | `default_receiving_location` | `INB` | Where stock is received. Checked before receiving starts. An empty or unknown location stops the process with a message. |
| Capture LPN | `capture_lpn` | On | Adds the container step |
| Inline inspection | `inline_inspection` | Off | Continues straight into a configured inspection |

There is no setting here for listing lines, showing the outstanding quantity or printing new container labels. Print labels before you start, or use the PO process.

## Statuses

The shipment and its lines each have a status.

| Line status | Meaning |
| --- | --- |
| `OPEN` | Nothing received |
| `PARTIALLY_RECEIVED` | Some received, some outstanding |
| `CLOSED` | Full quantity received. No more receipts. |
| `CANCELLED` | Not receivable |

Line statuses change automatically as you receive. The shipment status does not: it stays as it was until someone changes it in **Edit Details**. See [shipment statuses](../planning-and-arrival.md#shipment-statuses-during-the-day).

When you have finished, compare **Total Received** with **Total Expected Units**, then set the shipment to **Closed**. The system does not warn you about outstanding lines when you do this.

## Problems

| Message | What to do |
| --- | --- |
| **Shipment line is closed and cannot be received** | That line is already full. If more has arrived, tell the supervisor. |
| **Inbound shipment is closed and cannot be received** | The shipment was closed or cancelled. Ask the supervisor to check it. |
| **Inbound order is closed and cannot be received** | The linked PO was closed too early |
| **Total would exceed delivery quantity** | Check the unit and the line. Set the excess aside. |
| **Total would exceed inbound order quantity** | Some of the PO was received directly. Compare the PO's receipts with the shipment. |
