# Picking

Picking moves reserved stock from storage into totes or bulk containers, then to staging for the packer. Pickers work on the handset. Supervisors use the web pages to follow the work and deal with shorts.

There are three pick processes on the handset **Pick** menu:

1. **Container Picking** picks each order into its own tote or totes. One trolley can carry several orders.
2. **Bulk Picking** picks matching demand for several orders into one bulk container, to be separated at packing.
3. **Full Pallet Picking** takes whole pallets from reserve straight to a marshalling lane.

[Bulk and trolley picking](bulk-and-trolley-picking.md) helps you choose. The work must be allocated and clustered for the chosen method before the wave is released.

## Before picking

Check that:

- The wave is `RELEASED`.
- For container and bulk picking, the trolley or cage exists as active equipment and has a location.
- Totes are an allowed container type and are empty.
- The staging location is set. The installed value is `PACK_IN`. Full Pallet Picking has its own [setting](#full-pallet-picking-1).
- The picker is signed in as themselves and has the right menu.

| Page | Use it to see |
| --- | --- |
| **Pick → Picking → Picking Tasks** | Picks still to do, most urgent first. It includes planned and released work. |
| **Move Tasks → Open Picking Tasks** | Pick details in more depth |
| **Move Tasks → Open Work** | Who has each task, its priority, and lines done |

On **Open Work** a supervisor can use **Give To Someone**, **Return To Queue** and **Change Priority**. A higher priority number goes first.

## Container picking

Follow the [container picking steps](picking-methods/container-picking/README.md) for trolley setup, picking and staging.

## Bulk Picking

Bulk Picking takes tasks marked as bulk work. It joins lines that share the same product, source, owner, lot, expiry, attributes and destination, so the picker confirms one quantity.

1. Scan the picking equipment, or carry on with what you are logged on to.
2. Take the task offered.
3. Scan the source location.
4. Scan the product.
5. Enter the quantity picked.
6. Scan the destination bulk container.
7. Repeat until the task is complete.
8. Drop the container at the staging location and scan it.

Bulk Picking needs a staging location. If the picker exits, or an error stops the process, the unfinished work goes back to the queue. The [bulk picking steps](bulk-and-trolley-picking.md#pick-in-bulk) cover messages, exits and shorts.

### Pick one order at a time

Bulk Picking can also pick one order at a time, for example for stores. Cluster the wave by order with [its own task subtype](waves-and-allocation.md#full-pallets), then [add the process again](../../user-guide/admin/handset-processes.md#add-an-app) as another app with these settings:

| Setting | Example |
| --- | --- |
| `screen_title` | `Store Picking` |
| `task_subtype_filter` | `STORE_PICK` |
| `staging_location_id` | The marshalling lane, so the goods skip the packing bench. |

The new app shows its own name in its title and messages.

## Full Pallet Picking

Full Pallet Picking is for pick tasks that take everything on a pallet. The pallet is not repacked: it keeps its own number and moves as it is. The clustering job creates these tasks when `full_pallet_subtype` is set. See [Waves and allocation](waves-and-allocation.md#full-pallets).

1. Go to the reserve location shown and scan it.
2. Scan the pallet.
3. Scan the marshalling lane.

The next pallet follows. Going back from the location scan returns the pallet to the queue. If the quantity on the pallet is wrong, go back and have the stock corrected first.

## Short picks

If you find less than the handset asks for, enter what you really picked. Then choose a reason:

| Reason | Container Picking | Bulk Picking |
| --- | --- | --- |
| Damaged Item | Yes | Yes |
| Not Enough | Yes | Yes |
| Location Empty | No | Yes |

Never enter the full quantity to clear the screen. The packer will be short, and the stock record will be wrong.

### What happens to the stock

The units you found move into the tote. The free stock that the system still shows for that stock line is held, so nobody else is sent to it. A count task is raised for the location. When the count is finished the hold is lifted.

Until then, a picker may see "This location is held until it is counted". See [counts and adjustments](../inventory/counting-and-reconciliation.md).

### What happens to the order

As installed, the missing quantity goes back to be allocated for the same wave. The supervisor then:

1. Opens **Pick → Orders → Problem Orders** and checks the line.
2. Corrects the cause. For example, replenishes the pick location.
3. Uses **Retry Allocation** if the line has not found stock by itself.
4. Opens **Manage Wave** and selects **Request Clustering** once every order is allocated. The new pick task is released straight away.

If no stock is coming, use [**Defer Unpicked Balance**](split-orders-across-waves.md#split-after-release).

A site can choose other rules:

| Setting | Effect when on |
| --- | --- |
| `accept_short_as_fulfilment` | The short is accepted at once. **To Fulfil** goes down, **Ordered** stays the same, and the change is recorded. |
| `reallocate_short` | Container Picking looks for the whole missing quantity elsewhere, and adds the new pick to the same tote. |

### Finding a replacement during the pick

With `reallocate_short` on, Container Picking runs the normal allocation rules for the short quantity. The replacement must be the same product and owner, cover the whole short, and come from another location that can be picked from. The new pick stays with the same picker, trolley and tote.

`reallocate_short_area_id` can limit this to one Area. Normal ranking still applies. If the rules choose stock outside the Area, the replacement is not added and the short follows the usual route. The system does not skip to a lower-ranked location inside the Area.

### Example

A task asks for 10 units. You find 7. The figures are examples.

| | Requeue (installed) | Accept the short |
| --- | --- | --- |
| Picked | 7 | 7 |
| Ordered | 10 | 10 |
| To fulfil | 10 | 7 |
| Still to allocate | 3 | 0 |
| Order status when the 7 are picked | Waits for the other 3 | `PICKED_WITH_SHORTS` |

## Unpick stock

Use **Unpick Stock** on the handset to take picked or packed stock back off an order. For example, the order may have changed or been cancelled after picking. By default it is for stock control and supervisors, not operatives. If you cannot see it, ask an administrator to check **Admin → Handset Apps**.

1. Scan the tote or carton. For picked stock that is not in a container, choose **Loose stock** and scan its location.
2. Scan the product. If several orders share it, choose the order. For serialised stock, scan the serial.
3. Enter the quantity. The screen shows the most you can unpick.
4. Scan the return location.
5. Check the summary and select **Confirm**.
6. Put the goods in that location.

The stock becomes free at the return location. The quantity comes off the pick, so the order no longer counts as picked. The task notes and stock transactions keep the history.

The `order_line_action` setting decides what happens to the order line:

| Value | Effect |
| --- | --- |
| `HOLD` (default) | The line waits. A supervisor must retry it before it is allocated again. |
| `REALLOCATE` | The line is allocated again straight away. The returned stock can be chosen if its location can be picked from. A line already waiting on hold stays there. |
| `CANCEL` | The quantity to fulfil is reduced. |
| `ASK` | The operator chooses **Hold order line**, **Pick again** or **Cancel quantity** each time. |

To let a waiting line carry on, use **Retry Allocation** on **Problem Orders**, or **Queue for Allocation** on **Pick → Allocation → Unallocated Orders**.

Stock on an open shipment must come off the shipment first. Stock loaded on a journey must be [unloaded](journeys-and-directed-loading.md#unload-a-container).

Unpicking does not cancel the order. To cancel it, unpick everything and then use [**Cancel Order**](order-management.md#cancel-an-order).

## Handset configuration

An administrator changes these in **Admin → Handset Apps**. See [Handset processes](../../user-guide/admin/handset-processes.md).

### Container Picking

| Setting | Installed | Effect |
| --- | --- | --- |
| `enable_scan_location` | On | The picker scans the source location instead of tapping **Next**. |
| `enable_scan_item` | On | The picker scans the product before entering a quantity. |
| `confirm_tote_with_scan` | On | The picker scans the tote to complete a pick. |
| `allow_inventory_swap` | Off | The picker can take equivalent stock from another licence plate in the same location. |
| `generate_cycle_count_on_shortage` | Off | Asks for a count after every short. A count is raised anyway when a short holds stock. |
| `accept_short_as_fulfilment` | Off | Accepts a short instead of queueing it again. |
| `reallocate_short` | Off | Looks for replacement stock during the pick. |
| `reallocate_short_area_id` | Blank | Limits replacement stock to one Area. |
| `staging_location_id` | `PACK_IN` | Where completed totes go. |
| `require_staging_location_scan` | On | The picker scans the staging location. |

Trolley settings are in [Bulk and trolley picking](bulk-and-trolley-picking.md#settings-to-agree). One of them keeps bulk, store and full pallet tasks out of Container Picking.

### Bulk Picking

| Setting | Installed | Effect |
| --- | --- | --- |
| `screen_title` | `Bulk Picking` | The name the picker sees. |
| `task_subtype_filter` | `BULK_PICK` | The task subtypes this app picks. |
| `work_selection_mode` | `AUTO_NEXT` | How the picker gets work. |
| `require_equipment_scan` | On | Equipment is scanned first. |
| `enable_scan_location`, `enable_scan_product` | On | Scans needed before the quantity. |
| `confirm_destination_container_each_group` | On | The bulk container is scanned for every pick. |
| `prevent_overpick` | On | Refuses more than the planned quantity. |
| `allow_short_pick`, `require_short_reason` | On | Allows a short and asks why. |
| `accept_short_as_fulfilment` | Off | Accepts a short instead of queueing it again. |
| `allow_inventory_swap` | Off | Allows equivalent stock from another licence plate. |
| `require_staging_location_scan` | On | The staging location is scanned. |

### Full Pallet Picking

| Setting | Installed | Effect |
| --- | --- | --- |
| `task_subtype_filter` | `FULL_PALLET` | The task subtypes this app picks. |
| `staging_location_id` | Blank | The marshalling lane. If blank, the picker chooses by scanning a location. |

## Current limitations

- Work is offered by priority and then age. It is not filtered by zone, skill or distance.
- Finding a replacement during the pick works in Container Picking only.
- Full Pallet Picking takes the whole pallet. It has no short pick and no scan of equipment or product.
- Quantities are whole units.
- Picking needs a connection to the server. See [reconnecting](../../user-guide/handset-operations.md#reconnecting-and-resuming).

## Continue to packing

Give the staged container IDs, and any short that is not settled, to the packer. Follow [Packing](packing.md) for single-order totes and mixed totes.
