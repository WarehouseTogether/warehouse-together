# Counts, adjustments, and reconciliation

A count compares what is on the shelf with what is on record. **Stock Control** requests counts, investigates differences and owns their final resolution. On a standard installation, Shift Manager, Stock Control and Superuser can count on the handset. Operatives do not have the count process unless an administrator gives it to them.

Use this guide when the recorded quantity may be wrong. If you know exactly what was lost or found, [adjust the stock](adjustments.md) instead.

## Inspect stock first

1. Open **Stock → Inventory → Inventory By Location** and note the quantity, allocated quantity and **Held (pending count)**.
2. Open **Stock Conditions → All Stock** if you need the owner, lot or receipt.
3. Open **Inventory Transactions** and look for recent receipts, moves, picks and adjustments.

A reservation is part of on-hand stock, not an additional quantity. Count allocated units if they are still in the location.

Do not combine different owners, lots or conditions when you resolve a difference. Pause receiving, picking and movement at the location while you count. If stock changes during a committing count, the handset asks you to cancel and count again.

## Choose the count mode

An administrator sets `count_mode` for the **Location Count** process.

| Installed mode | Result |
| --- | --- |
| `COUNT_CHECK` | Records expected, counted and variance quantities without changing stock. This is the default. |
| `COUNT` | Corrects the location to what you counted. Differences go to suspense for investigation. Needs `reason_code` to be set. |

A check count does not turn into a committing count and does not wait for approval. If it finds a difference, the system raises a separate committing count task for the location, or reuses one that is already open. The handset shows its number as **Follow-up COUNT task**.

The other choice is `work_mode`:

| Work mode | How the counter gets a location |
| --- | --- |
| `ad_hoc` | The counter scans any location. This is the default. |
| `task_queue` | The handset gives out requested counts, highest priority first. |

**Set this up before you rely on requested counts.** Requests from the platform, short picks and check counts with a difference all create committing count tasks. The handset gives these out only from a process with `count_mode` set to `COUNT` and `work_mode` set to `task_queue`. A standard installation runs ad hoc check counts, so the tasks stay in the queue until an administrator changes the settings or adds a second Location Count process in **Admin → Handset Apps**.

## Request a count

1. Open **Stock → Counts → Count Task Queue** and choose **Request Count**.
2. In **Count**, choose what to count:

| Choice | Fill in |
| --- | --- |
| **One location** | **Location** |
| **A run of locations** | **Location** and **To location** |
| **Everywhere an item is stored** | **Item** |

3. Set **Priority**. The default is 50 and higher numbers are done first.
4. Add a **Note** if it helps the counter, then submit.

The message tells you how many counts were added and how many locations were already waiting. One request can cover up to 200 locations. Split a larger area into several requests.

Each count appears in the queue with its status, priority, location and assigned user. **Cancel Count** removes one that has not been started. You cannot cancel a count that was raised by a short pick and is holding stock, because the count is what releases that stock.

## Count a complete location

1. Open handset **Other → Inventory → Location Count**. Confirm with the supervisor which count mode is installed.
2. Scan the requested queued location, or scan the location for an ad hoc count. If the handset shows **No count tasks found**, nothing is waiting for this process.
3. Choose **Add loose stock** or **Add container stock**. For a container, scan it.
4. Scan the product. Answer the owner, receipt, lot and expiry prompts if they appear. Enter the condition code, or leave it blank for `GOOD`.
5. Enter the counted quantity. For products tracked by serial, scan each unit instead. See [serial numbers](serial-numbers.md#count).
6. Repeat for every product, container, lot and condition in the location. The handset shows what it has captured.
7. Choose **Finish** and read the summary. For a committing count, the handset warns you about recorded stock you have not counted, because it will be written off from this location.
8. Submit, or go back to add what you missed.
9. Read the result: lines counted, matches, variances and whether adjustments were posted.

This is a whole-location count: expected stock you leave out is treated as counted zero. Do not submit part of a shelf or one product as a complete count. If the location really is empty, choose **Finish** without any lines and confirm it.

If the submission fails, the handset keeps your lines. Choose **Finish** to try again, or **Cancel** to leave. Cancelling a requested count puts it back in the queue.

## Read the result

Open **Stock → Counts → Count History** to see each submission, then **View Lines**. **Count Variances** lists the lines that differed.

### Worked example

Location `B02` (an example) has these records:

| Product | Expected | Counted | Variance |
| --- | --- | --- | --- |
| Product A | 24 | 24 | 0 |
| Product B | 10 | 7 | -3 |
| Product C | 0 | 2 | +2 |

The submission shows 34 expected, 33 counted and a variance of -1. Look at the lines, not the total: there are two separate problems.

- After a **check count**, stock is unchanged. A committing count task is raised for `B02`.
- After a **committing count**, `B02` shows A 24, B 7 and C 2. Suspense shows +3 for product B and -2 for product C. If suspense already held some of product C, that stock is used first.

## Counts raised by short picks and replenishment

When someone picks less than planned, or finishes a replenishment short, the system holds what is left of that stock line and raises a committing count. The units show as **Held (pending count)** and are not given to other orders.

The count has a reference beginning `SHORT PICK COUNT` or `SHORT REPLEN COUNT`. A committing count releases the hold and corrects the quantity. A check count releases it only if everything matches. Give these counts priority, because good stock may be waiting behind them.

## Resolve suspense

A committing count corrects the location. It does not explain the difference. The balance waits in suspense until someone investigates.

| Balance on the workbench | What it means | **Pending Disposition** |
| --- | --- | --- |
| Positive | Recorded stock that was not found | `CONFIRMED LOSS` |
| Negative | Stock found that was not on record | `CONFIRMED GAIN` |

1. Open **Stock → Inventory → Suspense Workbench** and inspect the exact stock line, its **Last Movement** and the related count.
2. Investigate whether the stock is elsewhere, missing, or was counted incorrectly. Check nearby locations, open totes and recent putaway.
3. If you find it, count the location where it now is with a committing count, or [increase the stock](adjustments.md) with **Reconcile with suspense**. Either one uses the suspense balance.
4. If the loss or gain is confirmed, select the line and choose **Resolve Selected Balance**.
5. On **Resolve Suspense Balance**, check the product, owner, container, receipt, lot, expiry, **Current Suspense Quantity** and **Adjustment to Post**.
6. Choose the **Adjustment Reason**. A loss needs a reason for decreases and a gain needs one for increases. The list shows every active reason, so the wrong type is refused when you post.
7. Choose **Post Inventory Adjustment** and confirm, only when that exact balance is approved for clearing.
8. Check that the balance has gone and that **Inventory Transactions** shows the entry.

The form posts the opposite of the balance. In the example above, clearing product B posts -3 and clearing product C posts +2. It does not move found stock to its real location. If the balance has changed since you opened the form, refresh and look again.

Keep investigation and approval references in your site's own records.

## Make an inventory adjustment

Use handset **Other → Inventory → Inventory Adjustment** when you know the cause and the quantity. Check whether the handset asks for a **quantity change** or a **stock count** before you enter a number: a change of `-2` means remove two, while a count of `8` means eight were found in the selected scope.

`DIRECT` posts a gain or loss at once. `SUSPEND` uses suspense. [Adjust stock](adjustments.md) covers the steps, reason codes, reserved stock and settings.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| **No count tasks found**, but the queue has counts | The administrator checks `count_mode` and `work_mode`. See [choose the count mode](#choose-the-count-mode). |
| **Set reason_code before using count_mode COUNT.** | The administrator sets a reason linked to both increases and decreases, such as `COUNT`. |
| **Stock changed during counting. Cancel and recount the location.** | Stop other work at the location, cancel and count again. |
| The location holds more than one condition | Give the condition code on every line. |
| A count cannot be cancelled | It has been started or finished, or it is holding stock after a short pick. Complete it. |
| The connection failed during submission | Check **Count History** for the location before you count again. |

## Completion checks

Compare physical stock, on-hand stock, allocations, count variances and suspense. Give every unresolved difference an owner and a follow-up date. Tell the shift manager about corrected availability so that affected orders can be checked. Use [exception handling](../exceptions.md) for interrupted submissions and repeated shortages.

## Related guides

- [Adjust stock](adjustments.md)
- [Serial numbers](serial-numbers.md)
- [Location locks and traceability](holds-and-traceability.md)
- [Set up handset processes](../../user-guide/admin/handset-processes.md)
