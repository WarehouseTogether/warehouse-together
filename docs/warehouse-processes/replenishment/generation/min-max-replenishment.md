# Min/max replenishment

A min/max rule keeps a product in stock at a fixed pick location. When the location runs low, the system creates a task to top it up. A Superuser sets the rules. Shift managers watch the results.

## Before you start

- The product and pick location exist, and the location type is marked **Pick From**.
- The stock owner is active and belongs to the product's client.
- Reserve stock is in locations whose type is marked **Replenish From**, or an allocation template covers it.
- The location is meant for this product. You will only top it up with this product under this rule.

## Configure a min/max rule

1. Open **Replenishment → Replenishment Setup** and choose **Create Pickface**.
2. Fill in the form:

| Setting | Meaning |
| --- | --- |
| Location | The pick location to keep filled |
| Item | The product stored there |
| Owner | The stock owner |
| Min | Work is created when stock falls below this level |
| Max | The level to restore the location to |

3. Save, then check the rule appears in the list.

You cannot create two rules for the same location, product and owner. Min must not be greater than max, and neither can be negative. To change a rule, select it and choose **Edit Min Max**.

Quantities are in base units. If a case holds 12 and you want two to five cases, enter 24 and 60.

### Choose the levels

- **Max** is what fits safely in the location. The system does not check space.
- **Min** should cover what you pick while a worker fetches more. For example, if you pick 20 units an hour and a top-up takes up to 90 minutes in a busy period, start with a minimum of at least 30.
- Leave a sensible gap between the two. If min and max are close, workers make many small trips.
- Choose a max that suits full cases or pallets. The system requests the exact shortage and does not round it to a case.

## How the rule generates work

A task is created only when:

`current quantity + open replenishment quantity < min`

The requested quantity is:

`max - (current quantity + open replenishment quantity)`

Current quantity counts stock in a usable condition. Damaged stock in the pick location does not count.

### Worked example

A rule has a minimum of 10 and a maximum of 30.

| In the location | Open replenishment | Result |
| --- | --- | --- |
| 12 | 0 | No task. 12 is not below 10. |
| 10 | 0 | No task. The level must be below the minimum. |
| 4 | 0 | Task for 26. |
| 4 | 26 | No task. 4 + 26 = 30. |
| 4 | 5 | Task for 21. 4 + 5 = 9, and 30 - 9 = 21. |

If reserve holds only 15 when the rule asks for 26, a task is created for 15. If there is none, the request waits and is tried again when stock changes. See [source allocation](replenishment-source-allocation.md).

## Read the setup list

**Replenishment Setup** shows each rule with **Location Inventory**, **Replenishments In Progress** and **Available Inventory**. Use it to see whether a rule is working before you change the levels.

## Operational implications

Min/max works from stock levels, not orders. It can fill a location before any order needs it, and one large order can still empty it. For a planned peak, raise the levels in good time or use [dynamic replenishment](dynamic-replenishment.md) for products without a fixed location.

The **Locations Below Min** page is a list of exceptions. It does not create work. The **Generate Replenishments** job does, every 60 seconds on a standard installation.

## Checks before enabling a rule

- The destination is the intended pick location.
- The product and owner are compatible.
- The location has a suitable location type for picking.
- Source locations are marked **Replenish From** and contain available stock.
- The generation job runs often enough for the site's outbound activity.

## Check it worked

1. With the location below its minimum, wait for the next run.
2. Open **Replenishment → Replenishment Tasks** and find the task for the location.
3. Check the quantity against the calculation above.
4. After the worker completes it, check that **Locations Below Min** no longer lists the location.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| No task is created | Work through the table in [supervisor checks](../README.md#supervisor-checks-and-recovery). |
| The task is smaller than expected | Reserve stock was short. Check for reserved, held or blocked stock. |
| Tasks are created too often | Lower the minimum or raise the maximum. |
| Too much stock arrives | Lower the maximum. Open tasks keep their quantity. |

## Generation settings

An administrator sets these on the **Generate Replenishments** job in **Admin → Scheduler**.

| Setting | Standard value | Effect |
| --- | --- | --- |
| `allocation_template_id` | `0` | The template used to find source stock. `0` uses the default search. |
| `task_header_status`, `task_detail_status` | `RELEASED` | Use `PLANNED` if someone must release tasks before workers see them. |

Integrators can run generation with `POST /api/replenishments/generate-min-max`.

## Related guides

- [Replenishment overview](../README.md)
- [Replenishment task execution](../execution/single-step-replenishment.md)
