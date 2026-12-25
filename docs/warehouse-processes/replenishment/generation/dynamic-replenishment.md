# Dynamic demand replenishment

Dynamic replenishment brings stock to a pick location because orders need it. It suits products without a permanent pick location. An administrator sets up the job, and shift managers watch the results.

For products with a fixed location and levels, use [min/max replenishment](min-max-replenishment.md).

## Before you start

- You have pick locations with no min/max rule. Their type is marked **Pick From**.
- Reserve stock is in locations whose type is marked **Replenish From**, or an allocation template covers it.
- Orders are in waves. The standard setting ignores orders that are not.
- You have decided whether several products may share a location.

## How demand is calculated

The job groups what is still needed by product and owner. It takes the ordered quantity and subtracts what is already allocated or shipped. Cancelled orders and lines with nothing left are ignored.

It then subtracts:

- free stock already in dynamic pick locations; and
- open dynamic replenishment on its way to them.

Stock in an OUT-locked location or in a blocked condition does not count as free. If anything is still needed, that is the quantity requested.

A product with a min/max rule for an owner is excluded for that owner. A location with a min/max rule is never used as a dynamic destination.

### Worked example

Orders in waves need 60 units of a product.

| | Units |
| --- | --- |
| Ordered and not shipped | 60 |
| Less already allocated | 15 |
| Still needed | 45 |
| Less free stock in dynamic pick locations | 10 |
| Less open dynamic replenishment | 20 |
| Requested now | 15 |

If the next run finds the same orders, it sees 35 units of open work and requests nothing more.

## Choose a destination

A destination must be in a location type marked **Pick From**, have no min/max rule and have no IN lock. If an area is set, it must be in that area.

The default strategy is **TOP_UP_FIRST**:

1. Prefer a location already holding the same product.
2. Otherwise prefer an empty location.
3. Otherwise use another location within the configured product limit.

| Strategy | Effect |
| --- | --- |
| `TOP_UP_FIRST` | Prefer the same product, then empty locations, then other eligible locations. |
| `EMPTY_FIRST` | Prefer empty locations, then the same product, then other eligible locations. |
| `SORT_SEQUENCE` | Follow the location sort sequence, with no preference for the same product or empty locations. |

`TOP_UP_FIRST` keeps a product together. `EMPTY_FIRST` spreads stock out and keeps older stock separate, but uses more locations.

The destination choice does not consider dimensions, weight, hazards or whether products may be stored together. Use `area_id`, location types and the two limits below to keep unsuitable stock apart.

## Configuration implications

An administrator sets these on the **Generate Dynamic Replenishments** job in **Admin → Scheduler**. The job runs every 60 seconds on a standard installation.

| Setting | Standard value | Effect |
| --- | --- | --- |
| `only_consider_orders_in_waves` | On | Ignore orders that are not in a wave. |
| `order_statuses_to_consider` | Blank | Comma-separated order statuses. Blank adds no restriction. |
| `wave_statuses_to_consider` | Blank | Comma-separated wave statuses. Blank includes all. |
| `area_id` | Blank | Limit destinations to one area. |
| `destination_strategy` | `TOP_UP_FIRST` | The strategy above. |
| `max_skus_per_location` | `99` | How many different products may share a destination. Set `1` to keep one product in each location. |
| `max_units_per_location` | `0` | Most units of a product to send to one location. The rest goes to the next one. `0` means no limit. |
| `batch_size` | `500` | Most product and owner groups to handle in one run. |
| `allocation_template_id` | `0` | The template used to find source stock. `0` uses the default search. |
| `task_header_status`, `task_detail_status` | `RELEASED` | Use `PLANNED` if someone must release tasks first. |

Check `max_skus_per_location` before you go live. The standard value of 99 allows many products to be mixed in one location.

Set `max_units_per_location` if your pick locations are small. Without it, all the demand for a product can go to one location, however large.

If you want replenishment only for a certain stage of work, list the wave statuses. If you leave them blank, early waves can use pick space needed by urgent ones.

## Check it worked

1. Put an order in a wave for a product that has reserve stock but none in a pick location.
2. Wait for the next run and open **Replenishment → Replenishment Tasks**.
3. Check the destination and quantity.
4. After the task is completed, check that the order can be allocated from the new location.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| Demand is ignored | Check that the order is in a wave and that no min/max rule covers the product and owner. |
| No destination is found | Look for pick locations with no rule and no IN lock, in the right area and within the product limit. |
| Too much stock is sent to one location | Set `max_units_per_location`. |
| Products are mixed | Lower `max_skus_per_location`. |
| Some demand waits for later runs | Raise `batch_size` or check that the job is running on time. |
| Tasks exist but stock is late | Raise their [priority](../README.md#monitoring-replenishments). |

## Related guides

- [Source allocation and task creation](replenishment-source-allocation.md)
- [Waves and allocation](../../outbound/waves-and-allocation.md)
- [Scheduled jobs](../../../user-guide/admin/scheduled-jobs.md)
