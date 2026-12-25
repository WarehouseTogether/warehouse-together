# Inbound

Goods in covers everything between a supplier's delivery being expected and its stock sitting in a storage location, ready to pick. This page explains the whole flow, who does each part, and how to choose a receiving method.

## The flow at a glance

| Step | What happens | Who usually does it | Where |
| --- | --- | --- | --- |
| 1. Expect | A purchase order or inbound shipment records what should arrive. | Goods in supervisor, or an integration | **Inbound → Receiving** |
| 2. Schedule | The delivery is given a receiving slot and a time. | Goods in supervisor | [Goods in diary](goods-in-diary.md) |
| 3. Arrive | The delivery is checked against its reference and marked `ARRIVED`. | Gatehouse or receiver | [Planning and arrival](planning-and-arrival.md) |
| 4. Receive | The receiver records the goods on the handset. This creates a receipt and stock. | Receiver | [Receiving](receiving/README.md) |
| 5. Inspect | Goods that need a check are held until it is finished. Only happens if an inspection is configured. | Stock control | [Inspect stock](../inspections.md) |
| 6. Put away | Stock moves from the receiving location to storage. | Receiver or putaway operator | [Putaway](../putaway/README.md) |

Only step 4 creates stock. Purchase orders, shipments, diary bookings and arrival status are all plans or progress markers.

**Inbound → Receiving → Inbound Process Overview** shows this flow as a map. Select a step to open its page or handset process.

## Key terms

- **Purchase order (PO):** what was ordered from a supplier. It can arrive in one delivery or several.
- **Inbound shipment:** one delivery. Its lines can be linked to PO lines. The handset calls it a delivery.
- **ASN (advance shipping notice):** an inbound shipment where the supplier has told you which container holds each line.
- **Receipt:** the permanent record that a quantity of one product was received.
- **LPN:** the number on the label that identifies a container, such as a pallet or tote.
- **Receiving location:** where stock is held until it is put away. The base installation uses `INB`.

## Choose a receiving method

Work down the list and use the first method that fits.

1. Does every line on the shipment have a container number, and do the labels on the goods match? Use an [ASN receipt](receiving/asn-receipts.md). One scan receives everything in the container.
2. Is there an inbound shipment with lines? Use a [shipment receipt](receiving/shipment-receipts.md).
3. Is there a purchase order? Use a [PO receipt](receiving/po-receipts.md).
4. Is it a customer return? Use [Receive Return](../returns/README.md) against its RMA.
5. Is there no document at all? Ask the supervisor first. If they agree, use a [blind receipt](receiving/blind-receipts.md).

| | PO receipt | Shipment receipt | ASN receipt | Blind receipt |
| --- | --- | --- | --- | --- |
| Prepare first | PO and lines | Shipment and lines | Shipment, with a container on every line | Nothing |
| First scan | PO reference | Delivery reference | Container | Product (or location) |
| Enter each product | Yes | Yes | No | Yes |
| Stops over-receipt | Yes | Yes | Yes | No |
| Updates PO received total | Yes | Yes, if the line is linked | Yes, if the line is linked | No |
| Best for | Most sites, simple deliveries | Several POs on one vehicle | Labelled pallets from a trusted supplier | Unplanned arrivals |

Record each physical unit once. If a shipment line is linked to a PO line, receive it against the shipment or the PO, not both.

## Worked example

A supplier owes you 240 mugs on `PO00000012`. All values here are examples.

1. The supervisor creates the PO with one line of 240.
2. The supplier is sending two vehicles. The supervisor creates shipment `DEL-501` for 144 and `DEL-502` for 96, both linked to the PO line. 144 + 96 = 240, so nothing is left to plan.
3. `DEL-501` is booked in the diary for 09:00 to 10:00 on Door 1.
4. It arrives and is marked **Arrived**. Stock is still zero.
5. The receiver records 72 into container `LP00000101` and 72 into `LP00000102`. Two receipts now exist, stock in `INB` is 144, and the PO shows 144 of 240 received.
6. Both containers are put away. `INB` is empty and storage holds 144. The PO total does not change.
7. `DEL-502` arrives the next day with 96, bringing the PO to 240 of 240. The supervisor closes both shipments and the PO.

## At the end of the shift

- **Stock Awaiting Putaway** should list only goods that are physically in the receiving area.
- **Inspections in progress** should list only checks that are really outstanding.
- Shipments received in full should be `CLOSED`. ASNs close themselves. Other shipments need closing by hand.
- Each short, damaged or unexpected arrival should have an owner. See [warehouse exceptions](../exceptions.md).

## Guides in this section

- [Planning and arrival](planning-and-arrival.md)
- [Goods in diary](goods-in-diary.md)
- [Receiving](receiving/README.md)
- [Putaway](../putaway/README.md)
- [Inspect stock](../inspections.md) and [set up inspections](../inspection-setup.md)
