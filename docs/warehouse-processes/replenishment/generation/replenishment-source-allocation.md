# Source allocation and task creation

Replenishment generation reserves source inventory before the task is dispatched. This protects source stock from being allocated to competing work while the replenishment is waiting to be performed.

## Source locations

When no allocation template is supplied, the fallback searches inventory in locations whose type is marked **Replenish From**. It prefers earlier expiry dates and then older stock. Locked locations and stock already allocated or committed to other work are excluded. Stock at the destination itself is never selected as a source.

## Allocation templates

An optional allocation template can provide ordered search rules for replenishment. Each rule returns candidate inventory in the desired order. The demand can be split across multiple candidates when one source does not contain enough available quantity.

Every template step must reference an active search rule. A failed or invalid rule prevents the tasks from being created rather than creating work without a source.

## Resulting tasks

The result is one replenishment task header for each physical source move. A physical source move is grouped by demand, owner, SKU, destination location, source location, and source container. Each allocation within that group becomes a task detail, which records:

- source location;
- source container when applicable;
- destination location;
- planned quantity; and
- the source allocation.

A demand supplied from one source location and container therefore creates one header, even when separate inventory records require multiple allocations. Different source locations or source containers create separate headers. Those headers share the same replenishment reference so they can be traced to the original min/max or dynamic demand, while each remains independently assignable.

If source stock is insufficient, the demand may be partially allocated. The unallocated balance is reported by generation; the system does not silently invent stock or allocate already-reserved quantity.

Task headers and details are released by default, so they are immediately eligible for handset dispatch. Different operators can claim separate source moves for the same demand at the same time. Completing, shorting, or releasing one source move does not change its sibling headers. Tasks can instead be generated as planned when a separate release or supervision step is required.

## Operational implication

Allocation protects the source, but it does not move stock. The operator must complete the task before the destination quantity changes. A source shortage, unavailable destination, invalid rule, or failed generation run produces a skipped/error result and no usable task.
