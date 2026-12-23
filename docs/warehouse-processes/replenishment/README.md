# Replenishment

Replenishment moves stock from one location to another, typically from a bulk location to a pickface.

Warehouse Together separates replenishment into two parts:

1. **Generation** identifies a shortage or expected demand and creates a replenishment task.
2. **Execution** is then carried out by a worker who then moves the allocated stock from the source to the destination.
## Replenishment Generation

Generation follows one of two processes:

1. [Min/max replenishment](generation/min-max-replenishment.md) — A location minimum level and maximum level is configured for an item at a location. When stock plus pending replenishment falls below the minimum, generation requests a top-up towards the maximum.
2. [Dynamic demand replenishment](generation/dynamic-replenishment.md) — create temporary replenishment work from eligible order demand into dynamic pick locations.

Both processes select and reserve the stock used for replenishment through a replenishment allocation template. Allocation templates allow for a nuanced, configurable search for stock. If a template is not provided, stock is selected from locations whose location type has `replenish_from` enabled.

If allocation is successful, a replenishment task will also be created and added to the work queue to complete the replenishment.

## Replenishment processes

The Single Step Replenishment handset process can be used to execute replenishments.

1. [Replenishment task execution](execution/single-step-replenishment.md) — perform generated work on the handset.

All replenishments are currently single-step, and multi-step replenishment is not currently supported. 

## Monitoring Replenishments

Use the following views to monitor replenishment:

- **Replenishment → Replenishment Tasks** - All replenishment task details, including source, destination, planned quantity, status, and assignment.
- **Replenishment → Locations Below Min** - View configured locations whose displayed quantity is below the minimum.
- **Replenishment → Products Without Pickface** — Products with stock but no inventory in a pickable location.
- **Move Tasks → Open Replenishments** — Open replenishment work filtered by SKU and destination.

## Supervisor checks and recovery

1. Open **Locations Below Min** and compare **Quantity In Loc** with **Pending Replen Qty** for the displayed product, location and owner. The report lists stock below minimum even when pending work already covers the shortage.
2. Open **Replenishment Tasks** or **Open Replenishments** to check whether that work is still outstanding. Pending totals use remaining quantities backed by active allocations and exclude finished, cancelled and short work.
3. If no usable task exists, check eligible reserve stock, the source allocation rule, and the latest generation job with the administrator. Creating a pickface rule alone does not run generation.
4. Hand released work to the operator for [task execution](execution/single-step-replenishment.md). After completion, verify destination stock and any short quantity.
5. Investigate a source shortage before generating replacement work. The handset does not automatically create a replacement request for the missing balance.

**Products Without Pickface** is a product-level indicator of stock with no inventory in a pickable location. Its stock and demand totals are calculated separately, but it is not an owner-specific availability promise or proof that the reserve stock can be allocated. Check the owner's inventory, conditions and reservations before acting.

## Site configuration boundaries

Generation runs in batches through scheduled work. Agree its frequency and who investigates failed runs. Dynamic destinations do not provide a general dimensions, weight, hazard or client-compatibility policy; the configurator must establish suitable destinations and rules. Multi-step replenishment is not supported by the current execution flow.

Use [exception handling](../exceptions.md) when the source, destination or physical quantity does not agree with the task.
