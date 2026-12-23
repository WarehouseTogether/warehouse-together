# Run a shift and hand over open work

The warehouse supervisor uses this routine to decide what can proceed and what needs help. Operators follow the linked process guides. This is a suggested working routine, not an automatic approval workflow.

## Start the shift

1. Confirm operators can open their required pages and handset processes. Check the assigned equipment and scan a label if printers or devices have changed.
2. Review expected arrivals and urgent departures. Agree priorities with receiving, picking, packing and shipping staff.
3. Review the work below. For every blocked item, record its reference, next action, responsible person and required time in the site's handover record.
4. Ask the administrator to investigate failed background jobs or unavailable services before repeatedly requesting the same work.

## Follow the work through the warehouse

| Review | What it tells you | Action and completion check |
| --- | --- | --- |
| **Inbound Schedule**, **Inbound Shipments**, **Purchase Orders** | What is expected and what has arrived. | Receiver compares physical arrivals with documents; [plan and receive](../warehouse-processes/inbound/README.md), then verify receipts. |
| **Stock Awaiting Putaway** | Received goods still waiting for storage. | Assign putaway; confirm goods and recorded location agree after the move. |
| **Locations Below Min**, **Replenishment Tasks** | Pick locations needing stock and moves already planned. | Compare stock with pending quantity before asking for more work; [replenish](../warehouse-processes/replenishment/README.md) and check the destination. |
| **Problem Orders**, **Allocation Queue** | Demand not covered and allocation failures. | Correct the cause before retrying; [review the order](../warehouse-processes/outbound/order-management.md) and verify its reservations. |
| **Waves** and **Manage Wave** | Which groups of orders are ready to pick. | Verify allocation and clustering before release; follow [waves and allocation](../warehouse-processes/outbound/waves-and-allocation.md). |
| **Pack In Containers**, **Pack Out Containers** | Containers waiting for packing or shipment handoff. | Check contents and remaining work; [pack](../warehouse-processes/outbound/packing.md) and identify final cartons. |
| **Unplanned Outbound Work**, **Journeys**, **Shipments** | Work awaiting a plan, loading or dispatch. | Assign final containers, reconcile the load, then [dispatch](../warehouse-processes/outbound/loading-and-dispatch.md) when authorised. |
| **Inspections in progress**, **Stock Conditions** | Goods awaiting a decision or restricted from fulfilment. | Assign an inspector and follow-up time; verify the actual [condition](../warehouse-processes/inventory/stock-conditions.md), not only the inspection outcome. |
| **Count Variances**, **Suspense Workbench** | Differences still needing investigation. | Inventory controller [reconciles the stock](../warehouse-processes/inventory/counting-and-reconciliation.md) and retains the reason for corrections. |

A queue entry is a request for work. A reservation is a claim on stock. Neither proves a physical move has happened. Check the task result and inventory before treating the next stage as ready.

## Hand over the shift

1. Review open references with the next supervisor, including partial receipts, short picks, incomplete cartons, unloaded containers and unresolved counts.
2. Record where the physical goods are, what has already been saved, and which operation remains. Identify goods that must stay held.
3. Confirm who owns each interrupted task and any assigned equipment. Use the supported resume/release procedure; do not give the same remaining work to two operators.
4. Reconcile dispatched quantities and outstanding acknowledgements with the [integration owner](integrations.md).
5. Close an issue only when physical stock and records agree and the next operator can continue. Use [exception handling](../warehouse-processes/exceptions.md) for recovery.
