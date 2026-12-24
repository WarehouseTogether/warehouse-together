# Stock enquiry, label reprinting and inbound arrival

These three handset processes answer everyday questions without leaving the floor: what is this, can I have a new label, and has the delivery arrived. All warehouse roles can use them on a standard installation. Your menu depends on your role and your site's setup.

| Process | Menu | Changes anything? |
| --- | --- | --- |
| **Stock Enquiry** | **Other → Inventory → Stock Enquiry** | No |
| **Print / Reprint Label** | **Other → Print / Reprint Label** | Adds a print job only |
| **Inbound Arrival** | **Inbound → Receive → Inbound Arrival** | Changes the delivery status |

## Stock Enquiry

Use it to see what the system has recorded for a product, location or LPN.

1. Open **Other → Inventory → Stock Enquiry**.
2. At **Scan SKU, location or LP**, scan the label. You can use a product barcode.
3. If the scan matches more than one record, choose the right one from the list. This can happen when two products share a barcode, or when a location and a container have the same ID.
4. Read the stock records. The handset shows four at a time.
5. Use **Next** and **Previous** to see more, **Refresh** to load the figures again, or **Scan again** for a different label.

Each record shows the details that apply: product, quantity in base units, allocated and unallocated quantity, location, LPN or loose stock, owner, lot, expiry and receipt. Stock waiting for a count shows as **Held (pending count)**.

### Look inside a container

A container enquiry shows the stock directly in that container. Choose **Child LPs** to open the containers inside it, and **Back** to return. An outer container can show no stock of its own while the containers inside it are full.

### Read the result

Suppose a location shows 24 units, with 6 allocated and 18 unallocated.

- You should be able to count 24 units on the shelf. The 6 allocated units have not been picked yet.
- If you count 22, tell Stock Control. Do not correct it by moving stock.

Unallocated does not always mean available. The location may be locked, or the stock may be damaged. The enquiry does not show the stock condition. Check **Stock → Inventory → Stock Conditions** on the platform if you are not sure.

## Print / Reprint Label

Use it to replace a damaged or missing label. The product, location or container must already exist. Printing does not create a container or receive stock.

1. Open **Other → Print / Reprint Label**.
2. At **Choose label to print or reprint**, choose the label.
3. Scan or enter each value the label asks for, such as the container ID. The handset checks that a container, location or product exists.
4. At **Choose label printer**, choose the printer nearest to you.
5. Enter the number of copies, from 1 to 20 on a standard installation.
6. Check the summary, then choose **Print**. Choose **Back** to change something.
7. **Label queued** shows the job number, printer and copies. Collect the label.
8. Scan the new label with **Stock Enquiry** before you rely on it. Remove or cover the old one.

**Label queued** means the job was accepted. It does not prove that a label came out. If the handset says the result is unconfirmed, check the printer before you print again, because the job may already exist. An administrator can see jobs in **Admin → Printing → Print Queue**.

This process prints labels only. Documents are printed from the platform. See [labels and printers](../user-guide/admin/labels-and-printers.md).

## Inbound Arrival

Use it when a vehicle arrives, so that the office can see the delivery is on site.

1. Open **Inbound → Receive → Inbound Arrival**.
2. At **Scan inbound delivery reference or ID**, scan or enter the reference from the paperwork or booking.
3. Check that the delivery and receiving slot match the vehicle.
4. Choose **Confirm arrival**, or **Back** to cancel.
5. The delivery status changes to `ARRIVED`.

This records arrival only. It does not receive goods, move stock or complete putaway. The next step is [receiving](inbound/README.md).

| Current status | What happens |
| --- | --- |
| `OPEN` or `DUE` | You can confirm arrival. |
| `ARRIVED` | The handset tells you it has already arrived. Nothing changes. |
| Any other status | The handset does not change it. Ask the supervisor. |

The handset checks the status again just before it saves. If someone changed it in the meantime, the update stops. Read the new status before you continue. If the connection drops, the handset checks whether the arrival was saved. It does not send it a second time.

See [plan inbound work](inbound/planning-and-arrival.md) and the [goods-in diary](inbound/goods-in-diary.md) for bookings and later statuses.

## Movement scope

None of these processes moves stock. To move it, use:

- [Move Container](inventory/movement/move-container.md) for a whole container;
- [Move Loose](inventory/movement/move-loose.md) for part or all of a loose quantity; or
- [Bin to Bin Move](inventory/movement/README.md#move-everything-in-a-location) for everything in a location.

The handset cannot take a loose quantity out of a container or add one to it with these moves.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| The enquiry finds nothing | Check the label for damage and scan again. If it is a product barcode, ask an administrator to add it to the item. |
| The figures do not match the shelf | Refresh once, then ask Stock Control to [count the location](inventory/counting-and-reconciliation.md). |
| A label or printer is missing from the list | An administrator checks that it is active and allowed for this process. |
| The value is refused when you print | The record must exist, and the value must not contain `^` or `~`. |
| The delivery is not found | Check the reference with the office. The delivery must be on the system before you can confirm it. |
| The delivery cannot be confirmed | Its status is not `OPEN` or `DUE`. The supervisor checks it on the platform. |

## Settings

An administrator changes these for **Print / Reprint Label** in **Admin → Handset Apps**.

| Setting | Standard value | Effect |
| --- | --- | --- |
| `allowed_label_pages` | Blank | Comma-separated label page names. Blank offers every active label. |
| `max_copies` | `20` | Most copies in one request. |

Blank gives everyone who can open the process every active label. Set a list if some labels are only for certain staff.

## Related guides

- [Handset operations](../user-guide/handset-operations.md)
- [Inventory overview](inventory/README.md)
- [Set up handset processes](../user-guide/admin/handset-processes.md)
