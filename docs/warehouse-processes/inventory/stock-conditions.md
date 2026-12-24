# Stock conditions

A stock condition records whether stock is good, damaged or waiting for a decision. Shift Manager, Stock Control and Superuser use conditions to stop stock being used for orders without moving it or changing its quantity.

Each stock line has one condition. Location locks apply separately, so stock can be good and still sit in a locked location.

## What the conditions do

| Condition | Available for orders | Notes |
| --- | --- | --- |
| `GOOD` | Yes | The normal condition. It must stay active. |
| `DAMAGED` | No | Included in a new installation. |
| Your own codes | You choose when you create the code | For example, `AWAITING_INSPECTION`. |

A condition that is not available for fulfilment blocks allocation, picking, packing, loading and dispatch. It also stops the stock being used as a replenishment source. You can still move blocked stock inside the warehouse, for example to a damages area, subject to the normal movement rules.

## Change a condition

1. Open **Stock → Inventory → Stock Conditions**, or choose **Stock Conditions** from **Inventory By Product** or **Inventory By Location**. The summary shows each code with its stock lines, products, quantity, allocated and available totals.
2. Click the condition code to open **Inventory by Condition**, or choose **All Stock** to see every condition.
3. Select the exact stock line. Check the owner, location, container, lot, receipt and quantity.
4. Choose **Change Condition**.
5. Enter **Quantity to change**, select the **New condition** and choose a **Reason**.
6. Choose **Change Condition** to save.
7. Check the resulting lines. **Inventory Transactions** shows a `CONDITION_CHANGE` entry with the from and to condition codes.

Physical quantity, location, lot, receipt and stock age stay the same.

### Worked example

A line holds 100 `GOOD` units with none allocated. Three units are crushed.

| | `GOOD` | `DAMAGED` | Total |
| --- | --- | --- | --- |
| Before | 100 | 0 | 100 |
| Change 3 units to `DAMAGED` | 97 | 3 | 100 |
| Write off the 3 damaged units | 97 | 0 | 97 |

Changing the condition does not write the units off. When the decision is made, use [Inventory Adjustment](adjustments.md) and enter `DAMAGED` at the condition prompt. If you leave that prompt blank, the adjustment uses `GOOD` stock.

## Stock that is already reserved

| Change | What happens |
| --- | --- |
| The whole line | Allowed. Reservations stay in place, but the work stops when it next checks the stock. Tell the supervisor so the orders can be [recovered](../exceptions.md). |
| Part of the line, within the free quantity | Allowed if there is no open task on the line. |
| Part of the line, reaching into reserved stock | Refused. |
| Part of the line while a task is open on it | Refused, even if enough stock is free. |

If damage affects reserved units and a partial change is refused, change the whole line first. When the orders have been dealt with, change the good units back to `GOOD`.

## Inspection and receiving

Starting an inspection by hand does not hold stock. To stop stock being used before the decision, assign a blocking condition. A configured **SET_CONDITION** inspection action changes the inspected quantity through the same controls. An outcome label alone has no effect. If you cancel an inspection, condition changes already made stay in place. See [Inspect stock](../inspections.md).

Stock held with `INSPECTION_HOLD` during receiving cannot be changed by hand while its inspection is open. Finish the inspection first. See [set up inspections](../inspection-setup.md).

Receiving normally records stock as `GOOD`. If you find damage after receiving, use **Stock Conditions** before the goods are released for work.

Handset adjustments and counts ask for a condition, with blank meaning `GOOD`. Count each condition separately. **Stock Enquiry** on the handset does not show the condition, so check it on the platform.

## Configure codes

A Superuser maintains the list in **Configuration → Condition Codes → Condition Codes**.

1. Choose **Create Condition Code**.
2. Enter a code with uppercase letters, digits and underscores, up to 30 characters.
3. Enter a description that tells people when to use it.
4. Set **Available for fulfilment**. It is off for new codes.
5. Save, then check the code appears on **Stock Conditions**.

You cannot change the code or its fulfilment setting later. If you need different behaviour, create a new code. You can edit the description. To retire a code, turn off **Active**. Stock that already has the code keeps it and its restrictions, and you can change that stock to another active code.

Keep the list short. A few codes that each lead to a different action work better than a long list of damage types. Record the detail in the reason.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| **Partial condition change overlaps reserved stock or open work** | Change the whole line, or finish the work first. |
| **Stock condition changed; refresh and try again** | Someone changed it since you opened the form. Refresh and check the goods. |
| **Stock moved or changed; refresh and try again** | Find the stock line again. |
| **Finish the inspection before changing the stock condition** | Complete the open inspection. |
| The save reports a connection error | Retry on the same open form. It will not apply the change twice. If you closed the form, check the stock and transactions first. |
| Good stock is still not available | Check its location lock, location type, reservations and any quantity held pending a count. |

## Limits

There is one condition for each stock line, so you cannot record several independent holds on the same units. Changing a condition never releases a location lock.

## Related guides

- [Adjust stock](adjustments.md)
- [Location locks and traceability](holds-and-traceability.md)
- [Customer returns](../returns/README.md)
- [Condition-code implementation](../../features/condition-codes.md) for technical details
