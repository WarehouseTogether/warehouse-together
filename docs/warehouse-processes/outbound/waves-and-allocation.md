# Waves and allocation

A wave groups order quantities that should go through allocation and picking together. Allocation reserves particular stock for each order line. Clustering then turns those reservations into pick tasks and containers. Release gives the tasks to pickers.

This guide is for shift managers. Wave profiles need an administrator.

## Before you start

- Orders exist, have lines and are not on hold.
- Stock is in locations that can be picked from.
- Products have dimensions, and pick container types have a capacity.
- An active wave profile exists for the way you want to pick.
- The allocation and clustering jobs are running in **Admin → Scheduler**. See [Scheduled jobs](../../user-guide/admin/scheduled-jobs.md).

## Configure wave profiles

Open **Pick → Waves → Wave Profiles** and select **Create New Profile (From Scratch)** or **Edit Profile**.

| Field | Meaning |
| --- | --- |
| **Profile Name** | The name shown when creating a wave. |
| **Description** | Notes for whoever chooses it. |
| **Wave Strategy** | Decides which clustering job creates the pick tasks. |
| **Selection SQL** | Optional rule for which order lines, and how much of each, can join the wave. |
| **Allocate Automatically**, **Cluster Automatically**, **Release Automatically** | Which steps its waves take by themselves. See [automatic steps](#automatic-steps). |
| **Active** | Whether the profile can be used. |

The strategy is copied to the wave when it is created. The installed jobs handle two:

| Strategy | Result |
| --- | --- |
| `MULTI_CONTAINER_PICK` | Each order has its own tote or totes. Picked with **Container Picking**. |
| `SINGLES_BULK` | The wave's demand is gathered in a bulk container. Picked with **Bulk Picking**. |

Any other strategy needs its own clustering job. See [full pallets](#full-pallets) for an example.

### Selection SQL

Leave this blank to offer every available line. Otherwise enter one read-only query over `wave_candidates`. It must return `orderline_id`. It may also return a whole-number `quantity`. Without one, the whole available quantity is used.

```sql
SELECT orderline_id
FROM wave_candidates
WHERE order_type = 'WEB'
  AND ship_by_date < CURRENT_DATE + 2
```

`WEB` is an example value. The columns you can use are:

| Group | Columns |
| --- | --- |
| Order | `order_id`, `customer`, `order_type`, `creation_date`, `ship_by_date`, `client_id` |
| Line | `orderline_id`, `product_id`, `owner_id` |
| Quantity | `ordered_quantity`, `fulfilment_quantity`, `shipped_quantity`, `assigned_remaining_quantity`, `available_quantity`, `unallocated_quantity` |

Do not use semicolons or return the same line twice. Held and cancelled orders are never offered. Try a new rule on a test wave before using it on a live shift.

### Automatic steps

Each profile has three tick boxes. Tick any combination; a step that is not ticked waits for someone to select its button in **Manage Wave**.

| Tick box | What the wave does by itself |
| --- | --- |
| **Allocate Automatically** | Queues orders for allocation as soon as they are added. If the wave also clusters automatically, add all the orders at once, because it accepts no more once clustering starts. |
| **Cluster Automatically** | Requests clustering once every line is allocated. |
| **Release Automatically** | Releases the wave once every line has its pick work. |

With all three ticked, a small wave is usually ready to pick a few seconds after its orders are added. Large waves take longer to allocate.

- A wave that is short of stock waits in `ALLOCATING`. It continues when the stock arrives, or when someone selects **Defer Balance**.
- The choices are copied to a wave when it is created. Changing a profile affects new waves only.
- The strategy's clustering job still decides how the work is clustered. The profile only decides whether to wait for a person.
- New profiles start with all three off, and so do existing profiles after an upgrade.

## Create and fill a wave

1. Open **Pick → Waves → Waves** and select **Create Wave**.
2. Enter a **Wave Name** and choose a **Wave Profile**. Names must be unique, ignoring upper and lower case. The wave starts as `CREATED` and opens in **Manage Wave**. To open it again, select its name in the **Waves** list.
3. On the **Orders** tab, select **Add Orders**. The list holds the orders that the profile selects and that still have units to wave.
4. Search, sort or filter the list, then tick orders. To take every order that matches, up to 5,000 at once, tick the box in the heading and choose **Select all**.
5. Select **Add To Wave**.
6. Check the **Orders** and **Lines** tabs.

**Units To Wave** is what this wave would take. It can be less than the order's total when another wave already has part of the order. See [split orders across waves](split-orders-across-waves.md).

To take orders out, tick them on the **Orders** tab, then choose:

| Button | Effect |
| --- | --- |
| **Remove And Release Stock** | The order leaves the wave and its stock becomes free. |
| **Remove, Keep Stock Reserved** | The order leaves the wave and keeps its reserved stock. |

You can add and remove orders until clustering starts. If you add orders after allocating, allocate again. Once the wave has pick tasks, defer the quantity instead.

**Cancel Wave** gives back all reserved stock and all orders, so they can go on another wave. It is not available once there is pick work.

A button that cannot be used yet is grey. Hold the pointer over it to see why.

**Remove Wave** on the **Waves** page deletes a wave only if it has never held an order.

## Allocate the wave

1. In **Manage Wave**, select **Queue Allocation** and confirm.
2. Watch the progress. The page updates by itself while the wave is being worked on.
3. Wait for the status to become `ALLOCATED`.

This queues the outstanding quantity of each line. Allocation normally starts straight away. A scheduled job picks up anything missed. The engine uses the matching allocation template and its rules. Without a template, it uses stock in location types that allow picking.

### Choose an allocation template for a strategy

An administrator can give a wave strategy its own allocation template. Add `wave_allocation_templates` in **Admin → Global Settings → Parameters**. It holds a JSON object of strategy ID and template code:

```json
{"STORE_PICK": "Store Picking"}
```

Strategies not listed keep the ordinary search of the pick locations. If a listed template does not exist, waves of that strategy cannot be queued.

### Follow the queue

Watch **Pick → Allocation → Allocation Queue** for progress:

| Status | Meaning |
| --- | --- |
| Queued | Waiting to be processed. |
| Processing | Being worked on now. |
| Completed | Finished. |
| Failed | Not enough suitable stock. It is tried again when stock changes, and by a regular sweep. |
| Error | A rule, template or data problem. A person must correct it and retry. |
| `HELD` | Waiting for a supervisor, for example after stock was unpicked. |

A held request does not restart by itself. Use **Retry Allocation** on **Problem Orders**, or **Queue for Allocation** on **Unallocated Orders**. The Allocation Queue page itself has no release button.

The **Allocation %** on the **Waves** page is based on units. It compares allocated and shipped units with the units the wave must supply. For lines that are short, follow [find allocation problems](order-management.md#find-allocation-problems).

## Cluster the wave

When the wave is `ALLOCATED`, select **Request Clustering** and confirm, or let the wave do it (see [automatic steps](#automatic-steps)). The scheduled job for the wave's strategy creates the tasks. The installed jobs look for work every 5 seconds.

| Pattern | Result |
| --- | --- |
| Order/container clustering | Keeps orders apart. Creates one or more totes for each order, using product volume and the capacity of the tote type. |
| Bulk-container clustering | Puts the demand for the wave into one bulk container and task by default. The job can be set to split by container capacity. |

Work is put in walking order using the sequence of the source locations. Each task line records the product, quantity, source, container, reservation and order line. Tasks start as `PLANNED`.

The wave becomes `READY` when every allocated quantity has pick work.

### Full pallets

The **Cluster Wave by Order Container** job has two optional settings:

| Setting | Effect |
| --- | --- |
| `created_task_subtype` | Task subtype for the container tasks, so that only the matching handset process picks them. |
| `full_pallet_subtype` | When set, each pallet that is taken whole becomes its own task with this subtype. Use `FULL_PALLET` for the installed [Full Pallet Picking](picking.md#full-pallet-picking). |

A pallet is taken whole when one reservation takes everything on it and no container is inside it. Any other quantity goes into containers as usual.

Add the job more than once, with a different `wave_strategy_to_apply`, to cluster strategies in different ways. The demo warehouse does this: store and transfer orders take full pallets from reserve and the rest from the pick faces, one order at a time.

## Release the wave

When the wave is `READY`, select **Release Wave** and confirm. Its tasks become `RELEASED` and pickers can take them. Tasks for a held order stay `PLANNED` until the hold is lifted.

A released wave cannot go back. Check the orders and the clustering result first. A wave that releases automatically passes the same checks, but nobody looks at it first.

| Message | What to do |
| --- | --- |
| "Wave has no assigned quantities" | Add orders. |
| "Some assigned quantities are not fully allocated; allocate or defer the missing balance" | Retry the short lines or select **Defer Balance**. |
| "Wave clustering is still in progress" | Wait. The page updates by itself. |
| "Wave is not ready: current allocations need pick tasks" | Request clustering again. |
| "Wave contains a cancelled order" | Remove the cancelled order. |
| "Wave has already been released" | Reload the page. |

An order that has already shipped part of its quantity can still be in a wave for the rest.

## Finish a released wave

After release, a short can leave some quantity without stock. You have three choices:

- **Queue Allocation** looks for more stock. When every order is fully allocated, **Request Clustering** creates extra tasks. They go straight to pickers.
- **Defer Balance** sends the unpicked quantity back to the order for another wave.
- **Finish Wave** defers everything left and closes the wave. Picked stock must ship first.

[Split orders across waves](split-orders-across-waves.md) has a worked example.

## Example: a wave from start to release

These figures are examples. Three orders need 12, 8 and 5 units.

| Step | Wave status | Allocated | Allocation % |
| --- | --- | --- | --- |
| Orders added | `CREATED` | 0 of 25 | 0 |
| Allocation run, with 5 units short | `ALLOCATING` | 20 of 25 | 80 |
| Stock replenished and allocation retried | `ALLOCATED` | 25 of 25 | 100 |
| Clustering finished | `READY` | 25 of 25 | 100 |
| Released | `RELEASED` | 25 of 25 | 100 |

## Wave status

The usual order is:

`CREATED` → `ALLOCATING` → `ALLOCATED` → `CLUSTERING` → `CLUSTERED` → `READY` → `RELEASED` → `PICKING` → `PICKED` → `PACKING` → `SHIPPED` → `COMPLETE`

A wave with accepted shorts can show `PICKED_WITH_SHORTS` and `COMPLETE_WITH_SHORTS`. A wave can also be `CANCELLED`. `PACKING` means that stock is on an open shipment. The system works out the status from the work, so do not treat it as a progress flag to edit.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| The wave stays `ALLOCATING` | Look for Failed or Error rows in **Allocation Queue**. Then check that the allocation jobs are running. |
| The wave stays `CLUSTERING` | Check the clustering job for that strategy. Then check product dimensions and container types. |
| "One unit of allocation … exceeds the largest container capacity" | Correct the product dimensions or allow a larger container type. |
| "On hold, so cannot be waved: …" | Take the order off hold or leave it out. |
| "Assignments can only be added or removed before clustering and release" | Create another wave for the extra orders. |
| "Wave quantity exceeds the available balance for order line …; refresh and retry" | Someone used the quantity in another wave. Reload and add it again. |

## Current limitations

- There is no button to cancel a wave. Remove its orders, defer its balance or finish it. The API has a cancel route.
- You cannot type a smaller quantity for one line on screen. A quantity split comes from the profile's **Selection SQL**.
- Allocation and clustering rely on background work, and so do automatic steps. If the scheduler stops, a wave can wait in `ALLOCATING` or `CLUSTERING`.
- Release needs everything assigned to the wave to be allocated. Defer what is missing.

## Related guides

- [Order management](order-management.md)
- [Bulk and trolley picking](bulk-and-trolley-picking.md)
- [Picking](picking.md)
