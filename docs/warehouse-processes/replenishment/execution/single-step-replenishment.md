# Replenishment task execution

Operatives carry out replenishment on the handset through **Replenish → Single Step Replenish**. The entry may show as **Single Step Replen**. The handset gives you the next task. You cannot choose a different product or destination.

## Before you start

- The supervisor has released replenishment work.
- You have the equipment to reach the source location.
- You know whether you should work in one area only.

## Handset steps

1. Open the process. If your site uses areas or a starting location, choose the area or scan where you are.
2. The handset gives you a task. If you have one in progress, it returns to that one. If it shows **No move tasks found**, there is nothing waiting for you.
3. Go to the source location and scan it at **Scan From Location**.
4. Scan the product at **Scan Product**.
5. Read the product, destination and recommended quantity. Enter the quantity you are taking.
6. If you enter less than recommended, confirm that you want to finish the task short. See [quantity differences](#quantity-differences).
7. Take the stock to the destination and scan it at **Scan To Location**.
8. Wait for **Replenishment successful**. The handset then looks for the next task.

You can go back a step at any time before the destination scan. If you go back from the first step, the task is released for someone else.

The task gives you the destination. If you cannot use it, go back, release the task and tell the supervisor.

### Which task comes first

The handset gives you work you already started, then the highest priority, then the best walking order. A supervisor can change the priority in **Move Tasks → Open Replenishments**.

When a request needs stock from several places, each source location or container is a separate task. Two workers can do them at the same time, and both arrive at the same destination.

### Worked example

The task asks you to take 24 units from `R05` to `P01` (example locations). `P01` holds 6.

1. You scan `R05` and the product, and enter 24.
2. You scan `P01`.
3. `R05` goes down by 24 and `P01` goes up to 30. The reservation is gone and the task is complete.

## Quantity differences

**You cannot take more than the task asks for.** If you have a full case that holds more than the task quantity, take only the planned amount, or ask the supervisor to change the maximum level for next time.

You can take less, for example because the source has less than expected:

1. Enter the quantity you really have.
2. At **Quantity smaller than recommended**, choose yes.
3. Choose a reason if the handset asks for one.
4. Scan the destination.

The handset shows **Replenishment finished short** and says how many units are held. This is what the system does:

- It moves the quantity you entered and marks the task as short.
- It holds the rest of that source stock so that no other work uses it.
- It raises a count of the source location. The count's reference begins `SHORT REPLEN COUNT`.

For example, the task was for 24 but you found only 18. You move 18. The system still shows 6 units of that stock in the source, so it holds them. The count finds none, removes them and ends the hold.

The missing units are not added to another task. If the pick location is still below its minimum, or orders still need stock, the next generation run can create new work from another source.

Finish short only when the stock is not there. If you only need to stop, go back and release the task.

## Completion behavior

Stock moves in the system only when you scan the destination and see the success message. Before that, the source still shows the full quantity. If you put the goods on the shelf and leave the task open, pickers cannot use them.

If the connection fails at the last step, check the destination with **Other → Inventory → Stock Enquiry** or ask the supervisor to check the task before you repeat it.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| **No move tasks found**, but work is waiting | Check that you chose the right area. The supervisor checks that the task is released and not assigned to someone else. |
| The source scan is refused | You are at the wrong location, or the label is wrong. The prompt shows the expected location. |
| The product scan is refused | Check that you have the right goods. The item may need a barcode added. |
| The source is empty | Do not take stock from another place. Enter `0`, confirm, and scan the destination to finish the task short. The system raises a count of the source. |
| The destination is full | Release the task before you scan the destination. The supervisor reviews the maximum level. |
| The destination has an IN lock | The supervisor checks the [lock](../../inventory/holds-and-traceability.md). |
| **Set under_replenishment_reason_type before capturing under-replenishment reasons.** | You cannot finish short until an administrator corrects the settings below. |

## Settings

An administrator changes these for **Single Step Replen** in **Admin → Handset Apps**.

| Setting | Standard value | Effect |
| --- | --- | --- |
| `require_from_location_scan` | On | Scan the source to confirm it. |
| `require_product_scan` | On | Scan the product to confirm it. |
| `require_to_location_scan` | On | Scan the destination to confirm it. |
| `prompt_for_area` | Off | Ask which area to work in. |
| `default_area` | Blank | Always work in this area. |
| `require_start_location_scan` | Off | Scan a starting point so that nearby work comes first. |
| `capture_under_replenishment_reason` | On | Ask for a reason when a task is finished short. |
| `under_replenishment_reason_type` | Blank | The reason code type to choose from. |

**Check the last two before you go live.** A standard installation asks for a reason but has no reason type set, so workers cannot finish a task short. Either set a type, such as `SHORT_PICK`, or turn the reason off. See [reason codes](../../inventory/adjustments.md#reason-codes).

Keep the three scans on. They stop stock being recorded in the wrong place. The `allow_over_replenish` setting has no effect.

## Related guides

- [Replenishment overview](../README.md)
- [Counts, adjustments, and reconciliation](../../inventory/counting-and-reconciliation.md)
- [Exception handling](../../exceptions.md)
