# Outbound

Outbound covers customer orders from creation through allocation, picking, packing and dispatch. This page is for supervisors and team leaders who need the whole picture. The guides below give each role its own steps.

1. [Order management](order-management.md): create or import orders, maintain their lines, hold or cancel them, and investigate problem orders.
2. [Waves and allocation](waves-and-allocation.md): group orders, reserve stock, create pick work and release it to operators.
3. [Split orders across waves](split-orders-across-waves.md): work part of an order now and the rest later.
4. [Picking](picking.md): complete released pick tasks on the handset, record shorts and unpick stock.
5. [Bulk and trolley picking](bulk-and-trolley-picking.md): choose a picking method and set up trolleys and bulk containers.
6. [Packing](packing.md): verify picked stock, close outbound cartons and recover an interrupted close.
7. [Loading and dispatch](loading-and-dispatch.md): ship a standalone shipment.
8. [Journeys and directed loading](journeys-and-directed-loading.md): plan a vehicle with several drops, load it by scan and dispatch it.

## Outbound flow

The standard flow is:

1. An order and its order lines are created.
2. The order is added to a wave.
3. The wave's outstanding quantities are queued for allocation.
4. The allocation engine reserves suitable stock.
5. Fully allocated work is clustered into pick containers and pick tasks.
6. The wave is released.
7. Operators complete the pick tasks on the handset and drop the picked containers at staging.
8. Packers check the contents and close cartons at the packing destination.
9. Shippers assign the final cartons to shipments, load where required, and confirm shipping or journey dispatch.
10. Supervisors reconcile shipped quantities, accepted shorts, remaining stock and external confirmations.

Allocation reserves stock. It does not move it. Clustering creates pick work. Operators cannot see that work until the wave is released.

A wave can take steps 3, 5 and 6 by itself. See [automatic steps](waves-and-allocation.md#automatic-steps).

## Who does what

| Stage | Usual role | Where | Finished when |
| --- | --- | --- | --- |
| Orders | Shift manager | **Pick → Orders → Orders** | The order has its lines and a ship-by date |
| Waves | Shift manager | **Pick → Waves → Waves** | The wave status is `RELEASED` |
| Allocation problems | Shift manager or stock control | **Pick → Allocation**, **Pick → Orders → Problem Orders** | No short quantity remains, or it has been deferred |
| Picking | Operative | Handset **Pick** menu | Tasks are complete and containers are at staging |
| Packing | Operative | **Pack → Packing Bench** | Cartons are closed and at the packing destination |
| Shipping | Operative or shift manager | Handset **Ship** menu, **Load & Ship** | The shipment is shipped or the journey is dispatched |

Your administrator can change menus and roles. See [Pages](../../user-guide/admin/pages.md) and [Users and roles](../../user-guide/admin/users-and-roles.md).

## What happens to the stock

| Event | Stock on hand | Where the stock is | Reservation |
| --- | --- | --- | --- |
| Allocate | No change | Where it was | `ALLOCATED` |
| Pick | No change | In the tote, then at staging | `COMMITTED` |
| Close a carton | No change | In the carton at the packing destination | `COMMITTED` |
| Add to a shipment | No change | Where it was | `COMMITTED` |
| Ship or dispatch | Goes down | Issued out of the warehouse | Closed |

A stock adjustment or count that needs `ALLOCATED` units takes them back, even when they already have a pick task. The task shrinks or is cancelled, and the order line is queued for allocation again. A picker confirming the old task is told that it changed. `COMMITTED` stock is never taken. A discrepancy there belongs to the pick or the pack.

### Example

A product has 100 units on hand and an order needs 12. The figures are examples.

| After | On hand | Reserved for the order | Free to promise |
| --- | --- | --- | --- |
| Allocation | 100 | 12 `ALLOCATED` | 88 |
| Picking | 100 | 12 `COMMITTED` | 88 |
| Packing | 100 | 12 `COMMITTED` | 88 |
| Shipping | 88 | 0 | 88 |

## Choosing a picking process

| How should the work be picked? | Use |
| --- | --- |
| Keep each order in its own tote or totes | [Container Picking](picking.md#container-picking) |
| Combine the same product for several orders into one bulk container, then separate it at the bench | [Bulk Picking](picking.md#bulk-picking) |
| Take whole pallets from reserve to a marshalling lane | [Full Pallet Picking](picking.md#full-pallet-picking) |

[Bulk and trolley picking](bulk-and-trolley-picking.md) compares the first two and explains how the wave profile decides which one is used.

## Follow the work

- **Dashboards → Outbound control** shows outbound work at a glance. See [Dashboards and reports](../../user-guide/dashboards-and-reports.md).
- **Pick → Orders → Order Flow** and **Load & Ship → Outbound Shipping Overview** link to the pages for each stage.
- **Move Tasks → Open Work** shows who has each open task and how long it has been going.

Continue from staged picks to [packing](packing.md), then [loading and dispatch](loading-and-dispatch.md). Use [exception handling](../exceptions.md) when a handoff is blocked.
