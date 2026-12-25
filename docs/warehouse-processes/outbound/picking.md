# Picking

Warehouse Together includes three active handset processes under **Pick**:

1. **Container Picking** — Pick orders into containers. This process can support:
	1. Single order picking
	2. Multi order picking
	3. Zone picking
2. **Bulk Picking** — combine compatible task details and pick them into a bulk container for later staging or sortation.
3. **Full Pallet Picking** — take whole pallets from reserve straight to a marshalling lane.

For each of these tasks, work will have needed to be correctly allocated & clustered for these picking methods to work.

## Before picking

Confirm that:

- The wave is released.
- Pick tasks exist and have source locations, quantities, allocations, and destination containers.
- The trolley or cage exists as active equipment and has a location.
- Destination totes have an allowed container type and are empty when required.
- A staging location is configured when the process requires one.

Use **Picking → Picking Tasks** to see planned pick details awaiting release. Use **Move Tasks → Open Picking Tasks** to see all pick task details, including released, assigned, in-progress, complete, cancelled, and short work.

## Container picking

Follow the [container picking steps](picking-methods/container-picking/README.md) for trolley setup, execution, and staging.

## Bulk Picking

Bulk Picking is intended for pick tasks created with the configured bulk-pick subtype. It groups compatible remaining task details that use the same source stock and destination bulk container, so the operator can confirm one grouped quantity for several order lines.

The process can select work automatically or by scanned task reference, container, or wave, depending on its configuration.

The standard flow is:

1. Scan or reuse allowed picking equipment.
2. Claim the next eligible released bulk task.
3. Scan the source location.
4. Scan the product.
5. Enter the grouped picked quantity.
6. Scan the destination bulk container.
7. Repeat until the task is complete.
8. Scan the configured staging location and drop the bulk container.

Bulk Picking requires a staging location. It can update the source wave after all matching bulk tasks are complete and staged.

Picked quantities are whole units. If the operator exits or an error interrupts Bulk Picking, the unfinished task is released and its equipment claim is cleared so the work can be resumed safely.

### Pick one order at a time

Bulk Picking can also pick one order at a time, for example for stores. Cluster the wave by order with its own task subtype, then install the process again with these settings:

| Setting | Example |
| --- | --- |
| `screen_title` | `Store Picking` |
| `task_subtype_filter` | `STORE_PICK` |
| `staging_location_id` | The marshalling lane, so the goods skip the packing bench. |

## Full Pallet Picking

Full Pallet Picking is for pick tasks that take everything on a pallet. The pallet is not repacked: it keeps its own number and moves as it is. The clustering job creates these tasks when `full_pallet_subtype` is set. See [Waves and allocation](waves-and-allocation.md#full-pallets).

1. Go to the reserve location shown and scan it.
2. Scan the pallet.
3. Scan the marshalling lane.

The next pallet follows. Going back from the location scan returns the pallet to the queue. If the quantity on the pallet is wrong, go back and have the stock corrected first.

## Short picks

Entering less than the planned quantity starts the short-pick path when short picking is enabled. The operator selects a configured reason such as damaged stock, insufficient stock, or an empty location.

Warehouse Together completes the quantity that was found and marks the affected task detail short. By default, the unresolved order-line quantity is re-queued for normal allocation. If **generate cycle count on shortage** is enabled, it also creates or reuses a committing count task for the shorted source location.

If **accept short as fulfilment** is enabled, the shortage is accepted instead of re-queued. The fulfilment quantity is reduced while the ordered quantity remains unchanged, and the change is recorded in the order-line adjustment history. This also supports a complete short where the fulfilment quantity becomes zero. The order lifecycle then records `PICKED_WITH_SHORTS`, `SHIPPED_WITH_SHORTS`, or `SHORTED`, depending on whether any remaining quantity is picked and shipped.

Container Picking can optionally try to reallocate the short quantity synchronously. The normal allocation policy chooses stock in its ordinary priority order; inline reallocation does not add an Area filter to that policy or skip preferred stock to find a lower-priority in-Area candidate. The replacement must be the same product and owner, pass the original allocation template's search rules, fully cover the shortage, and come from a different pickable location. When a reallocation Area is configured, every location selected by the normal policy must belong to a zone mapped to that Area. If the policy selects stock outside the Area, inline attachment fails and the shortage returns to normal resolution, where it may later produce separate work. With no Area configured, the allocation policy runs normally with no Area gate. Successful replacement allocations become ordinary PICK details on the existing PICK header, retain its picker, equipment and tote, and rejoin the normal location walk. The original detail remains `SHORT`. If no complete replacement is promptly available, no partial reallocation is created and the shortage follows the normal re-queue path.

After a short pick:

- Review the task in **Open Picking Tasks**.
- Review the order in **Problem Orders** if it is no longer fully allocated.
- Correct the inventory, replenishment, owner, or allocation-rule issue before processing the re-queued demand.

## Unpick stock

Use **Unpick Stock** on the handset to take picked or packed stock back off an order, for example when an order changes after picking.

1. Scan the tote or carton. For picked stock that is not in a container, choose **Loose stock** and scan its location.
2. Scan the product. If several orders share it, select the order, or scan the serial for serialised stock.
3. Enter the quantity and scan the return location.
4. Check the summary and select **Confirm**.

The stock becomes free at the return location, its allocation is released, and the quantity comes off the pick task so the order no longer counts as picked. The task notes and stock transaction log keep the history.

The `order_line_action` setting decides what happens to the order line:

| Value | Effect |
| --- | --- |
| `HOLD` (default) | The line waits until a supervisor releases it in the allocation queue. |
| `REALLOCATE` | The line is allocated again straight away. The returned stock can be chosen if its location is pickable. A line that is already on hold stays on hold. |
| `CANCEL` | The fulfilment quantity is reduced. |
| `ASK` | The operator chooses each time. |

Stock on an open shipment must be removed from the shipment first, and stock loaded on a journey must be unloaded. By default the process is for stock control and supervisors, not operatives.

## Handset configuration

### Container Picking

| Setting | Effect |
| --- | --- |
| `enable_scan_location` | Require the picker to scan the source location instead of acknowledging it. |
| `enable_scan_item` | Require product confirmation before quantity entry. |
| `confirm_tote_with_scan` | Require the assigned tote to be scanned before completing a pick. |
| `generate_cycle_count_on_shortage` | Raise location-count work after a short pick. |
| `accept_short_as_fulfilment` | Accept the shortage and reduce fulfilment quantity instead of re-queueing it. |
| `reallocate_short` | Try to reserve the full short quantity and keep the resulting PICK work with the current picker before re-queuing it. |
| `reallocate_short_area_id` | Optional Area gate: normal allocation ranking is unchanged, and inline attachment succeeds only when every selected location's zone is mapped to the Area. |
| `staging_location_id` | Optional location to which completed totes are moved. |
| `require_staging_location_scan` | Require physical confirmation of the configured staging location. |

Trolley setup also controls the maximum totes, allowed tote types, allowed equipment types, whether new totes can be created, eligible task types, task subtypes reserved for other processes, and the task status used before assignment. The standard exclusion prevents bulk, store and full pallet tasks from being claimed by Container Picking.

### Bulk Picking

Bulk Picking additionally controls eligible task types and subtypes, work-selection mode, allowed equipment, overpick and short-pick behavior, short reasons, destination-container confirmation, staging, and whether the wave is updated after every matching bulk task is complete.

### Full Pallet Picking

| Setting | Effect |
| --- | --- |
| `task_subtype_filter` | Task subtypes the process picks. Default `FULL_PALLET`. |
| `staging_location_id` | The marshalling lane. If blank, the picker chooses by scanning a location. |

## Current limitations

- Container Picking's product confirmation compares the scanned value with the task product ID. Sites using a different barcode must ensure their handset/product setup resolves or presents the expected value.
- Container Picking selects the highest-priority released task globally; the current setup does not filter that choice by zone, area, skill, or travel route.
- Short reallocation is currently available in Container Picking only; Bulk Picking continues to use its existing short-pick behavior.
- Exiting active work releases its user, equipment, and container assignment so another operator can continue it. Supervisors should verify the remaining task status before reusing a tote that may still contain picked stock.

## Continue to packing

Hand staged containers and shortage references to the packer. Follow [Packing](packing.md) for single-order totes and mixed/bulk-tote separation.
