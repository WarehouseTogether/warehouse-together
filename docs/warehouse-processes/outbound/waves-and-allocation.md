# Waves and allocation

A wave groups orders that should progress through allocation and picking together. Allocation reserves specific inventory for order-line demand. Clustering then turns those reservations into pick tasks and destination containers.

## Configure wave profiles

Use **Waves → Wave Profiles** to create and edit the reusable rules applied to new waves. A profile can define:

- A description and active state.
- An optional SQL order filter.
- Which steps its waves take by themselves: allocate, cluster and release.
- Maximum orders, order lines, and units per wave.
- The wave strategy used by the installed clustering process.

The profile filter is configuration SQL and should be maintained by an administrator who understands the order data model. Test new filters against representative orders before using them operationally.

### Automatic steps

Each profile has three tick boxes. Tick any combination; a step that is not ticked waits for someone to select its button in **Manage Wave**.

| Tick box | What the wave does by itself |
| --- | --- |
| **Allocate Automatically** | Queues orders for allocation as soon as they are added. Add all the orders at once, because the wave accepts no more after that. |
| **Cluster Automatically** | Requests clustering once every line is allocated. |
| **Release Automatically** | Releases the wave once every line has its pick work. |

With all three ticked, a small wave is usually ready to pick a few seconds after its orders are added. Large waves take longer to allocate.

- A wave that is short of stock waits in `ALLOCATING`. It continues when the stock arrives, or when someone selects **Defer Unallocated Balance**.
- The choices are copied to a wave when it is created. Changing a profile affects new waves only.
- The strategy's clustering job still decides how the work is clustered. The profile only decides whether to wait for a person.
- New profiles start with all three off, and so do existing profiles after an upgrade.

## Create and fill a wave

Use **Waves → Waves**, select **Create Wave**, and provide a wave name and profile. New waves start in `CREATED` status.

Select the wave and open **Manage Wave**. The wave-management screen lists eligible and selected orders, with information including customer, ship-by date, line and unit totals, allocation progress, and pick progress.

In the standard page configuration:

- Orders can be added while the wave is `CREATED`.
- Orders can be removed while the wave is `CREATED`, `ALLOCATING`, or `ALLOCATED`.
- An order cannot be removed after release or after linked pick tasks exist.
- Removing an order can also cancel its active allocation-queue rows and release its allocated stock.

## Allocate the wave

Select **Queue Allocation** from the wave-management screen. This adds the outstanding quantity for each order line to the allocation queue. It does not reserve the stock immediately.

The allocation engine processes the queue and searches for suitable inventory. The search can use an allocation template and its ordered rules. When no template is supplied, ordinary pick allocation uses inventory in location types configured with `pick_from` enabled.

To give a wave strategy its own allocation template, add the global setting `wave_allocation_templates`. It holds a JSON object of strategy ID and template code:

```json
{"STORE_PICK": "Store Picking"}
```

Strategies not listed keep the ordinary search of the pick locations.

The **Allocation Queue Manager** job picks up wave lines that have no queue entry, for example after one was dismissed. With `allocation_template_id` at 0 it follows the same rules as **Queue Allocation**. Any other value puts that template on every line it queues.

Use these pages while allocation is running:

- **Allocation → Allocation Queue** — queue status, requested quantity, priority, template, and processing log.
- **Allocation → Allocations List** — successful reservations.
- **Orders → Problem Orders** — waved orders that still have quantity not covered by an allocation or completed shipment.
- **Waves → Waves** — overall wave status and an allocation progress indicator.

The percentage on the Waves table counts a line only when its full required quantity is covered by active `ALLOCATED` or `COMMITTED` reservations.

## Cluster the wave

Once every line is allocated, request clustering from **Manage Wave**, or let the wave do it (see [Automatic steps](#automatic-steps)). Clustering runs as background work and creates pick-task headers and details from the allocations.

The installed clustering jobs support two common patterns:

| Pattern                    | Result                                                                                                                                    |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| Order/container clustering | Keeps orders separate and creates one or more destination containers per order, based on the configured container types and product cube. |
| Bulk-container clustering  | Groups compatible demand across orders into bulk pick work and marks the tasks with the configured bulk-pick subtype.                     |

### Full pallets

The order/container clustering job has two optional settings:

| Setting | Effect |
| --- | --- |
| `created_task_subtype` | Task subtype for the container tasks, so that only the matching handset process picks them. |
| `full_pallet_subtype` | When set, each pallet that is taken whole becomes its own task with this subtype. |

Add the job more than once, with a different `wave_strategy_to_apply`, to cluster strategies in different ways. The demo warehouse does this: store and transfer orders take full pallets from reserve and the rest from the pick faces, one order at a time.

Source work is sequenced by the inventory location's sort order. Generated task details carry the product, planned quantity, source location and container, destination pick container, allocation, and order-line reference.

The standard lifecycle moves through `ALLOCATED`, `CLUSTERING`, `CLUSTERED`, and `READY` as the request is processed and every order line receives pick work.

## Release the wave

Release makes planned pick tasks available to handset operators. The release operation requires selected orders, full active allocation coverage, completed clustering, and a non-cancelled pick task for every order line.

Warehouse Together also refuses release when the wave contains a shipped or cancelled order. When release succeeds, planned pick task headers and details become `RELEASED`, the wave receives its release timestamp, and the linked orders progress to `RELEASED`.

Release is a one-way operational boundary in the current workflow. Resolve allocation problems, verify the selected orders, and confirm the clustering result before releasing. A wave that releases automatically passes the same checks, but nobody looks at it first.

## Wave status

The default lifecycle uses the following progression:

`CREATED` → `ALLOCATING` → `ALLOCATED` → `CLUSTERING` → `CLUSTERED` → `READY` → `RELEASED` → `PICKING` → `PICKED` → `PACKING` → `SHIPPED` → `COMPLETE`

A wave can also be `CANCELLED`. Status is derived from its queue, allocations, task progress, release marker, and downstream shipment activity; it should not normally be edited as a manual progress flag.

## Current limitations

- Allocation and clustering are background operations. The page refreshes their progress, but a stopped or delayed scheduler can leave a wave waiting in `ALLOCATING` or `CLUSTERING`.
- Container clustering depends on valid container types and product cube data. Missing or invalid capacity configuration prevents the clustering job from creating usable tasks.
- Release requires full allocation and has no standard partial-wave override. Remove or correct problem orders before release.
