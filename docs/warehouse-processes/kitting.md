# Kits and work orders

Kitting turns component stock into a finished product. For example, you pack two levers and one patch into a repair kit and sell the kit as one item.

You need three things:

| Term | Meaning |
| --- | --- |
| Bill of materials (BOM) | The recipe: which components, and how many, make a batch of the finished product |
| Work order | An instruction to make a quantity from one recipe, for one owner, at one location |
| Completion | A record of what was made. It removes the components from stock and adds the finished product. |

You record completions on the platform. There is no handset process for kitting.

## Who does what

| Role | Work |
| --- | --- |
| Superuser | Creates and releases bills of materials |
| Shift Manager, Stock Control | Creates and releases work orders, records completions |
| Operative | Brings components to the kitting location, assembles, puts the kits away |

## Before you start

- The finished product and every component exist as items, and belong to the same client.
- You have a kitting location. It has no IN or OUT lock.
- If components expire, the finished product must have expiry tracking turned on.
- If the finished product is tracked by lot, you know how you will number the lots.
- Check [serial numbers](#limits) if any of the items record them.

## Create a bill of materials

1. Open **Manufacturing → Bills of Materials** and choose **Create BOM**.
2. Enter the **BOM Code** and choose the **Finished Product**.
3. Enter **Output Quantity (base units)**. This is how many finished units one batch makes. The default is 1.
4. Add **Assembly Instructions** if they help, then save.
5. Select the BOM and choose **Components**, then **Add Component**.
6. Choose the **Component Product** and enter **Quantity per BOM batch (base units)**. Repeat for each component.
7. Go back to **BOM Details**, check the recipe and choose **Release BOM**.

| Status | Meaning |
| --- | --- |
| `DRAFT` | You can change it. It cannot be used yet. |
| `RELEASED` | It can be used for work orders. It cannot be changed. |
| `RETIRED` | It cannot be used for new work orders. Work already released can finish. |

A recipe needs at least one component. The finished product cannot be one of its own components, and each component can appear once.

### Change a released recipe

Open **BOM Details** and choose **Create New Revision**. Change the new draft and release it. Then choose **Retire BOM** on the old one so that nobody uses it by mistake. Existing work orders keep the recipe they were created with.

### Batch sizes

All quantities are whole base units. If one batch makes 4 kits and uses 3 sheets, you can complete 4, 8 or 12 kits, but not 2, because that needs 1.5 sheets.

## Create and release a work order

1. Open **Manufacturing → Work Orders** and choose **Create Work Order**.
2. Check the **Work Order Reference**. The system suggests one, and you can change it.
3. Choose the **Released BOM**, **Stock Owner** and **Kitting Location**.
4. Enter **Quantity to Produce (base units)**. This is finished units, not batches.
5. Add a **Due Date** and **Notes** if you need them, then save. The order is a `DRAFT`.
6. Select it, choose **Details** and check everything. The recipe, owner, location and quantity are fixed after release.
7. Choose **Release Work Order**.

## Bring the components

1. Select the work order and choose **Component Requirements**.
2. Read **Remaining**, **Staged Available** and **Shortage Quantity** for each component.
3. Move the components to the kitting location with [Move Loose](inventory/movement/move-loose.md) or [Move Container](inventory/movement/move-container.md).
4. Refresh the page. When every shortage is 0, you have enough for the rest of the order.

The system does not create tasks to fetch components and does not reserve them. Components at the kitting location are a shared pool. If two work orders use the same location and component, both see the same stock.

**Staged Available** is a guide. When you record the completion, the system checks again for locks, packed cartons and missing lot or expiry details.

## Record a completion

Record what you have really made. You can do this in several parts.

1. Select the work order and choose **Record Completion**.
2. Check **Remaining Quantity** and enter **Quantity Completed (base units)**.
3. If the kits go into a container, enter an **Output Container**. It must already exist, and must be empty or at the kitting location. It cannot be a packed carton.
4. Enter the **Finished Lot** if the product is tracked by lot.
5. Check the **Expiry Date**. If you leave it blank, the system uses the earliest expiry date of the components. You cannot enter a later date than that.
6. Choose **Record Completion**.
7. **Work Order Completions** opens with the new entry.

The components are removed and the kits are added in one step. If anything fails, nothing changes.

### Which component stock is used

The system uses free stock at the kitting location that belongs to the work order's owner. It takes the earliest expiry date first, then the oldest stock. It does not use stock that is reserved, damaged, expired or in a packed carton.

This means the system chooses the lot, not the person assembling. If you must use a certain lot, bring only that lot to the location.

## Worked example

These are example items. The recipe `REPAIR-KIT` makes 1 kit from 2 `LEVER` and 1 `PATCH`. The work order is for 10 kits. You bring 20 `LEVER` and 10 `PATCH` to `KIT-01`.

| Step | `LEVER` | `PATCH` | `REPAIR-KIT` | Work order |
| --- | --- | --- | --- | --- |
| Components staged | 20 | 10 | 0 | `RELEASED`, 10 to make |
| Complete 6 | 8 | 4 | 6 | `IN_PROGRESS`, 4 to make |
| Complete 4 | 0 | 0 | 10 | `COMPLETED` |

The first completion uses 12 levers and 6 patches. The second uses 8 and 4. Together that is 20 levers and 10 patches for 10 kits.

If you brought only 18 levers, the second completion would be refused: it needs 8 and only 6 are left. You could complete 3 kits, then bring 2 more levers for the last one.

## What completion changes

- Component stock at the kitting location goes down.
- Finished stock appears at the kitting location, in condition `GOOD`, with an internal receipt of type `PRODUCTION`. It does not start an inbound inspection.
- The work order becomes `IN_PROGRESS`, or `COMPLETED` when the full quantity is made.
- The kits are ordinary stock. Move them to storage or a pick location with the usual move processes. Orders can use them under the normal allocation rules.

### Check it worked

1. Open **Work Orders**, select the order and choose **Completion History**.
2. Choose **Stock Transactions**. Components show `PRODUCTION_CONSUME` and the kits show `PRODUCTION_OUTPUT`.
3. Count what is left at the kitting location. It should match the system.

## Finish an order early

Open **Details** and enter a **Reason for Cancellation or Short Closure**.

| Button | When | Result |
| --- | --- | --- |
| **Cancel Work Order** | Nothing has been made yet | `CANCELLED` |
| **Close Short** | Some has been made and you will not make the rest | `CLOSED_SHORT` |

Neither one moves the components that are left. Return them to storage yourself.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| **Insufficient eligible components at the kitting location** | The message shows what is needed and what is available. Check that the stock is at the right location, free, undamaged, in date and for the right owner. |
| **Quantity exceeds the outstanding work-order quantity** | You cannot make more than the order. Create another work order for the extra. |
| **Quantity requires fractional base units** | Choose a quantity that makes whole batches. |
| **Enable expiry tracking on the kit before using expiring components** | A Superuser turns on expiry tracking for the finished product. |
| **Kit expiry cannot exceed the earliest consumed component expiry** | Enter an earlier date or leave it blank. |
| The kitting location is locked | Stock Control checks the [lock](inventory/holds-and-traceability.md). |
| The connection fails when you save | Check **Completion History** before you enter it again. |
| A component was broken during assembly | [Write it off](inventory/adjustments.md) and bring another. The completion only uses the recipe quantity. |
| A completion was recorded by mistake | See the limits below. |

## Limits

- **Completions cannot be reversed.** If you record too many, Stock Control removes the kits and adds the components back with [adjustments](inventory/adjustments.md). The work order still shows the original quantity.
- **There is no scrap entry.** Record waste as an adjustment.
- **The completion page has no serial number fields.** If the finished product records serials on receipt (`IN`, `IN_OUT` or `FULL`), or a component uses `IN_OUT` or `FULL`, an integrator must record the completion through the API.
- **Components are not reserved**, and the system does not plan the moves to bring them.
- A customer order for a kit does not create a work order. Make the kits before the order needs them.
- Taking kits apart is not supported as a work order.

## Related guides

- [Kitting technical and API reference](../features/kitting.md)
- [Serial numbers](inventory/serial-numbers.md)
- [Prepare products](../user-guide/master-data.md)
