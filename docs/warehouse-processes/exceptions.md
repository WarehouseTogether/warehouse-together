# Resolve warehouse exceptions

This guide is for supervisors and inventory controllers. It connects operator errors to a recovery owner and a completion check. Local approval policy must identify who may accept a shortage, adjust stock, release a hold, or dispatch goods.

## Establish what happened

Record the operation, time, user, document/task/container reference, intended quantity, and exact error. Check the current document status, physical stock, and transaction history before retrying a stock-changing action. A lost response can follow a successful commit; the current handset retries a receipt submission with the same reference to prevent duplicate stock. Starting a new receipt is a new submission, so check the recorded result before starting again.

| Exception | Owner and recovery | Evidence before resuming |
| --- | --- | --- |
| Wrong item, over-receipt, or closed PO/return | Receiver stops; supervisor checks the delivery and source document. Correct expected data only when authorised. | Correct document remains receivable and recorded receipt totals match physical arrival. |
| Receipt response lost or possible duplicate | Supervisor searches receipts by reference/product/container/time and checks inventory. Escalate an ambiguous result to support. | Determine whether stock was recorded before submitting again; reconcile any duplicate through the approved correction process. |
| No putaway destination or destination rejected | Supervisor checks locks, location eligibility, and directed rule. Use an allowed manual destination only where the process permits it. | Stock/container location agrees with the completed movement. |
| Replenishment not generated or short | Supervisor checks min/max or demand rules, eligible reserve stock, allocations, and scheduler results; inventory controller investigates physical differences. | Correct source stock and a usable task exist, then destination stock agrees after execution. |
| Wave waiting in allocation/clustering | Administrator checks scheduler/queue failure; supervisor checks shortages, rules, and product/container capacity data. | Queue progresses and usable tasks exist before release. |
| Allocation failure despite visible stock | Supervisor uses **Problem Orders → View Problem Lines → Diagnose**, then checks owner, holds, lot/expiry, and eligible pick locations. Correct the cause and retry the affected line/order. | Active allocation covers the intended demand. Product-wide available totals alone are insufficient. |
| Short pick | Picker records the actual quantity and reason; supervisor follows the configured requeue/reallocation or accepted-short policy. Count the source when required. | Replacement work is completed or fulfilment is explicitly reduced; original ordered quantity remains available for audit. |
| Interrupted task or equipment still assigned | Supervisor inspects task status, user/equipment claim, container contents, and completed details. Resume the supported process or escalate a stale claim. | One operator owns the remaining work and already completed quantities are not picked twice. |
| Packing error or lost completion response | Packer stops; supervisor inspects source tote, newly created carton, and item movements before restarting. | Physical carton contents match saved stock; remaining requirements are known. |
| Label/worksheet not printed | Administrator checks template, print queue, worker, and printer. Reprint the existing reference via the configured workflow. | Physical label scans to the existing container/document; no duplicate stock operation was used to obtain it. |
| Wrong or missing loading container | Shipper checks live journey plan and actual location; supervisor resolves assignment, unloads/reopens where needed, or authorises left-offs. | Loaded content matches the departing plan; leftovers have a replanning owner. |
| Count variance, damage, or unexplained loss | Inventory controller investigates, performs the appropriate count/adjustment, and resolves suspense when approved. | Physical stock, stock layers, and audit transactions reconcile. |
| WMS and external system disagree | Integration owner compares external IDs, accepted quantities, and acknowledgements before replaying messages. | Both systems agree without a duplicated receipt/order/shipment. |

## Order amendments and cancellation

Before processing, the standard manual flow allows adding lines while the order is `NEW`, and editing exposed header fields. It does not provide general existing-line edit/delete controls.

Before wave release and before pick tasks exist, **Problem Orders → Remove From Wave** can remove eligible work and release reservations. This removes work from the wave; it is not an order cancellation.

To return picked or packed stock, use the handset [Unpick Stock](outbound/picking.md#unpick-stock) process. It does not cancel the order.

After tasks exist or the wave is released, do not assume cancellation reverses picks or returns stock. The supervisor must review allocations, task state, physical containers, and shipments with the implementer and use the supported site-specific cancellation/correction procedure. After dispatch, use the agreed return/correction process. Do not manually patch lifecycle statuses to represent an unperformed reversal.

## Daily review

Follow the [shift review and handover routine](../user-guide/daily-checks.md). At shift start and handover, review outstanding receipts/putaway, replenishment tasks, allocation failures, open picks, pack-in backlog, unplanned shipments, count variances, and suspense. Check failed integrations/print jobs with their owners. Record each exception's next action and responsible person.

Close an exception when physical quantities and system records agree, the downstream operator can continue, and any external correction is acknowledged. Service failures belong in [troubleshooting](../operations/troubleshooting.md); stock corrections belong in [inventory reconciliation](inventory/counting-and-reconciliation.md).
