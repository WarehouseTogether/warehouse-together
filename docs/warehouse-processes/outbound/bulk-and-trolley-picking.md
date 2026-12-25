# Bulk and trolley picking

Most released waves are picked on the handset in one of two ways. **Container Picking** puts each order in its own tote on a trolley. **Bulk Picking** gathers the same goods for many orders in one container, and the packing bench separates them. This guide helps shift managers choose a method, and gives pickers the steps for trolleys and bulk containers. For whole pallets, see [Full Pallet Picking](picking.md#full-pallet-picking).

## Choose a method

| Question | Container Picking | Bulk Picking |
| --- | --- | --- |
| What goes in a container? | One order, or part of one | Goods for many orders |
| Best for | Orders with several lines | Many small orders for the same products |
| Walking | One route for all the totes on the trolley | One stop for each group of matching stock |
| Work at the bench | Pack the tote | Separate the goods by order, then pack |
| Labels to prepare | Tote and trolley barcodes | A barcode for each planned bulk container |
| Wave strategy | `MULTI_CONTAINER_PICK` | `SINGLES_BULK` |
| Handset menu | **Pick → Container Picking** | **Pick → Bulk Picking** |

The [wave profile](waves-and-allocation.md#configure-wave-profiles) decides the method. A picker cannot switch a wave from one to the other. Container Picking leaves out tasks marked `BULK_PICK`, `STORE_PICK` or `FULL_PALLET`. Bulk Picking takes only tasks marked `BULK_PICK`.

### Example

Forty orders each want one unit of the same product. The figures are examples.

- With Container Picking, 40 totes are needed. At the standard limit of 10 totes for each trolley, that is 4 trips.
- With Bulk Picking, one stop picks 40 units. The packer then scans the goods and closes 40 cartons.

If each order wanted six different products, most of the saving would be lost at the bench. Container Picking would suit those orders better.

## Before you start

- The wave is released.
- Trolleys, and cages if used, exist as active equipment and have a location. See [products, locations and containers](../../user-guide/master-data.md).
- Totes have barcodes and are empty.
- The staging location exists. The installed value is `PACK_IN`.
- For bulk work, a container with the planned container's label is at hand.

## Set up a trolley

Setup is the first part of **Container Picking**. The handset checks that there is work before it asks for anything.

1. Open **Pick → Container Picking**.
2. At **Scan a trolley to start**, scan the trolley.
3. Scan an empty tote. The handset takes the next task, links it to that tote, and shows how many tasks are assigned.
4. Put the tote on the trolley and scan the next one.
5. Select **Complete (No More Totes)**, or carry on to the limit.
6. Follow the [container picking steps](picking-methods/container-picking/README.md).

One tote takes one task. The task with the highest priority comes first, then the oldest. An order that needs several totes has several tasks.

**Back** asks "Are you sure you want to go back? This will release all totes." If you agree, the tasks go back to the queue.

### Resume a trolley

Scan the same trolley. The handset works out where you were:

| Message | Meaning |
| --- | --- |
| "Trolley already assigned - continuing tote assignment." | Setup was not finished. |
| "Picking already started on trolley - resuming picking tasks." | Some picks are left. |
| "Picked totes are waiting for staging. Resuming drop-off." | Picking is finished. Drop off the totes. |

### Trolley and tote problems

| Message | What to do |
| --- | --- |
| "No picking work is currently available" | Select **Try Again** later, or scan a trolley that has work to resume. |
| "Trolley does not exist" | Check the barcode. Ask for the equipment to be set up. |
| "Invalid equipment type. Allowed types are …" | Use a trolley of an allowed type. |
| "Trolley already being used" | Another person has it. Use a different trolley. |
| "Trolley has inventory - trolley must be empty to start assigning totes." | Find out what is on it and move that stock first. |
| "Container has inventory - cannot be used." | Use an empty tote. Ask a supervisor to check the full one. |
| "Container is already in use" | The tote belongs to another task. Use a different one. |
| "Container is the wrong type" | Use a tote of the configured type. |
| "No available tasks to assign" | Every task has been taken. Complete the setup. |

## Pick in bulk

1. Open **Pick → Bulk Picking**.
2. At **Scan Picking Equipment**, scan the trolley or cage. The handset skips this if you are already logged on to one.
3. The handset gives you the next bulk task. If you left one unfinished, you get that one first.
4. Go to the location shown and scan it. The screen shows the product, quantity, number of order lines, lot, expiry and destination container.
5. Scan the product.
6. Enter the quantity picked. If it is less than asked for, choose a reason.
7. Scan the destination container.
8. Repeat until the task is finished.
9. At **Drop … at staging**, move the container there and scan the location.

The handset adds together lines that share the same product, source, owner, lot, expiry, attributes and destination. You make one pick for the group and the system shares the units between the order lines.

The destination is the container planned when the wave was clustered. Put that identity on the real container before you start. You cannot pick into any spare tote.

To stop, choose the exit option and answer **Yes** to **Exit bulk picking?**. The rest of the task goes back to the queue. What you already picked stays picked. Tell the supervisor where the container is.

### When a bulk pick is short

The units found go to the order lines in task order. Earlier lines are filled first. Later lines take the short.

For example, three orders need 5, 5 and 4 of a product, 14 in all, and only 11 are found. The first two get 5 each and the third gets 1, with 3 short. That is 5 + 5 + 1 + 3 = 14.

See [short picks](picking.md#short-picks) for what happens next. Bulk Picking does not look for replacement stock during the pick.

### Bulk problems

| Message | What to do |
| --- | --- |
| "No bulk picking work found" | Check that the wave uses `SINGLES_BULK` and is released. |
| "staging_location_id is required for Bulk Picking" | Ask an administrator to set the staging location. |
| "Cannot overpick this group" | Count again. Put the extra units back. |
| "Short picking is not allowed" | Tell the supervisor. The site has turned shorts off. |
| "Pick changed. Refreshing work." | The stock or task changed. Read the new instruction before you pick. |

## How bulk work is found

An administrator can change `work_selection_mode`:

| Value | The picker |
| --- | --- |
| `AUTO_NEXT` (installed) | Is given the next task. |
| `SCAN_TASK_REFERENCE` | Scans a task reference. |
| `SCAN_CONTAINER` | Scans a planned container. |
| `SCAN_WAVE` | Scans a wave. |

## Settings to agree

| Setting | Installed value | Effect |
| --- | --- | --- |
| `max_containers_per_trolley` | `10` | The most totes on one trolley. |
| `pick_container_type` | `TOTE` | The tote type that setup accepts. |
| `create_container_if_does_not_exist` | On | An unknown tote barcode creates the tote. |
| `excluded_task_subtype` | `BULK_PICK,STORE_PICK,FULL_PALLET` | Tasks that Container Picking leaves for other processes. |
| `VALID_EQUIPMENT_TYPES` | `TROLLEY` | The equipment allowed for Container Picking. Bulk Picking also allows `CAGE`. |
| Bulk clustering `split_by_container_capacity` | Off | Off gives one container for the wave. On splits by capacity. |

If you upgraded from 0.3 or earlier, check `excluded_task_subtype` before you use store or full pallet tasks. An upgrade keeps a saved value, which may be only `BULK_PICK`.

Handset settings are in [Handset processes](../../user-guide/admin/handset-processes.md). The clustering setting is on the job in [Scheduled jobs](../../user-guide/admin/scheduled-jobs.md).

If one wave will not fit in one container, turn on splitting or use smaller waves. With splitting off, the system does not check that the goods will fit.

## Limits

- Tasks are not chosen by zone, skill or how close the picker is. The order is priority, then age.
- There is no separate handset step that picks an order straight into its shipping carton. Pack picked totes at the [bench](packing.md).
- There is no put wall or sortation screen. Bulk goods are separated at the packing bench.

## Related guides

- [Picking](picking.md)
- [Packing a mixed tote](packing.md#separate-a-bulk-or-mixed-tote)
- [Waves and allocation](waves-and-allocation.md)
