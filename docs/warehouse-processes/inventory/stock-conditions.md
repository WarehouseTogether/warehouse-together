# Stock conditions

Inventory controllers and supervisors use conditions to mark all or part of a stock line as damaged, awaiting inspection, or available for normal fulfilment. Each line has one condition. Location locks continue to apply independently.

## Change a condition

1. Open **Stock → Inventory → Stock Conditions**, or choose **Stock Conditions** from **Inventory By Product** or **Inventory By Location**. The summary shows each code, its stock totals and availability. Click the condition code to open **Inventory by Condition**, or choose **All Stock** to see every condition.
2. Select the exact stock line. Check the owner, location, container, lot, receipt and quantity. Codes without stock show an empty inventory list.
3. Choose **Change Condition**. Enter the quantity, select the new condition and an active reason code, then choose **Change Condition** to save.
4. Review the resulting lines and **Inventory Transactions**. A change of 3 units from a line of 100 `GOOD` units leaves 97 `GOOD` and creates 3 with the selected condition. Physical quantity, traceability and stock age are preserved.

`GOOD` permits fulfilment subject to all existing controls. `DAMAGED` blocks allocation, picking, packing, loading and dispatch. Blocked stock can still be moved internally for segregation or investigation, subject to normal movement controls.

A whole-line change can block stock that is already reserved. Reservations remain in place and outstanding fulfilment work stops when it next checks the stock. Hand affected orders to the supervisor for [allocation recovery](../exceptions.md). A partial change must fit within unallocated quantity and is rejected while allocation-backed work is open on that line. Block the whole line first if damage overlaps committed work.

If the save reports a connection error, retry the same open form. Its request identifier prevents the same change being applied twice. Before reopening and submitting a new change, check the stock and transaction history. If stock changed meanwhile, refresh and verify the goods before proceeding.

## Inspection and receiving

Starting an inspection does not itself hold stock. To prevent use pending a decision, assign a blocking condition such as `AWAITING_INSPECTION`. A configured **SET_CONDITION** inspection action changes the inspected quantity through the same stock controls; an outcome label alone has no effect. Cancellation retains condition changes already made. See [Inspect stock](../inspections.md).

Receiving defaults to `GOOD`. Integrations using the existing receiving operation can specify a condition; after receiving through a workflow without that selection, use **Stock Conditions** before releasing damaged goods for work. Handset adjustments and counts prompt for a stock condition, with blank meaning `GOOD`. Count each condition separately; adjustments and reconciliation retain that distinction.

## Configure codes

Configurators and supervisors maintain **Configuration → Condition Codes** using **Create Condition Code** and **Edit**. The installation starts with `GOOD` and `DAMAGED`. Additional codes use uppercase letters, digits and underscores, up to 30 characters.

**Available for fulfilment** determines whether the code permits normal order fulfilment and replenishment supply. It defaults to off for new codes. Code and fulfilment behaviour cannot be changed after creation: create a new code for different behaviour. Descriptions can be edited; retire a code by turning off **Active**. Existing stock retains its restrictions and can be changed to another active code. `GOOD` must remain active.

There is one condition per stock line. This feature does not track several independent holds on the same stock. Releasing a condition never releases a location lock or other warehouse restriction.

For installation and technical details, see [Condition-code implementation](../../features/condition-codes.md).
