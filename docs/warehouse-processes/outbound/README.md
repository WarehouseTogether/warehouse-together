# Outbound

Outbound covers customer orders from creation through allocation, picking, packing, and dispatch. Warehouse Together separates this into five connected parts:

1. [Order management](order-management.md) — create or import orders, maintain their lines, follow their status, and investigate problem orders.
2. [Waves and allocation](waves-and-allocation.md) — group orders, reserve stock, create pick work, and release it to operators.
3. [Picking](picking.md) — complete released container or bulk pick tasks on the handset and move picked stock to staging.

4. [Packing](packing.md) — verify picked stock and complete outbound cartons.
5. [Loading and dispatch](loading-and-dispatch.md) — prepare shipments, load journeys where used, and confirm stock issue.

## Outbound flow

The standard flow is:

1. An order and its order lines are created.
2. The order is added to a wave.
3. The wave's outstanding order-line quantities are queued for allocation.
4. The allocation engine reserves suitable inventory.
5. Fully allocated work is clustered into pick containers and pick tasks.
6. The wave is released.
7. Operators complete the pick tasks on the handset and drop the picked containers at staging when configured.
8. Packers complete cartons and verify their contents and destination.
9. Shippers assign final containers to shipments, load where required, and confirm shipping or journey dispatch.
10. Supervisors reconcile shipped quantities, accepted shorts, remaining stock, and external confirmations.

Allocation reserves stock; it does not move it. Clustering creates pick work; it does not make that work available to operators until the wave is released.

A reservation is `ALLOCATED` while its stock is still where it was reserved, and `COMMITTED` once a pick has moved the units or a carton has been closed with them. A stock adjustment or count that needs allocated units takes them back, even when they already have a pick task: the task detail shrinks or is cancelled, and the order line is queued for allocation again. A picker confirming the old task is told it changed. Committed stock is never taken: a discrepancy there belongs to the pick or the pack.

## Choosing a picking process

| How should the work be picked? | Use |
| --- | --- |
| Keep each order in its assigned tote or totes | [Container Picking](picking.md#container-picking) |
| Combine compatible demand across several order lines into a bulk container | [Bulk Picking](picking.md#bulk-picking) |

Continue from staged picks to [packing](packing.md), then [loading and dispatch](loading-and-dispatch.md). Use [exception handling](../exceptions.md) when a handoff is blocked.
