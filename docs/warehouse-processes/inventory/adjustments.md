# Adjust stock

An adjustment changes the recorded quantity because you know what happened: a unit was broken, lost or found. Shift Manager, Stock Control and Superuser can adjust stock on a standard installation. Operatives report the difference to one of them.

If you are not sure how much is there, [count the location](counting-and-reconciliation.md) instead. If the stock exists but is damaged, [change its condition](stock-conditions.md) until you decide to write it off.

## Before you start

- Check the location, product, container, owner and lot on **Stock → Inventory → Inventory By Location** and **Stock Conditions**.
- Check **Inventory Transactions** for a recent move or pick that explains the difference.
- Agree the reason and get any approval your site requires. The system does not have an approval step for adjustments.
- Check the location is not locked. An OUT lock stops decreases and an IN lock stops increases.

## Adjust stock on the handset

These steps use the settings of a standard installation. Your site may skip or add prompts.

1. Open **Other → Inventory → Inventory Adjustment**.
2. At **Scan Adjustment Location**, scan the location.
3. At **Choose stock scope**, choose loose stock or container stock. For a container, scan it.
4. At **Scan Product**, scan the product.
5. Answer the owner, receipt, lot and expiry prompts if they appear. At the stock condition prompt, enter the condition code or leave it blank for `GOOD`.
6. At **Choose adjustment direction**, choose **Increase** or **Decrease**.
7. At **Enter Adjustment Quantity**, enter the number of units to add or remove. This is the change, not the new total.
8. At **Select Reason Code**, choose the reason.
9. For a decrease, choose how to handle the shortage: **Direct adjustment** or **Move to suspense**. See [direct or suspense](#choose-direct-adjustment-or-suspense).
10. Scan serial numbers if the product needs them. See [serial numbers](serial-numbers.md).
11. At **Confirm Inventory Adjustment**, check the current quantity, change, reason and stock lines. Confirm, or go back to correct an entry.
12. Wait for **Inventory updated**. The handset then keeps the location so you can adjust another product there.

If the connection fails at the last step, check **Inventory Transactions** before you try again. The change may already be saved.

### Worked example: write off two broken units

Location `A01` (an example) holds 10 loose units of a product, with none allocated.

1. Choose **Decrease** and enter `2`.
2. Choose reason `DAMAGE` and **Direct adjustment**.
3. The confirmation shows 10 on hand and a change of -2. Confirm.

`A01` now shows 8 units. **Inventory Transactions** has one `ADJUSTMENT` entry with a quantity change of -2 and reason `DAMAGE`. Nothing is left to resolve.

## Choose direct adjustment or suspense

| Choice | Use it when | Result |
| --- | --- | --- |
| **Direct adjustment** | The loss or gain is confirmed | The stock total changes at once. |
| **Move to suspense** | Stock is missing but may turn up | The units leave the location and wait in suspense. The product total does not change yet. |
| **Reconcile with suspense** | You found stock that may already be in suspense | Matching suspense stock is put back first. Anything beyond that is added to the location and balanced by a negative quantity in suspense. |

On a standard installation, increases post directly without asking. An administrator can enable the choice for increases with `surplus_mode`.

### Worked example: missing stock that turns up

1. A location should hold 12 units but you find 9. Decrease by 3 and choose **Move to suspense**. The location shows 9 and suspense shows 3. The product total is still 12.
2. If the 3 units are found, put them away and increase the stock there with **Reconcile with suspense**. Suspense returns to 0 and the total stays 12.
3. If they are not found, clear the 3 units on the **Suspense Workbench**. The total becomes 9.

Follow [resolve suspense](counting-and-reconciliation.md#resolve-suspense) for the steps in the workbench.

## Adjust stock that is reserved

A decrease uses stock in this order:

1. Units held after a short pick are released.
2. Free units are taken.
3. If that is not enough, units allocated to orders are taken back. Their unfinished pick tasks are reduced or cancelled, and the order lines go back for allocation.

Units that are already picked or packed are never taken. The handset reports **Cannot reduce stock that has been picked or packed**. Correct the pick or pack first.

For example, a location holds 10 units: 7 allocated and 3 free. You write off 5. The 3 free units go first, then 2 allocated units. The location shows 5 on hand, all allocated, and the affected order line needs 2 more units from elsewhere. Tell the shift manager, and check **Pick → Allocation → Allocation Queue**.

## Reason codes

Every adjustment on a standard installation needs a reason code. The code must be linked to the type of change.

| Type | Used for |
| --- | --- |
| `ADJUSTMENT_POSITIVE` | Increases and confirmed gains |
| `ADJUSTMENT_NEGATIVE` | Decreases and confirmed losses |
| `LOCATION_LOCK` | Location locks |
| `SHORT_PICK` | Short picks |

A new installation includes these codes:

| Code | Can be used for |
| --- | --- |
| `COUNT` | Increases, decreases, location locks |
| `DAMAGE` | Decreases, location locks, short picks |
| `FOUND` | Increases |
| `LOST` | Decreases |
| `SHORT_PICK` | Short picks |

### Add a reason code

A Superuser does this:

1. Open **Configuration → Reason Codes → Reason Codes** and choose **Create Reason Code**.
2. Enter **Reason Code** and **Description**, and leave **Active** on. Save.
3. Open **Reason Code Usage** and open the usage category the code belongs to, such as `ADJUSTMENT_NEGATIVE`.
4. Choose **Add Reason Code** and select the new code.
5. Start an adjustment on the handset and check the code is in the list.

To retire a code, choose **Edit** and turn off **Active**. Past transactions keep it. A code that is active but not linked to a usage category does not work for that kind of change.

## Check the result

1. Open **Inventory By Location** and check the new quantity and the **allocated** quantity.
2. Open **Inventory Transactions** and check the user, reason and quantity change.
3. If you used suspense, find the balance on the **Suspense Workbench** and record who will investigate it.

| Change type | Meaning |
| --- | --- |
| `ADJUSTMENT` | A direct increase or decrease |
| `SUSPENSE_MOVE` | Stock moved between a location and suspense |
| `RECONCILIATION_ADJUSTMENT` | Found stock added and balanced by a negative quantity in suspense |

There is no undo button. To reverse a mistake, post the opposite adjustment with a suitable reason.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| **Requested decrease exceeds stock on hand for this scope.** | Check loose or container, owner, lot and condition. You may have chosen the wrong stock line. |
| The stock has been picked or packed | The supervisor corrects the pick or pack. Then adjust what remains. |
| The location is locked | Stock Control checks why, then releases the lock or waits. See [location locks](holds-and-traceability.md). |
| A reason code is missing from the list | A Superuser checks that it is active and linked to the right usage category. |
| The location already holds this product for another owner | Put the stock in a different location. A location can hold one owner for each product. |
| A serial is rejected | Check the unit and see [serial numbers](serial-numbers.md#problems-and-what-to-do). |

## Settings

An administrator changes these for the **Inventory Adjustment** process in **Admin → Handset Apps**.

| Setting | Standard value | Effect |
| --- | --- | --- |
| `entry_mode` | `quantity_change` | Ask for a change, a `counted_quantity`, or offer both with `prompt_each_time`. |
| `selection_mode` | `FEFO` | Which stock line a decrease uses first: `FEFO`, `FIFO`, `LIFO`, `LEFO`, or `STRICT` for an exact match. |
| `shortage_mode` | `prompt_each_time` | `never_suspend` always posts directly. `always_suspend` always uses suspense. |
| `surplus_mode` | `direct_adjustment` | `reconcile_with_suspense` always checks suspense. `prompt_each_time` asks. |
| `container_scope_mode` | `select_each_time` | `loose_only` hides containers. `required` always asks for one. |
| `always_prompt_reason_code` | On | Ask for the reason each time. |
| `confirm_before_submit` | On | Show the confirmation screen. |
| `show_inventory_breakdown` | On | Show stock lines in the confirmation. |
| `reuse_location_between_adjustments` | On | Keep the location for the next product. |
| `allow_create_container_if_missing` | Off | Allow an unknown container ID to be created. |

In count entry, the number you enter is what is in the chosen product and scope, not the whole location. For a whole location, use [Location Count](counting-and-reconciliation.md#count-a-complete-location).

The suspense location comes from `inventory_adjustment_suspense_location_id` in **Admin → Global Settings → Parameters**. A new installation uses `SUSPENSE`.

Integrators can post adjustments with `POST /api/inventory/adjust`.
