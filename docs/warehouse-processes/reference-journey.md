# Worked example: receiving to dispatch

Use this example for training and site acceptance in a test environment. It is a script to execute and record, not a claim that the deployment has already passed. Use the same stock and order references throughout so every handoff can be reconciled.

## Prepare the example

Complete [warehouse setup](../user-guide/warehouse-setup.md). Create one test client/owner, product `DEMO-01` in base unit each, and a PO for 20 units. Use a receiving location, reserve location, pickface, picking equipment/tote, packing destination, and shipping destination allowed by your configuration. Use your actual IDs; this guide does not create these records.

Start with zero test-product stock and no existing demand. Use a single-order container picking method. Configure replenishment to move 10 units from reserve to the pickface, and configure the test pick process to accept a short as fulfilment with a valid reason. Record and restore changed test settings afterwards. Keep unrelated orders out of the test wave.

## Complete the standard handoffs

| Step | Action | Expected check |
| --- | --- | --- |
| 1. Receive | [Receive 20 units against the PO](inbound/receiving/po-receipts.md), in a labelled container. | Receipt total 20; inventory 20 at receiving; PO line received total 20. |
| 2. Put away | [Move the container](inventory/movement/move-container.md) to reserve. | Inventory remains 20; its container/location now show reserve. |
| 3. Replenish | Generate and [execute replenishment](replenishment/execution/single-step-replenishment.md) of 10 to the pickface. | Reserve 10, pickface 10; task complete; warehouse total remains 20. |
| 4. Create order | [Create a manual test order](outbound/order-management.md), or import one through the configured connector, for 8 units and the same owner/client. | Ordered and fulfilment quantities are 8. |
| 5. Allocate and release | [Create/fill a wave, allocate, cluster, and release](outbound/waves-and-allocation.md). | Eight units reserved from the pickface; pick task released; total inventory still 20. |
| 6. Pick with one short | In this controlled test, physically segregate one unit for investigation. [Pick 7 and record a shortage of 1](outbound/picking.md). | Test policy accepts the short: ordered 8, fulfilment 7; picked tote contains 7. Source system quantity is 3 until the discrepancy is counted. |
| 7. Reconcile the discrepancy | Count the whole pickface: 2 units remain there. Use an authorised committing count, then resolve the resulting suspense balance as a confirmed test loss. | Reserve 10, pickface 2, tote 7; suspense cleared; recorded on-hand 19 with a net loss of 1. Keep the segregated test unit outside usable stock. |
| 8. Pack | [Pack the 7 units](outbound/packing.md) and complete the carton. | Final carton has 7 at the packing destination; tote emptied of this stock; total on-hand still 19. |
| 9. Dispatch | Use one of the shipping choices below. | Shipped quantity 7; remaining warehouse stock 12; order outcome is shipped with shorts under the standard lifecycle. |

If the test process requeues shorts instead, stop at step 6 and follow replacement allocation/picking before continuing. Do not expect the same fulfilment or final balance as this accepted-short example.

For a standalone shipment, create/select it, add the final carton, review its contents, and confirm shipping. For a journey, assign the final carton to the intended shipment, plan/confirm the dock, release, load, close loading, and dispatch. See [loading and dispatch](outbound/loading-and-dispatch.md). Exercise both alternatives separately if the site needs both; never ship the same carton through both paths.

## Close the accounting loop

The example's balance is **0 opening + 20 received - 1 confirmed loss - 7 shipped = 12 remaining**. Allocation and internal movements do not add to or subtract from that total. Confirm reserve 10 and pickface 2, zero remaining test stock in receiving/tote/packing/shipping, and no unexplained active allocations or suspense.

Retain receipt, count, adjustment, task, carton, order, and shipment references. If integrated, verify the external system acknowledges 7 shipped against 8 originally ordered with the agreed shortage treatment.

## Extend to returns and traceability

Authorise and [receive a return](returns/README.md) of 2 shipped units. The warehouse total becomes 14, including 2 held for inspection. Record the manual inspection decision and restock/hold/disposal outcome; do not treat receipt or RMA closure as inspection. If both units are approved and moved back into storage, total stock remains 14.

Repeat with lot/expiry and case-to-each conversion if the site uses them, following [traceability and quantity](inbound/receiving/traceability-and-quantity.md). Reconcile in base units and demonstrate the receipt-to-shipment trace.

## Record acceptance

For every step, record expected/actual quantity, reference IDs, operator, result, and any exception. Repeat selected steps with a handset reconnect, lost response, packing/printing error, and two operators competing for work. Inspect records before retrying; follow [exception handling](exceptions.md).

A successful training run establishes this configured scenario only. Resolve failed checks, restore test configuration, and agree the site's wider acceptance scope before production cutover.
