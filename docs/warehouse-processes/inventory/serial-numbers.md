# Serial numbers

A serial number identifies one physical unit. You choose for each product whether to record serials and at which point. This guide explains the choices and what each process asks for.

## Choose a capture mode

A Superuser sets **Serial Numbers** on the product. Open **Items → Items**, select the product and choose **Edit Item**.

| Option | Value | Use it when |
| --- | --- | --- |
| **Don't record** | `NONE` | Serials do not matter. |
| **Capture on receipt** | `IN` | You need to know which serials arrived on a delivery. |
| **Capture on packing** | `OUT` | You need to know which serial went to which customer, for example for warranty. |
| **Capture on receipt and packing** | `IN_OUT` | You need both, but not the serial at each location. |
| **Track every unit in stock** | `FULL` | You need to know where every serial is at all times. |

`FULL` gives the most detail and needs the most scanning. Each serial becomes its own stock line of one unit. The other modes keep stock as ordinary quantities.

## What each process asks for

| Process | `IN` | `OUT` | `IN_OUT` | `FULL` |
| --- | --- | --- | --- | --- |
| Receive goods or a return | Every unit | Nothing | Every unit | Every unit |
| Put away, move or replenish | Nothing | Nothing | Nothing | Nothing |
| Pick | Nothing | Nothing | Nothing | Every unit |
| Close a carton at the packing bench | Nothing | Every unit | Every unit | Only units with no serial yet |
| Count a location | Quantity | Quantity | Quantity | Every unit |
| Direct write-off or found stock | Nothing | Nothing | Every unit | Every unit |

Two exceptions are worth knowing:

- If a location holds packed cartons whose contents have serials, a count asks for serials for that product whatever its mode.
- Stock moved to or from suspense is recorded by quantity.

## Scan serials on the handset

1. After you enter the quantity, the handset asks for **Scan serial 1 of 3** and so on.
2. Scan each unit once. The number goes up after each accepted scan.
3. If you scan the wrong unit, choose **Undo last** and continue.
4. If you go back to a set you have already scanned, choose **Keep serials**, **Undo last** or **Rescan all**.

If the same serial is scanned twice, the handset says it has already been scanned. If the server rejects a serial, the handset asks you to rescan that unit and shows the old value.

### What counts as a valid serial

- It has 1 to 50 printable characters.
- Capital and small letters are treated as the same serial. `ab12` and `AB12` match.
- You can scan a plain serial barcode or a GS1 barcode. From a GS1 code, the system takes the serial in field (21). If the code also holds a product number in field (01), it must match the product you are working on.
- The same serial cannot be on hand twice for one product. Two different products can use the same serial.

## Receipt

You scan one serial for each unit you receive. Received units are counted in base units, so a case of 12 needs 12 scans.

- For `IN` and `IN_OUT`, the serials are saved on the receipt. The stock is an ordinary quantity. You cannot tell from the stock which unit is in which location.
- For `FULL`, the receipt creates one stock line for each serial.

If the advance shipping notice lists serials, an unexpected serial is refused on a standard installation. Set the goods aside and ask the supervisor to check the delivery. See [receiving](../inbound/README.md).

## Pick

Only `FULL` products ask for serials when you pick. Scan each unit as you take it.

The system reserves particular serials, but the shelf may present a different unit first. If you scan another serial of the same stock in the same location that nobody else has reserved, the system swaps it for you. If the serial is reserved for another order, the pick is refused unless the administrator allows exchanges for that process. Put the unit back and take another one.

Units that had no serial, because the product was changed to `FULL` later, take the serial you scan.

## Carton close

At the [packing bench](../outbound/packing.md), closing a carton asks for each serial still needed. The dialog shows which unit to scan.

For `IN_OUT`, the system also checks that the serial was received here. It stops the close if the serial is unknown, already shipped or already written off. Check the unit first. A supervisor can enter a reason and choose **Supervisor override** if the goods are right and the record is wrong. If some of the stock was received before serials were recorded, the check gives a warning instead.

For `FULL`, the serials scanned at picking stay with the units. You only scan units that have none.

## Count

For a `FULL` product, scan every unit you find, then choose **Done**. The handset then asks for the number of units without a readable serial. If the total is lower than expected, it asks you to confirm.

| Result | Meaning | What a committing count does |
| --- | --- | --- |
| `MATCHED` | The serial was expected here | Nothing |
| `STAMPED` | A unit on record had no serial | Saves the serial on that unit |
| `MISPLACED` | The serial is on record in another location | Moves it to this location |
| `FOUND` | The serial was not on hand anywhere | Adds one unit |
| `MISSING` | An expected serial was not scanned | Removes one unit |

A check count shows the same results but changes nothing. Found and missing serials are posted directly, not through suspense. A misplaced serial that is allocated or in a packed carton cannot be moved by the count. Resolve that work first.

### Worked example

Location `D01` (an example) should hold serials `S1`, `S2` and `S3`. You scan `S1`, `S2` and `S9`. `S9` is on record in `D05`, unallocated.

- `S1` and `S2` are `MATCHED`.
- `S9` is `MISPLACED` and moves from `D05` to `D01`.
- `S3` is `MISSING` and is removed.

`D01` still holds 3 units: `S1`, `S2` and `S9`. The warehouse total falls by 1. Look for `S3` before you submit, because a missing serial is written off at once.

## Write-off and found stock

Use [Inventory Adjustment](adjustments.md). For a direct change to an `IN_OUT` or `FULL` product, scan each unit you remove or add. If you choose **Move to suspense**, no serials are asked for. For `FULL` stock, prefer a direct change when you know which unit is lost, so that the serial record is right.

## Returns

**Receive Return** uses the same scans as other receipts. Units in `IN`, `IN_OUT` and `FULL` products are scanned one by one.

The system does not check that a returned serial was shipped from this warehouse or belongs to that customer's order. Compare the unit with the original order before you accept it. See [customer returns](../returns/README.md).

## Find a serial

1. Open **Stock → Inventory → Inventory By Product** or **Inventory By Location**.
2. Click the number in the **Serials** column. **Serials On Hand** opens.
3. Filter by location, container or serial. The page shows up to 1,000 serials for the product, with location, container, condition, receipt, expiry and whether each is allocated.

This page covers serials that are saved on stock now: `FULL` units and the contents of packed cartons. It does not list `IN` or `IN_OUT` serials that are saved only on a receipt. To see those, open the receipt's **Received Attributes**.

There is no platform page for the history of one serial. Integrators can use the API:

| Request | Returns |
| --- | --- |
| `GET /api/serials/{product_id}/{serial}` | The status and history of one serial |
| `GET /api/serials/{product_id}` | How many units have a serial and how many do not |

The status is `ON_HAND`, `IN_WAREHOUSE`, `SHIPPED`, `REMOVED` or `UNKNOWN`. `IN_WAREHOUSE` means the serial was received here but its exact location is not recorded.

## Change the mode of a product

You can change the mode while stock is on hand.

**To Track every unit in stock:** existing units have no serial. They gain one when they are picked, packed or counted. To finish the change quickly, do a committing count of every location that holds the product and scan every unit. Do this when the locations are quiet.

**From Track every unit in stock:** a scheduled job, **Clear Serials After Leaving FULL**, removes serials from loose stock and stock not yet packed. Packed cartons keep theirs. Check **Serials On Hand** first and export it if you need a record.

Other changes affect the next receipt or carton. They do not add serials to past receipts.

## Kits

The **Record Work Order Completion** page has no serial fields. If the finished product records serials on receipt, or a component uses `IN_OUT` or `FULL`, record the completion through the API. See [kits and work orders](../kitting.md#limits).

## Problems and what to do

| Problem | What to do |
| --- | --- |
| **Serial … is already on hand** | Check whether you scanned the unit twice or whether it was received before. Count the other location if the unit is really here. |
| **Serial … has already been scanned.** | Scan the next unit. If two units carry the same serial, set them aside for the supervisor. |
| The serial label is damaged | Set the unit aside. For a `FULL` count, include it in the quantity without a serial. |
| A pick is refused because the serial is reserved elsewhere | Take a different unit, or ask the supervisor to check the other order. |
| The carton will not close | Check the serial shown in the message, rescan the unit, or ask for a supervisor override. |
| A quantity count is refused for a `FULL` product | Count it by scanning serials. |

## Related guides

- [Counts, adjustments, and reconciliation](counting-and-reconciliation.md)
- [Adjust stock](adjustments.md)
- [Prepare products](../../user-guide/master-data.md)
