# Warehouse operations

This page shows how work moves through the warehouse, who does each part, and which guide to open. Start with [warehouse setup](../user-guide/warehouse-setup.md). Then follow the [worked example](reference-journey.md) from receiving to dispatch.

The guides describe the standard installation. Your site can change menus, prompts, locations and status rules. If a page or handset process is missing, ask your administrator before you use a different one.

## Process map

| Stage | Responsible role | Completion and next handoff |
| --- | --- | --- |
| [Plan and receive](inbound/README.md) | Receiver | The receipt exists and quantities agree. Stock is ready for putaway. |
| [Inspect stock](inspections.md) | Inspector | The questions and actions are saved and the inspection is finished. |
| [Put away](putaway/README.md) | Warehouse operator | Stock and container are at the confirmed storage location. |
| [Replenish](replenishment/README.md) | Replenishment operator | The task is complete and stock is at the pickface. |
| [Manage orders](outbound/order-management.md) and [waves](outbound/waves-and-allocation.md) | Shift manager | Stock is allocated, pick work exists, and the wave is released. |
| [Pick](outbound/picking.md) | Picker | Picked containers are at staging. Shorts are settled or handed over. |
| [Pack](outbound/packing.md) | Packer | Closed cartons hold the confirmed stock and are ready to ship. |
| [Load and dispatch](outbound/loading-and-dispatch.md) | Shipper | The stock that left has been issued and the quantities agree. |
| [Receive returns](returns/README.md) | Receiver and supervisor | The receipt is recorded and every unit has an outcome. |
| [Control stock](inventory/README.md) | Inventory controller | Counts, adjustments, locks and suspense are reviewed. |
| [Build kits](kitting.md) | Kitting operator | Components have been used and finished kits are in stock. |

These are working responsibilities. Access depends on the roles your administrator gives each person. See [Users and roles](../user-guide/admin/users-and-roles.md).

### What each step does to stock

A receipt creates stock. Putaway, replenishment, picking and packing move it. Allocation reserves it. Shipping issues it out of the warehouse.

| Action | Changes stock on hand? | Changes where it is? |
| --- | --- | --- |
| Receive | Yes, up | Yes |
| Put away, replenish, pick, pack | No | Yes |
| Allocate, cluster, release | No | No |
| Add to a standalone shipment | No | No |
| Ship or dispatch | Yes, down | It leaves |
| Post a count or adjustment | Yes, if there is a difference | No |

Do not count a reservation as extra stock. Do not treat a closed carton or a loaded journey as shipped.

### Which guide do I need?

| I want to | Open |
| --- | --- |
| Choose how to pick a wave | [Bulk and trolley picking](outbound/bulk-and-trolley-picking.md) |
| Send part of an order now | [Split orders across waves](outbound/split-orders-across-waves.md) |
| Plan a vehicle with several drops | [Journeys and directed loading](outbound/journeys-and-directed-loading.md) |
| Book arrivals | [Goods-in diary](inbound/goods-in-diary.md) |
| Find stock or reprint a label | [Stock enquiry and label reprinting](handset-enquiry-print-arrival.md) |
| Correct a quantity | [Adjustments](inventory/adjustments.md) |
| Trace a unit | [Serial numbers](inventory/serial-numbers.md) |
| Plan staff | [Planning](../user-guide/planning/README.md) |
| Look up a word | [Warehouse terms](../user-guide/warehouse-terms.md) |

## Supervise the shift

Use [shift review and handover](../user-guide/daily-checks.md) to follow work from arrival to dispatch.

**Move Tasks → Open Work** lists every open task, who has it, and how far it has got. From there you can use **Give To Someone**, **Return To Queue** and **Change Priority**.

| Question | Page |
| --- | --- |
| Which orders cannot be filled? | **Pick → Orders → Problem Orders** |
| What is still to pick? | **Pick → Picking → Picking Tasks** |
| What is waiting to be packed? | **Pack → Pack In Containers** |
| Which cartons are ready to leave? | **Pack → Pack Out Containers** |
| Which vehicles are not finished? | **Load & Ship → Journeys** |
| Which returns are open? | **Returns → Open Returns** |

A **Shift Manager** can run orders, waves, counts, stock control and staff planning. They cannot change warehouse setup, users or page designs.

## When work stops

1. Stop before you repeat anything that moves stock.
2. Look up the problem in [exception handling](exceptions.md). It names the person, the recovery and the final check.
3. If another system disagrees with the warehouse, use [integration handoffs](../user-guide/integrations.md).
4. If pages, printing or background work have stopped, use [troubleshooting](../operations/troubleshooting.md).
