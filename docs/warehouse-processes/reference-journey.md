# Worked example: receiving to dispatch

This example follows one product from purchase order to shipment. Use it for training, or as a first acceptance test. Run it in a test system, and record what really happens at each step. Keep the same references throughout so that every handoff can be checked.

It takes in a pick short on purpose, because that is when stock records most often go wrong.

## Prepare the example

Complete [warehouse setup](../user-guide/warehouse-setup.md) first. Then prepare the records below. The IDs are examples. Use your own.

| You need | Example |
| --- | --- |
| A client and owner | A test client and owner |
| A product with base unit each, a barcode and dimensions | `DEMO-01` |
| A purchase order | 20 units |
| Locations | Receiving, reserve, one empty pickface, pack-in, pack-out, shipping |
| Picking equipment | One trolley and one empty tote |
| A wave profile | Strategy `MULTI_CONTAINER_PICK` |
| A replenishment rule | Moves 10 units from reserve to the pickface |

Start with no stock of the product and no other orders for it. Keep other orders out of the test wave.

For this test, turn on `accept_short_as_fulfilment` for Container Picking. As installed it is off, and a short is queued again instead. Write down any setting you change and put it back at the end.

## Complete the standard handoffs

| Step | Action | Expected check |
| --- | --- | --- |
| 1. Receive | [Receive 20 units against the PO](inbound/receiving/po-receipts.md) in a labelled container. | The receipt is for 20. Receiving holds 20. The PO line shows 20 received. |
| 2. Put away | [Move the container](inventory/movement/move-container.md) to reserve. | Stock is still 20. The container shows at reserve. |
| 3. Replenish | Generate and [complete the replenishment](replenishment/execution/single-step-replenishment.md) of 10 to the pickface. | Reserve 10, pickface 10. The total is still 20. |
| 4. Create order | [Create an order](outbound/order-management.md#create-a-manual-order) for 8 units, or import one. | **Ordered** and **To Fulfil** are both 8. |
| 5. Allocate and release | [Create a wave, add the order](outbound/waves-and-allocation.md), then use **Queue Allocation**, **Request Clustering** and **Release Wave**. Leave the profile's automatic steps off, so that you can check each one. | 8 units are reserved at the pickface. The pick task is released. The total is still 20. |
| 6. Pick with one short | Before picking, set one unit from the pickface aside. [Pick 7](outbound/picking-methods/container-picking/README.md) and give **Not Enough** as the reason for the missing 1. | **Ordered** 8, **To Fulfil** 7. The tote holds 7. The system shows 3 at the pickface. A count task exists for it. |
| 7. Reconcile the discrepancy | Complete the count task. Only 2 units are there. Then [clear the suspense](inventory/counting-and-reconciliation.md#resolve-suspense) as a confirmed test loss. | Reserve 10, pickface 2, tote 7. Stock on hand is 19. Keep the unit you set aside out of usable stock. |
| 8. Pack | [Pack the 7 units](outbound/packing.md) and complete the carton. | One carton holds 7 at pack-out. The tote is empty. The total is still 19. |
| 9. Dispatch | Ship the carton in one of the two ways below. | 7 shipped. 12 remain. The order is `SHIPPED_WITH_SHORTS`. |

If the short is queued again instead of accepted, stop after step 6. The order still needs 1 unit, so the later totals will not match this table. Use it to practise [short picks](outbound/picking.md#short-picks) or [splitting the order](outbound/split-orders-across-waves.md).

### Choose how to ship

- **Standalone:** create the shipment, add the carton, check the lines and confirm. See [loading and dispatch](outbound/loading-and-dispatch.md).
- **Journey:** create a journey and shipment, assign the carton, confirm the dock, release, load, close and dispatch. See [journeys and directed loading](outbound/journeys-and-directed-loading.md).

If your site needs both, run the example twice. Do not try to ship one carton both ways.

## Close the accounting loop

Follow the stock at each point:

| After | Receiving | Reserve | Pickface | Tote | Carton | Total |
| --- | --- | --- | --- | --- | --- | --- |
| Receive | 20 | 0 | 0 | 0 | 0 | 20 |
| Put away | 0 | 20 | 0 | 0 | 0 | 20 |
| Replenish | 0 | 10 | 10 | 0 | 0 | 20 |
| Pick 7 | 0 | 10 | 3 | 7 | 0 | 20 |
| Count and clear the loss | 0 | 10 | 2 | 7 | 0 | 19 |
| Pack | 0 | 10 | 2 | 0 | 7 | 19 |
| Ship | 0 | 10 | 2 | 0 | 0 | 12 |

The balance is **0 opening + 20 received - 1 confirmed loss - 7 shipped = 12 remaining**. Allocation and moves inside the warehouse do not change the total.

Check that nothing is left in receiving, the tote, packing or shipping. Check that no reservation or suspense remains for the product.

Keep the receipt, count, adjustment, task, carton, order and shipment references. If you have an integration, check that the other system shows 7 shipped against 8 ordered.

## Extend to returns and traceability

[Receive a return](returns/README.md) of 2 of the shipped units. The total becomes 14, with 2 in the returns location. Inspect them and record the outcome. If both are good and go back to storage, the total stays 14.

Then try the features your site will use:

- lot, expiry and case quantities, with [traceability and quantity](inbound/receiving/traceability-and-quantity.md)
- [serial numbers](inventory/serial-numbers.md)
- [bulk picking](outbound/bulk-and-trolley-picking.md) with three small orders
- an order [split across two waves](outbound/split-orders-across-waves.md).

Work out every total in base units.

## Record acceptance

For each step, record:

| Record | Example |
| --- | --- |
| Expected and actual quantity | 7 and 7 |
| Reference | The carton ID |
| Operator | Who did it |
| Result | Pass or fail |
| Exception | What happened and how it was fixed |

Repeat some steps with something going wrong: a handset that reconnects, a refreshed packing bench, a printer that is off, and two people who want the same work. Check the records before you retry, using [exception handling](exceptions.md).

A successful run proves this example only. Fix what failed, put your test settings back, and use [acceptance tests](../operations/acceptance-tests.md) and the [go-live checklist](../operations/go-live-checklist.md) before you go live.
