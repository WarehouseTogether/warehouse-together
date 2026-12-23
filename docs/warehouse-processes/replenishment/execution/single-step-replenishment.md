# Replenishment task execution

Generated replenishment work is executed on the handset through **Move → Single Step Replen**. The process works from generated `REPLENISHMENT` tasks and does not allow the operator to choose an unrelated SKU or destination.

## Handset steps

1. Optionally select an area and optionally scan a starting location for walk-order dispatch.
2. Take the next replenishment task. The handset resumes the user's in-progress task when one exists.
3. Scan or confirm the source location.
4. Scan or confirm the product.
5. Enter the quantity. The planned task quantity is shown as the recommended quantity.
6. If the quantity is lower than planned, confirm the difference and, when enabled, select an under-replenishment reason.
7. Scan or confirm the destination location.
8. Complete the task step. The service performs the allocated inventory move and reports success or the failure reason.

The default process requires source-location, product, and destination scans. Each can be configured differently. The destination is the task destination; this process does not provide a free destination search like directed putaway.

The handset prefers work already in progress for that user, then selects work by priority and warehouse walk order. A user can return to an earlier step or release the task when backing out.

When one replenishment demand needs stock from multiple sources, each distinct source location and source container is dispatched as its own task header. Multiple allocations for the same owner, SKU, destination, source location, and source container remain together as details on that header. Operators claim separate headers independently, so distinct physical source moves can be worked concurrently. The shared replenishment reference keeps the related moves traceable as one original demand.

## Quantity differences

Over-replenishment is blocked by default and can be enabled in the process settings. The operator may confirm less than the planned quantity after confirming the difference.

When the confirmed quantity is lower, the system moves the confirmed quantity, records the actual quantity, and marks the task detail short. If configured, the handset asks for an under-replenishment reason code.

The missing quantity is not automatically turned into a new replenishment request by the handset flow. Supervisors should decide whether to investigate stock accuracy, release new work, or correct the source setup.

## Completion behavior

The inventory move is recorded only when the task step is completed. Completing a generated task releases its active replenishment allocation and updates the task status. A generated task is therefore not evidence that stock has already reached the pick location.
