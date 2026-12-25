# Replenishment

Replenishment moves stock from one location to another, typically from a bulk location to a pickface, so that pickers do not run out.

It has two parts:

1. **Generation** finds a shortage or expected demand, reserves source stock and creates a task.
2. **Execution** is the physical move. A worker follows the task on the handset.

Until the worker finishes the task, the stock is still in reserve. A task is not proof that the pickface is full.

## Who does what

| Role | Work |
| --- | --- |
| Superuser | Sets min and max levels |
| Admin | Sets allocation templates and search rules, and runs the generation jobs |
| Shift Manager | Watches low locations, sets priorities and recovers failed work |
| Operative | Carries out tasks on the handset |
| Stock Control | Investigates source shortages and clears counts |

## Replenishment Generation

Generation follows one of two processes:

1. [Min/max replenishment](generation/min-max-replenishment.md): you set a minimum and maximum for a product in a fixed pick location. When stock plus open replenishment falls below the minimum, the system tops it up to the maximum.
2. [Dynamic demand replenishment](generation/dynamic-replenishment.md): the system looks at order demand and brings stock to a suitable pick location, with no fixed levels.

| Use min/max when | Use dynamic when |
| --- | --- |
| The product sells steadily | Demand is irregular or seasonal |
| It has a permanent pick location | Pick locations are shared or temporary |
| You want stock ready before orders arrive | You want to move only what orders need |

You can use both at the same site. A product with a min/max rule for an owner is left out of dynamic replenishment for that owner.

Both processes [reserve source stock](generation/replenishment-source-allocation.md) before they create a task. By default they look in locations whose type is marked **Replenish From**. An allocation template can change the search.

On a standard installation, both generation jobs run every 60 seconds.

## Replenishment processes

Operatives use **Replenish → Single Step Replenish** on the handset. See [replenishment task execution](execution/single-step-replenishment.md).

One worker takes the stock from the source straight to the destination. Moving it through a staging point with a second worker is not supported.

## Worked example

Pick location `P01` (an example) has a minimum of 10 and a maximum of 30. It holds 8 units. Reserve location `R05` holds 100.

| Step | `P01` | `R05` | Open task |
| --- | --- | --- | --- |
| Before | 8 | 100 (100 free) | None |
| Task generated | 8 | 100 (78 free) | Move 22 |
| Task completed | 30 | 78 | None |

The total is 108 units throughout.

## Monitoring Replenishments

| Page | Use it to |
| --- | --- |
| **Replenishment → Replenishment Tasks** | See every task with its source, destination, planned quantity, status and assigned user |
| **Replenishment → Locations Below Min** | See pick locations with a rule that are below their minimum |
| **Replenishment → Products Without Pickface** | Find products with stock but none in a pickable location |
| **Move Tasks → Open Replenishments** | See open work and change its priority |

To move a task up the list, open **Move Tasks → Open Replenishments**, select it and choose **Change Replenishment Priority**. Higher numbers are done first. New replenishment tasks start at 50.

## Supervisor checks and recovery

1. Open **Locations Below Min** and compare **Quantity In Loc** with **Pending Replen Qty** for the product, location and owner. The page lists a location even when open work already covers the shortage.
2. Open **Replenishment Tasks** or **Open Replenishments** to see whether the work is waiting, in progress or finished short.
3. If there is no task, check the points in the table below.
4. Hand the work to an operative for [task execution](execution/single-step-replenishment.md). Afterwards, check the destination quantity.
5. If a task finished short, have the source counted. The system raises the count and holds the source stock until it is done.

| Why there may be no task | How to check |
| --- | --- |
| Stock plus open work is not below the minimum | Compare the figures on **Locations Below Min**. |
| There is no free stock in reserve | Look at **Inventory By Location** for allocated and held quantities. |
| The reserve location type is not marked **Replenish From** | Check **Configuration → Locations → Location Types**. |
| The source has an OUT lock or the destination has an IN lock | Check **Location Lock Status**. |
| The reserve stock is damaged or blocked | Check **Stock Conditions**. |
| The reserve stock belongs to another owner | Check the owner on the stock line. |
| The job is paused or failing | An administrator checks **Admin → Scheduler**. |

**Products Without Pickface** shows totals for the product as a whole. It does not separate owners and does not prove that the reserve stock is free. Check the owner, condition and reservations before you act.

After a short task, generation can create new work if the pick location still needs stock and another source is free.

## Site configuration boundaries

- Generation runs as a scheduled job. Agree who looks at failed runs.
- The system does not check that the quantity fits. Dimensions, weight, hazards and product compatibility are not part of the destination choice. Set maximum levels, areas and location types with these in mind.
- Workers cannot create a replenishment on the handset. For an unplanned move, use [Move Loose](../inventory/movement/move-loose.md) or [Move Container](../inventory/movement/move-container.md).

Use [exception handling](../exceptions.md) when the source, destination or physical quantity does not agree with the task.

## Related guides

- [Source allocation and task creation](generation/replenishment-source-allocation.md)
- [Scheduled jobs](../../user-guide/admin/scheduled-jobs.md)
- [Picking](../outbound/picking.md)
