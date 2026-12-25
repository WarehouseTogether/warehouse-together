# Goods in diary

The goods in diary is a timetable of expected deliveries. Each row is a receiving slot, such as a dock door, and each block is an inbound shipment. Supervisors use it to spread arrivals through the day. Receivers use it to see what is coming next.

The diary plans deliveries. It does not create stock, and it does not check labour or storage space.

## Who can use it

Operative, Stock Control, Shift Manager and Superuser can open both diary pages and change bookings. Admin has access to everything.

| Page | Use it to |
| --- | --- |
| **Inbound → Goods In Diary → Inbound Schedule** | View, create, move and edit bookings |
| **Inbound → Goods In Diary → Receiving Slots** | Maintain the doors or bays shown as rows |

## Set up receiving slots

Create at least one active slot before you schedule anything.

1. Open **Receiving Slots** and choose **Add Slot**.
2. Complete the form and choose **Add Slot**.

| Field | Meaning |
| --- | --- |
| **Slot ID** | A short permanent code, such as `GOODS_IN_01`. It is saved in capitals and cannot be changed later. |
| **Slot Name** | The name shown on the diary, such as `Door 1` |
| **Active** | Only active slots appear as rows in the diary |
| **Sort Order** | Lower numbers appear nearer the top |

The list also shows **Open Shipments**: how many shipments in that slot are not closed or cancelled.

To change a name, order or active setting, select the slot and choose **Edit Slot**.

**Before you deactivate a slot, move its future bookings.** Bookings in an inactive slot stay on the shipment but no longer appear in the diary.

**Delete Slot** asks for confirmation. Shipments booked in the slot keep their times but lose the slot, so they move to the **Not assigned** row.

## Read the diary

The page opens on today in **Day** view.

- Use the arrows or date field to change day, and **Today** to come back.
- **Week** view shows Monday to Sunday. The arrows then move a week at a time.
- Each block shows the reference, the times, the client and the indicative quantity followed by `plt`. For example, 18 shows as `18 plt`.
- Block colours follow the status key above the timetable.
- A **Not assigned** row appears at the top when a shipment has a start time but no slot.
- A booking with no planned end is drawn as one hour long.
- **Print** prints the current view on A4 landscape.

Day view covers 06:00 to 18:00. A booking completely outside those hours is not drawn there. Use **Week** view to find it. Times are shown in your computer's time zone.

Shipments without a planned start never appear. Find them in **Inbound Shipments**, or with **Link existing shipment** below.

## Book a new delivery

1. In **Day** view, press and drag across an empty part of the slot's row to choose the time. Times snap to 15 minutes. A single click selects one hour.
2. Check the selected slot and time shown at the top, then choose **New shipment**.
3. Complete **Add Scheduled Inbound Shipment**:

| Field | Notes |
| --- | --- |
| **Shipment ID** | Generated. Read only. |
| **Reference** | The number on the delivery paperwork. It must be unique. |
| **Client** | Required |
| **Type** | **Delivery**, **Return** or **Transfer** |
| **Status** | Always `OPEN` for a new shipment |
| **Planned start** | Filled from your selection. Required. |
| **Planned end** | Filled from your selection |
| **Receiving slot** | Filled from your selection. Read only. |
| **Indicative quantity** | A rough size, usually pallets |

4. Choose **Create scheduled shipment**. The diary returns to that day with the new block.
5. Add the shipment's lines in **Inbound Shipments**. See [Shipment receipts](receiving/shipment-receipts.md#prepare-the-shipment-on-the-platform).

**Reference** is not marked as required, but always enter one. The pages for viewing and adding lines find the shipment by its reference.

In **Week** view, clicking an empty day selects 08:00 to 16:00. Correct the times on the form.

## Book a shipment that already exists

Use this for shipments created in **Inbound Shipments**, for ASNs, and for shipments sent by an integration.

1. Select the slot and time on the diary.
2. Choose **Link existing shipment**. The list shows open shipments that have no slot or no planned start.
3. Select the shipment and choose **Link to selected slot**.

The shipment takes the slot, start and end you selected. Any earlier planned start is replaced.

## Move or change a booking

In **Day** view:

- Drag a block sideways to change its time, or to another row to change its slot. You can drag it to **Not assigned** if that row is showing.
- Drag the left or right edge to change the start or end.
- **Shipment rescheduled** confirms the change. If it is refused, the block returns to where it was.

There is no confirmation question, so take care on a touch screen.

To change anything else, click the block. **Edit Inbound Shipment** opens with the reference, type, status, planned times, slot and indicative quantity. Choose **Save changes**.

To take a delivery out of the diary, clear its **Planned start**, **Planned end** and **Receiving slot** in this form. Cancelled deliveries stay visible.

## Rules for overlapping bookings

Two bookings cannot overlap in one slot. The message names the other delivery: **Receiving slot is already booked by ...**

| Case | Allowed? |
| --- | --- |
| `DEL-501` 09:00 to 10:00 and `DEL-502` 09:30 to 10:30, both Door 1 | No |
| `DEL-501` 09:00 to 10:00 and `DEL-502` 10:00 to 11:00, both Door 1 | Yes. Bookings can touch. |
| Same times, different slots | Yes |
| Same slot and time, but one is `CLOSED` or `CANCELLED` | Yes |
| One of them has no planned end | Yes. The check needs a start and an end on both bookings. |

Always enter a planned end, otherwise the clash check cannot help you. The end must be after the start.

## Record arrival

Marking a delivery **Arrived** changes its colour in the diary. Do this on the handset with [Inbound Arrival](../handset-enquiry-print-arrival.md#inbound-arrival), or click the block and set **Status**. Then hand over to the receiver. See [Planning and arrival](planning-and-arrival.md#at-arrival).

Receipts do not update the diary status, except that a completed ASN closes itself. Set other shipments to **Closed** when nothing more is expected.

## Worked example

Door 1 has one booking from 09:00 to 10:00. A supplier rings to say `DEL-502`, with 12 pallets, will arrive at 09:30. The values are examples.

1. The supervisor drags across 09:30 to 10:30 on Door 1 and creates the shipment. It is refused because of the 09:00 booking.
2. They create it on Door 2 for 09:30 to 10:30 instead. The block reads `DEL-502` and `12 plt`.
3. The first delivery is cancelled. The supervisor sets it to **Cancelled**, then drags `DEL-502` from Door 2 to Door 1 at the same time. The move is accepted because cancelled bookings do not block a slot.

## Problems

| Problem | Likely cause |
| --- | --- |
| The new shipment buttons are greyed out | Select an empty time in a slot first |
| A delivery is missing | It has no planned start, its slot is inactive, or it is outside 06:00 to 18:00 |
| **Link existing shipment** does not list it | It already has both a slot and a start, or it is closed or cancelled. Drag or edit the existing booking instead. |
| **Unsupported inbound shipment status** | **Due** cannot be saved at present. Use **Open**. |
| Status cannot be changed from **Cancelled** | A cancelled shipment with lines cannot be reopened. Create a new one. |
| Too many bookings to fit one row | Overlaps from bookings without an end are stacked. Enter their planned ends. |

## Related guides

- [Planning and arrival](planning-and-arrival.md)
- [Shipment receipts](receiving/shipment-receipts.md)
- [ASN receipts](receiving/asn-receipts.md)
