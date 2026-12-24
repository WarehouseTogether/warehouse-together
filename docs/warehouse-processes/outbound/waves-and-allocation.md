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
| **Active** | Whether the profile can be used. |

The strategy is copied to the wave when it is created. The installed jobs handle two:

| Strategy | Result |
| --- | --- |
| `MULTI_CONTAINER_PICK` | Each order has its own tote or totes. Picked with **Container Picking**. |
| `SINGLES_BULK` | The wave's demand is gathered in a bulk container. Picked with **Bulk Picking**. |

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

## Create and fill a wave

1. Open **Pick → Waves → Waves** and select **Create Wave**.
2. Enter a **Wave Name** and choose a **Wave Profile**. Names must be unique, ignoring upper and lower case. The wave starts as `CREATED`.
3. Select the wave and open **Manage Wave**.
4. Select **Add Orders**. Search, sort or filter the list, then tick orders or use **Select All**.
5. Select **Add Selected**. One request can add up to 500 orders.
6. Check **Current Orders** and the unit columns.

The list shows target, selected, available, assigned and shipped units for each order. **Selected units** is what this wave would take. It can be less than the target when another wave already has part of the order. See [split orders across waves](split-orders-across-waves.md).

To take orders out, select **Remove Orders**, tick them, choose **Remove Selected**, then choose:

| Choice | Effect |
| --- | --- |
| **Remove and deallocate** | The order leaves the wave and its stock becomes free. |
| **Remove only** | The order leaves the wave and keeps its reserved stock. |

As installed, you can add orders only while the wave is `CREATED`. You can remove them while it is `CREATED`, `ALLOCATING` or `ALLOCATED`. Once the wave has pick tasks, defer the quantity instead.

**Remove Wave** on the **Waves** page deletes a wave only if it has never held an order.

## Allocate the wave

1. In **Manage Wave**, select **Queue Allocation** and confirm.
2. Reload the page to see progress. As installed, it does not refresh itself.
3. Wait for the status to become `ALLOCATED`.

This queues the outstanding quantity of each line. Allocation normally starts straight away. A scheduled job picks up anything missed. The engine uses the matching allocation template and its rules. Without a template, it uses stock in location types that allow picking.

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

When the wave is `ALLOCATED`, select **Request Clustering** and confirm. The scheduled job for the wave's strategy creates the tasks. The installed jobs run every 60 seconds.

| Pattern | Result |
| --- | --- |
| Order/container clustering | Keeps orders apart. Creates one or more totes for each order, using product volume and the capacity of the tote type. |
| Bulk-container clustering | Puts the demand for the wave into one bulk container and task by default. The job can be set to split by container capacity. |

Work is put in walking order using the sequence of the source locations. Each task line records the product, quantity, source, container, reservation and order line. Tasks start as `PLANNED`.

The wave becomes `READY` when every allocated quantity has pick work.

## Release the wave

When the wave is `READY`, select **Release Wave** and confirm. Its tasks become `RELEASED` and pickers can take them. Tasks for a held order stay `PLANNED` until the hold is lifted.

A released wave cannot go back. Check the orders and the clustering result first.

| Message | What to do |
| --- | --- |
| "Wave has no assigned quantities" | Add orders. |
| "Some assigned quantities are not fully allocated; allocate or defer the missing balance" | Retry the short lines or select **Defer Unallocated Balance**. |
| "Wave clustering is still in progress" | Wait and reload. |
| "Wave is not ready: current allocations need pick tasks" | Request clustering again. |
| "Wave contains a cancelled order" | Remove the cancelled order. |
| "Wave has already been released" | Reload the page. |

An order that has already shipped part of its quantity can still be in a wave for the rest.

## Finish a released wave

After release, a short can leave some quantity without stock. You have three choices:

- **Retry Allocation** finds more stock. When every order is fully allocated, **Request Clustering** creates extra tasks. They go straight to pickers.
- **Defer Unpicked Balance** sends the unpicked quantity back to the order for another wave.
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
- Allocation and clustering rely on background work. If the scheduler stops, a wave can wait in `ALLOCATING` or `CLUSTERING`.
- Release needs everything assigned to the wave to be allocated. Defer what is missing.

## Related guides

- [Order management](order-management.md)
- [Bulk and trolley picking](bulk-and-trolley-picking.md)
- [Picking](picking.md)
