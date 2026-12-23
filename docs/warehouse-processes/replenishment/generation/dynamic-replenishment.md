# Dynamic demand replenishment

Dynamic replenishment is intended for locations that are pickable but do not have a fixed min/max rule. It starts with order demand rather than a stored threshold and creates temporary work into an eligible pickable location.

## How demand is calculated

The generator groups remaining fulfilment quantity by product and owner, after subtracting active allocations and shipped quantities. Cancelled orders and lines with no remaining quantity are excluded. By default it only considers orders that belong to a wave, but it can be configured with order and wave status filters.

It then subtracts:

- stock currently in eligible dynamic pick locations; and
- open dynamic replenishment quantity already planned into those locations.

If demand remains, the difference becomes the requested replenishment quantity.

Products with a static min/max rule are excluded from this mode. Dynamic destinations must be pickable and must not have a static replenishment trigger.

## Choose a destination

The default destination strategy is **TOP_UP_FIRST**:

1. Prefer a location already holding the same SKU.
2. Otherwise prefer an empty eligible location.
3. Otherwise use another location within the configured SKU limit.

Other strategies are:

| Strategy | Effect |
| --- | --- |
| `TOP_UP_FIRST` | Prefer the same SKU, then empty locations, then other eligible locations. |
| `EMPTY_FIRST` | Prefer empty locations, then same-SKU locations, then other eligible locations. |
| `SORT_SEQUENCE` | Use location sort sequence without prioritising same-SKU or empty locations. |

`max_skus_per_location` limits the number of different SKUs recognised in a dynamic destination. The default is one SKU per location. An optional area limits the destination search.

Dynamic selection does not provide a general capacity, dimensions, weight, hazard, or client-compatibility policy. Those requirements must be represented by the location setup or destination rules.

## Configuration implications

The dynamic generation scheduler supports:

- order statuses to consider;
- whether orders must belong to a wave;
- wave statuses to consider;
- destination area;
- maximum SKUs per location;
- destination strategy;
- batch size; and
- task release status and optional source allocation template.

A blank order-status filter adds no further status restriction beyond the cancellation and remaining-quantity checks. Configure explicit order and wave status lists when only a particular stage of work should drive replenishment.

Dynamic generation is batch-based, with a default maximum of 500 demand groups per run. A busy or infrequently scheduled job can leave demand uncovered even when stock exists in reserve.
