# Scheduled jobs and data automations

Two tools do work in the background. The **Scheduler** repeats jobs such as allocation and replenishment. **Data Automations** run SQL at the moment a record changes. Both are for administrators.

## How the scheduler behaves

- A job repeats after a set number of seconds. It cannot be set to a time of day or a day of the week.
- The next run is counted from when the last one finished. A job never overlaps itself.
- A paused job does not run until you resume it, and then waits one full interval.
- One scheduler service runs all jobs. If it stops, waves are no longer clustered, replenishment is not created and missed allocation is not picked up, but operators can finish work already released.

## The jobs that come with the system

| Job | Every | What it does |
| --- | --- | --- |
| **Allocation Queue Manager** | 60 s | Finds wave lines that need stock but have no queue entry, and adds them to the allocation queue. |
| **Allocation Queue Processor** | 60 s | Reserves stock for the queue in priority order, and retries failed entries. It also takes any [automatic wave step](../../warehouse-processes/outbound/waves-and-allocation.md#automatic-steps) that was missed. |
| **Cluster Wave by Order Container** | 5 s | Turns the reservations of `MULTI_CONTAINER_PICK` waves into picks, with `TOTE` containers for each order. |
| **Cluster Wave by Bulk Container** | 5 s | Does the same for `SINGLES_BULK` waves, which are picked in bulk. |
| **Generate Replenishments** | 60 s | Creates moves to pick locations that are below their minimum. |
| **Generate Dynamic Replenishments** | 60 s | Creates moves to meet order demand. |
| **Reprioritize Move Tasks** | 600 s | Raises the priority of replenishments that are holding up an order. |
| **Clear Serials After Leaving FULL** | 30 s | Tidies serial numbers when an item stops tracking every unit. |

No job starts another one. Each looks for records that are ready for its own step. A wave's orders are normally queued and allocated as soon as someone selects **Queue Allocation**, or when orders are added to a wave that allocates automatically. The two allocation jobs pick up what was missed. The clustering jobs act on waves waiting to be clustered. See [waves and allocation](../../warehouse-processes/outbound/waves-and-allocation.md).

Four more jobs are available but are not installed.

| Job | What it does |
| --- | --- |
| **Allocate Orders** | Runs the allocation queue in one call. |
| **Clustering Request Manager** | Marks allocated waves as waiting for clustering. |
| **Inventory integrity** | Counts stock records that do not add up. It changes nothing. |
| **Reconcile warehouse lifecycle** | Works out the status of open orders and waves again. |

**Inventory integrity** is worth adding, for example every 3,600 seconds. **Operations** then warns you when it finds something.

## Use the Scheduler page

Open **Admin → Scheduler**. It lists each job, how often it runs and whether it is **Active** or **Paused**.

| Action | What it does |
| --- | --- |
| **Run now** | Runs the job once, now. |
| **Configuration settings** | Changes how the job behaves. Press **Save Changes**. |
| **Edit timing** | Changes the interval. |
| **Pause** / **Resume** | Stops and restarts it. |
| **Delete job** | Removes it from the schedule. |

**Run now** waits only 5 seconds for an answer. A longer job can show an error while it is still running. Check its history on **Admin → Operations → Scheduler** before you press it again. That page shows the last 20 runs of each job, with the duration and the type of error. Clustering runs in a row that found nothing are shown as one.

### Add a job

1. Press **New**.
2. Enter a **Job Name**. Use one of your own, not the name of a supplied job.
3. Choose the **Function Reference**, which is the work to do.
4. Enter the **Interval** in seconds and press **Create Job**.
5. Press **Sync Library** so that its settings appear, then open **Configuration settings**.
6. Press **Run now** and check the result under **Operations**.

You can add the same function twice with different settings. For example, one clustering job can handle `MULTI_CONTAINER_PICK` waves and another can handle a strategy of your own with [full pallets](../../warehouse-processes/outbound/waves-and-allocation.md#full-pallets).

### Settings worth knowing

| Job | Setting | Supplied value | Meaning |
| --- | --- | --- | --- |
| Allocation Queue Manager | `wave_statuses_to_queue` | `ALLOCATING` | Wave statuses to include. |
| | `order_statuses_to_queue` | `NEW` | Order statuses to include. |
| | `wave_profile_ids` | `single_line_orders, multi_line_orders` | IDs of the wave profiles to include. Blank includes all. |
| | `order_types` | blank | Limits the job to some order types. |
| | `allocation_template_id` | `0` | `0` follows the same rules as **Queue Allocation**. Any other value puts that [allocation template](../../warehouse-processes/outbound/waves-and-allocation.md#choose-an-allocation-template-for-a-strategy) on every line the job queues. |
| Cluster Wave jobs | `allowed_containers` | `TOTE` | Container types that picks can use. These must exist. |
| | `wave_strategy_to_apply` | One strategy for each job | The wave strategy the job clusters. |
| | `task_header_status` | `PLANNED` | Status given to new picks. `PLANNED` picks wait for release. |
| Both replenishment jobs | `task_header_status`, `task_detail_status` | `RELEASED` | `RELEASED` moves go straight to operators. Use `PLANNED` to review them first. |
| Generate Dynamic Replenishments | `area_id` | blank | Limits destinations to one area. |
| | `max_skus_per_location` | `99` | Different items allowed in one destination. |
| | `max_units_per_location` | `0` | Units of an item sent to one location. `0` means no limit. |
| Reprioritize Move Tasks | `blocked_allocation_replen_priority` | `70` | The priority given. |

Each setting has a description on the page. Change one at a time, run the job once and check the result.

**Allocation Queue Manager** queues only the lines that match every filter you fill in. The supplied `wave_profile_ids` are example IDs. Profiles that you create on screen have other IDs, so the supplied job does not cover them. Enter your own IDs, or clear the setting to include every profile. While any wave filter is filled in, the job leaves out orders that are not in a wave.

## Upgrades reset the supplied jobs

Each upgrade puts the eight supplied jobs back to their supplied interval, settings and active state. It also adds back any that you deleted. A job you paused will be running again after an upgrade.

Record your settings before an upgrade and check them afterwards. To avoid this for a job you have changed a lot, add your own job with the same function and your own name. The upgrade leaves that one alone, but it will still turn the supplied job back on, so pause that again.

## Data automations

A data automation runs a database function when a row is added, changed or deleted in a table. Use one for a small rule that must always happen, such as filling in a default. It needs someone who knows PostgreSQL. Try it on a test system first: **if the function fails, the change that triggered it fails too**, so a mistake can stop receiving or picking.

1. Open **Admin → Data Automations** and press **New Automation**.
2. Enter a **Display name** and an identifier.
3. Enter the **Table name** with its schema, such as `wms.orders`.
4. Choose the **Timing**: `AFTER` the change is saved, or `BEFORE`, which can alter the row first.
5. Choose the **Events**: `INSERT`, `UPDATE` and `DELETE`.
6. Save, then press **Add Function** and enter the function's SQL. Several functions run in the order shown.
7. Press **Apply**.

Saving stores the definition only. **Apply** puts it into the database. To change an automation that is running, edit it, press **Disable**, then **Apply** again. Disable it before you change its identifier or table, or the old trigger is left behind.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| Orders are not being allocated | Check that both allocation jobs are active and that their last runs succeeded. Then see [waves and allocation](../../warehouse-processes/outbound/waves-and-allocation.md). |
| No job has run lately | The scheduler service is not running. **Operations** shows **Unavailable · Scheduler**. |
| "Interrupted · outcome unknown" in the history | The service stopped during the run. Check the records before running it again. |
| Too many replenishments, or none | Check the minimum and maximum levels before the job. See [replenishment](../../warehouse-processes/replenishment/README.md). |
| Saving a record fails after an automation was applied | Press **Disable** on the automation, then correct its function. |

## Related guides

- [Monitoring](monitoring.md)
- [Scheduler service](../../components/scheduler/overview.md), for running it
