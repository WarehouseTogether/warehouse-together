# Plan inbound work and hand over arrival

The goods in supervisor prepares expected documents and receiving capacity before operators record stock. Use [Receiving](receiving/README.md) to choose PO, shipment, ASN, or blind receipt according to what is known about the delivery.

## Who can do this

The pages in this guide are available to the Operative, Stock Control, Shift Manager and Superuser groups, and to Admin. Agree locally who is allowed to create and change expected deliveries, because the system does not limit it to supervisors.

Before you plan a delivery, the following must exist:

- the client and an active owner
- the products, with the units they are received in
- the supplier, if you want to name one on the PO
- lot, expiry and serial settings on products that need them. See [Traceability and quantity](receiving/traceability-and-quantity.md).

## Prepare expected work

1. Confirm the owner, products, quantities, units and traceability needs with the supplier's paperwork.
2. Create the PO in **Inbound → Receiving → Purchase Orders** and add its lines. See [PO receipts](receiving/po-receipts.md#before-receiving).
3. If the delivery is known, create an inbound shipment and add lines from the PO. See [Shipment receipts](receiving/shipment-receipts.md#prepare-the-shipment-on-the-platform). For labelled containers, create an [ASN](receiving/asn-receipts.md#create-the-pre-advice) instead.
4. Book the shipment into a receiving slot in **Inbound → Goods In Diary → Inbound Schedule**. See the [goods in diary](goods-in-diary.md).
5. Review the day for clashes. Agree staff, equipment and floor space.

A diary slot stops two timed bookings overlapping on one door. It does not check labour, floor space or storage capacity.

### Do you need a shipment as well as a PO?

| Situation | Suggested set-up |
| --- | --- |
| Small site, one delivery per PO | PO only |
| You want door times in the diary | PO and shipment, because only shipments appear in the diary |
| One vehicle carries several POs | One shipment with lines from each PO |
| One PO arrives over several days | One shipment per delivery |
| Supplier sends container labels in advance | ASN |

### Quantities that must agree

- **PO line quantity** is the total you ordered.
- **Shipment line quantity** is what one delivery should contain. All shipment lines linked to a PO line, plus anything received directly against that line, cannot exceed the PO line.
- **Indicative quantity** is a rough size for the diary, such as pallets. Nothing is checked against it.

## At arrival

1. Read the delivery reference from the driver's paperwork. Find it in **Inbound Shipments** or the diary.
2. Compare the reference, supplier and number of containers with what was expected. Check for visible damage before unloading.
3. Mark the shipment arrived in one of two ways:
   - **Handset:** open **Inbound Arrival**, scan the reference or ID, check the slot and choose **Confirm arrival**. The handset accepts deliveries that are `OPEN` or `DUE`. An administrator must install this process first, because it is not part of the base handset menu.
   - **Platform:** open the booking in the diary, set **Status** to **Arrived** and choose **Save changes**.
4. Tell the receiver which process to use, the reference, the expected containers, the receiving location, and who to call about differences.

A diary entry or arrival status does not create inventory. Operators must complete the appropriate receipt process. Do not receive against both the PO and shipment for the same physical units.

See [Inbound Arrival](../handset-enquiry-print-arrival.md#inbound-arrival) for the full handset behaviour.

## Shipment statuses during the day

| Status | Meaning | How it is set |
| --- | --- | --- |
| `OPEN` | Expected | New shipments always start here |
| `ARRIVED` | On site | Handset **Inbound Arrival** or the edit form |
| `RECEIVING` | Being unloaded and booked in | Edit form |
| `ON_HOLD` | Waiting for a decision | Edit form |
| `CLOSED` | No more receipts allowed | Automatically for a completed ASN, otherwise the edit form |
| `CANCELLED` | Not coming | Edit form |

Recording receipts does not move a shipment to `RECEIVING`. If your site uses that status, set it by hand. `ON_HOLD` is a label only: it does not stop receiving.

The edit form also offers **Due**, but saving it is currently refused with **Unsupported inbound shipment status**. Leave expected deliveries as **Open**.

## Complete and follow up

1. Review [receipt records](receiving/receipts-and-follow-up.md) and compare **Total Received** with **Total Expected Units** on the shipment.
2. Walk the receiving area. Every container should have a label and appear in **Stock Awaiting Putaway** or **Inspections in progress**.
3. For a short delivery, agree whether the balance is coming. If it is, leave the document open. If it is not, close it.
4. Close the shipment and PO when no further receipt is expected. A closed document rejects receipts.
5. Hand recorded containers to [putaway](../putaway/README.md).

Give partial, rejected or unexpected arrivals to the supervisor using [exception handling](../exceptions.md). Keep the delivery reference and receipt IDs with each unresolved difference.

## Common problems

| Problem | What to do |
| --- | --- |
| Delivery has no reference you recognise | Search by supplier in **Purchase Orders**. If nothing matches, ask the supervisor before using a [blind receipt](receiving/blind-receipts.md). |
| **Receiving slot is already booked by ...** | Pick another time or slot, or move the other booking. |
| Shipment arrived but the wrong PO was linked | Do not receive it. Lines cannot be changed or removed on the platform, so cancel the shipment and create a new one. |
| A cancelled shipment has turned up | A cancelled shipment that has lines cannot be reopened. Create a new shipment. |
| Handset says the status changed | Someone else updated the delivery. Scan it again. |
