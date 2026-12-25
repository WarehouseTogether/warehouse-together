# Container picking

Container Picking links totes to a trolley, then guides the picker around the warehouse. Each tote holds one order or part of one order. This guide is for pickers.

You need a trolley, enough empty totes, and a released wave.

### Set up the trolley

1. Open **Pick → Container Picking** on the handset.
2. Scan an unused trolley.
3. Scan each tote. The handset links the next pick task to it and shows how many tasks are assigned.
4. Select **Complete (No More Totes)** when you have enough. The installed limit is 10.

Each tote takes the highest-priority task, then the oldest. As installed, an unknown tote barcode creates the tote. Existing totes must be empty, the right type, and not in use.

If the trolley already has work, the handset carries on from where it stopped. [Bulk and trolley picking](../../bulk-and-trolley-picking.md#trolley-and-tote-problems) lists the setup messages.

### Pick the work

The handset gives one walking route for the whole trolley. You may pick for tote 3, then tote 1, then tote 3 again.

| Step | The screen shows | What you do |
| --- | --- | --- |
| 1 | **Scan Location** and the location | Go there and scan it. |
| 2 | **Scan Item Barcode** and the description | Scan the product code or any of its active barcodes. |
| 3 | **Pick … into** and the tote | Count the units and enter what you picked. |
| 4 | A list of reasons, if the quantity is short | Choose **Damaged Item** or **Not Enough**. |
| 5 | **Place in tote … and scan** | Put the goods in that tote and scan it. |

Some products also ask you to scan each serial number. Your site can turn off some of the scans.

The pick is saved when it completes, after the tote scan. The units are then recorded in the tote.

### Drop the totes

1. When every pick is done, the screen shows **Drop … at staging** for each tote that has stock in it.
2. Take the tote to the staging location and scan it. The installed location is `PACK_IN`.
3. When the last tote is dropped, you are logged off the trolley.

A tote with nothing picked into it does not need dropping. If you leave before the drop is finished, scan the trolley again to resume.

### Example

You scan trolley `TR-04` and totes `T1`, `T2` and `T3`. These are example codes.

| Stop | Location | Pick |
| --- | --- | --- |
| 1 | `A01` | 2 into `T1` |
| 2 | `A01` | 1 into `T3` |
| 3 | `B07` | 4 into `T2` |
| 4 | `C02` | 3 into `T1` |

At staging, `T1` holds 5 units, `T2` holds 4 and `T3` holds 1. That is 10 units, the same as the four picks.

### Leave a pick

Choose the exit option. The handset asks "This will exit picking and drop the trolley. Are you sure?"

- Tasks you have not touched go back to the queue for anyone. Take their totes off the trolley.
- Tasks you have partly picked stay with that tote and trolley. Scan the same trolley to finish them.

Tell the supervisor if the trolley still has picked goods on it.

### Messages

| Message | What to do |
| --- | --- |
| "Wrong Location Scanned!" | Check the location on the screen and scan again. |
| "Wrong Barcode Scanned." | Check the goods. If they are right, ask for the barcode to be added to the product. |
| "Cannot Overpick - Please check quantity" | Count again and put the extra units back. |
| "Quantity must be a whole number" | Enter whole units. |
| "Error - Wrong Tote Scanned" | Move the goods to the tote on the screen, then scan it. |
| "This pick has changed. Reloading your tasks." | Read the new instruction before you pick. |
| "This location is held until it is counted …" | Tell the supervisor. A count must be finished first. |

## Next step

Give the staged tote IDs, and any shorts, to the packer. Continue to [Packing](../../packing.md). For shorts, unpicking and settings, see [Picking](../../picking.md).
