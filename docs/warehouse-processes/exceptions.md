# Resolve warehouse exceptions

This guide is for supervisors and inventory controllers. It links each problem to the person who should fix it, the recovery, and the check that shows it is finished. Your own rules should say who may accept a short, adjust stock, release a hold or dispatch goods.

## Establish what happened

Before you retry anything that moves stock:

1. Write down the time, the operator, the exact message, and the document, task or container.
2. Look at the real goods. Count them if you can.
3. Check the document status and where the system says the stock is.
4. Check **Stock → Inventory → Inventory Transactions** for the product or container.
5. Decide whether the action was saved. Then choose the recovery.

A lost reply does not mean that the action failed. The work may have been saved before the connection dropped. Some steps are safe to repeat:

| Step | Repeating it |
| --- | --- |
| Handset receipt, on the same screen | Safe. It sends the same reference again. |
| Starting a new receipt | Not safe. It adds stock again. Check first. |
| **Retry Carton** on the packing bench | Safe. It returns the same carton. |
| Confirming a shipment that has already shipped | Safe. It does not issue the stock twice. |

## Goods in and storage

| Exception | Owner and recovery | Evidence before resuming |
| --- | --- | --- |
| Wrong item, too many, or a closed PO or return | The receiver stops. The supervisor checks the delivery and the document, and changes expected data only when allowed. | The right document is open and its receipts match what arrived. |
| Receipt reply lost, or a possible duplicate | The supervisor searches receipts by reference, product, container and time, then checks the stock. | You know whether the stock was recorded. Any duplicate has been corrected. |
| No putaway location, or the location is refused | The supervisor checks locks, the location type and the putaway rule. | Stock and container show at the location where they were put. |
| Replenishment missing or short | The supervisor checks the rules, reserve stock and scheduled jobs. The inventory controller checks physical differences. | A usable task exists. After it, the pickface quantity agrees. |
| Count variance, damage or loss | The inventory controller investigates, then [counts](inventory/counting-and-reconciliation.md) or [adjusts](inventory/adjustments.md) and clears suspense. | Physical stock and the system agree. |

## Orders and waves

| Exception | Owner and recovery | Evidence before resuming |
| --- | --- | --- |
| Allocation fails but stock is visible | The supervisor uses **Pick → Orders → Problem Orders → View Problem Lines → Diagnose**. Check the owner, locks, condition, lot, expiry and pick locations. Correct the cause and retry. | The short quantity has gone. A product total alone is not enough. |
| A line is waiting on hold after an unpick | The supervisor uses **Retry Allocation** on **Problem Orders**, or **Queue for Allocation** on **Unallocated Orders**. | The line is allocated again, or its quantity was cancelled on purpose. |
| Wave stuck in allocation or clustering | The administrator checks the [scheduled jobs](../user-guide/admin/scheduled-jobs.md). The supervisor checks shorts, product dimensions and container types. | The status moves on and tasks exist before release. |
| Some stock will not arrive in time | The supervisor uses [**Defer Unallocated Balance**](outbound/split-orders-across-waves.md). | The wave is `ALLOCATED`. The balance shows as unallocated on the order. |
| The wave cannot finish | Pack and ship the picked stock, then **Finish Wave**. | The wave is closed and any balance is on its orders. |

## Picking and packing

| Exception | Owner and recovery | Evidence before resuming |
| --- | --- | --- |
| Short pick | The picker enters the real quantity and a reason. A count is raised for the held stock. The supervisor follows the site's rule for [shorts](outbound/picking.md#short-picks). | The new pick is complete, or the balance was deferred or accepted. |
| "This location is held until it is counted" | Someone completes the count task for that location. | The hold has gone and the quantity agrees. |
| Interrupted task, or equipment still in use | The supervisor checks **Move Tasks → Open Work**. The picker scans the same trolley to resume, or the supervisor uses **Return To Queue**. | One person has the work. Nothing is picked twice. |
| Picked for the wrong order, or the order changed | Stock control uses [Unpick Stock](outbound/picking.md#unpick-stock). | The stock is free at the return location. |
| Carton close not confirmed | The packer uses **Retry Carton**. On another workstation, scan the tote and read **Closed cartons**. | The carton ID exists and the real contents match it. |
| Label or worksheet not printed | The administrator checks the template, print queue and printer. Reprint for the same ID. | The label scans to the existing container. No stock moved to get it. |

## Shipping and returns

| Exception | Owner and recovery | Evidence before resuming |
| --- | --- | --- |
| Wrong or missing container at the dock | The shipper checks the live load plan and where the container is. The supervisor corrects the plan, unloads it, or agrees a [left-off](outbound/journeys-and-directed-loading.md#leave-a-container-behind). | What is loaded matches the plan. Someone owns what stayed behind. |
| Used totes show as missing on a load plan | The supervisor unassigns the old tote IDs and assigns the closed cartons. | The plan lists only containers that will leave. |
| Shipped by mistake | Record what left. Use a return and an approved correction. | Physical stock and the system agree. |
| Part of a return never arrives | It cannot be closed or cancelled. Keep it in **Open Returns** and record why. | The supervisor knows why it is open. |
| Another system disagrees | The integration owner compares IDs, quantities and replies before sending anything again. | Both systems agree, with no duplicate. |

## Order amendments and cancellation

What you can do depends on how far the work has gone.

| Stage | Change lines | Take out of the wave | Cancel |
| --- | --- | --- | --- |
| `NEW` | Add lines on screen | Not needed | Yes |
| Allocated, no pick tasks | No | **Remove From Wave** | Yes |
| Tasks exist, not started | No | Defer the balance | Yes |
| Being picked | No | After the picker finishes | No |
| Picked or packed | No | No | Unpick first |
| On an open shipment | No | No | Take it off the shipment, unpick, then cancel |
| Shipped | No | No | Use a return |

**Remove From Wave** is not a cancellation. The order can go into another wave. [Unpick Stock](outbound/picking.md#unpick-stock) does not cancel the order either. See [cancel an order](outbound/order-management.md#cancel-an-order).

Do not edit a status to stand for something that has not happened.

## Example: a carton with no reply

These figures are examples. A packer selects **Complete Carton** for 7 units and the network drops.

1. The bench says that the close is not confirmed. The packer does not start another carton.
2. The network returns and the packer selects **Retry Carton**.
3. The bench shows the carton as closed.
4. The supervisor checks that the tote went down by 7 and the carton holds 7. Stock on hand has not changed.
5. The label scans to that carton, so the exception is finished.

## Daily review

Follow the [shift review and handover routine](../user-guide/daily-checks.md). At the start and end of each shift, look at:

- receipts that are not put away
- replenishment tasks still open
- **Problem Orders** and rows with Error in **Allocation Queue**
- open picks and part-picked trolleys
- totes waiting at pack-in
- cartons at pack-out with no shipment
- journeys that are `LOADING` or `LOADED`
- count tasks, variances and suspense
- failed print jobs and integrations.

Write down the next action and a name for each one.

Close an exception when the goods and the records agree, the next person can carry on, and any other system has been corrected. For service failures, use [troubleshooting](../operations/troubleshooting.md).
