# Traceability, quantity, containers, and follow-up

This page explains the prompts shared by PO, shipment, ASN and blind receiving.

## Traceability prompts

The handset asks only for what the product needs.

| Product setting | Prompt | Rule |
| --- | --- | --- |
| Lot tracked | **Scan or Enter Lot Code** | Cannot be blank |
| Expiry tracked | **Enter Expiry Date** | Use `YYYY-MM-DD`, for example `2027-03-31` |
| Minimum life on receipt | Shown beside the expiry prompt | A date with too few days left is rejected |
| Custom receipt attributes | One prompt for each, in the configured order | See below |
| Serial numbers captured on receipt | **Scan serial 1 of N received** | One scan for each unit |

Custom attributes can be:

- **Text:** any value, or blank when optional.
- **Date:** `YYYY-MM-DD`.
- **Number:** digits only.
- **Boolean:** **yes** or **no**, plus **skip** when optional.
- **Select:** one of the listed values, plus **skip** when optional.

Custom attributes are stored on the lot, so they need a lot-tracked product. All stock of one lot must have the same expiry date. If the date you enter differs from stock already held for that lot, the receipt is rejected. Check both labels.

Lot and expiry settings are not on the product pages. They are set through an import or the API. See [Holds and traceability](../../inventory/holds-and-traceability.md).

Use **back** to return to the product, or to the owner in blind receiving.

## Serial numbers

Set this per product in the **Serial Numbers** field on the item. Only three of the options ask for serials at receipt:

| Option | Asked at receipt? |
| --- | --- |
| Don't record | No |
| Capture on receipt | Yes |
| Capture on packing | No |
| Capture on receipt and packing | Yes |
| Track every unit in stock | Yes, and each unit becomes its own stock line |

Scan one serial for each base unit. Receiving 2 cases of 24 means 48 scans, so receive large deliveries in small quantities.

- **Undo last** removes the last scan.
- If you go **back**, choose **Keep serials**, **Undo last** or **Rescan all**.
- A serial scanned twice is refused at once.
- If the system rejects a serial, the handset asks you to scan that one again and keeps the others.

See [Serial numbers](../../inventory/serial-numbers.md).

## Quantity and UOM

The quantity prompt shows the product and the current unit. It starts with the product's default inbound unit, then its default unit, then its base unit. Choose **Change UOM** to move to the next one. If there is only one, the handset says so.

Stock is always saved in base units. For example, with 24 in a case:

| You enter | Unit shown | Saved |
| --- | --- | --- |
| 3 | Case | 72 |
| 72 | Each | 72 |
| 72 | Case | 1,728 |

**Always read the unit before you type.** The third row is the most common receiving error. PO, shipment and ASN receiving reject it if it exceeds the line, but blind receiving cannot.

The quantity must be greater than zero. A quantity that does not convert to a valid base quantity is rejected.

## Containers and locations

When the process captures an LPN, scan the label on the pallet or carton.

| Container | Result |
| --- | --- |
| New number | Created for you. In blind receiving, only if the setting allows it. |
| Empty | Accepted. In blind receiving, only if the setting allows it. |
| Holds stock in the receiving location | Accepted. The new stock is added to it. |
| Holds stock in another location | Rejected. Use another label. |

Because a new number is created without asking, a mis-scan can create an unwanted container. Scan the LPN barcode, not the product or carrier barcode beside it. Avoid mixing products or lots in one LPN unless they will be stored together.

The receiving location comes from the process setting. In blind receiving you can scan it if no default is set. One location cannot hold the same product for two owners.

## After receiving

The receipt keeps the traceability and quantity as they were received. The stock carries the same lot, expiry and container forward to putaway, picking and despatch. Check both in [Receipts and follow-up](receipts-and-follow-up.md).

## Receipt confirmation and errors

The handset submits the receipt when you complete the last step. A success message means it is saved.

- **Clear rejection:** the message gives the cause. Nothing was saved. Correct it and try again.
- **Connection failure:** the handset tries up to three times with the same submission reference. If an earlier attempt had saved, the retry returns the original receipt and does not add stock again.
- **No confirmation after three attempts:** the receipt may or may not have saved.

If there is no confirmation:

1. Stop. Do not receive the same goods again.
2. With the supervisor, check **Inbound → Receiving → Receipts**, the container and the stock.
3. If the receipt is there, carry on with the next goods.
4. If it is not there, and the network is working, receive the goods again.

Reopening the process does not resend the earlier submission. A new receipt is treated as new work, even when the product and quantity match.

Once the receipt and the goods agree, continue with [putaway](../../putaway/README.md) or the configured [inspection](../../inspections.md).

Integration maintainers should follow the [receipt retry contract](../../../components/receipt-retries.md).
