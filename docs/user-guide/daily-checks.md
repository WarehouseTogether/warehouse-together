# Run a shift and hand over open work

The warehouse supervisor uses this routine to decide what can proceed and what needs help. Operators follow the linked process guides. This is a suggested working routine, not an automatic approval workflow.

As installed, the Shift Manager role can open every page named here except those under **Admin**. Your site may have changed this.

## Start the shift

1. Confirm operators can open their required pages and handset processes. Check the assigned equipment and scan a label if printers or devices have changed.
2. Read the handover record. Walk to any goods it mentions and check they are where it says.
3. Open **Dashboards → Warehouse control**. Note orders past their ship-by time, the next deadlines and the open work by type. See [what each figure means](dashboards-and-reports.md#what-each-figure-means).
4. Review expected arrivals and urgent departures. Agree priorities with receiving, picking, packing and shipping staff.
5. If you use Planning, open **Planning overview** and **Working now**. Record absences and [arrange cover](planning/during-the-shift.md#handle-an-absence).
6. Review the work below. For every blocked item, record its reference, next action, responsible person and required time in the site's handover record.
7. Ask the administrator to investigate failed background jobs or unavailable services before repeatedly requesting the same work.

### Decide what comes first

1. Anything unsafe, damaged or in the wrong place.
2. Orders that must leave on the next collection.
3. Work that is stopping other work, such as an empty pick location or a full goods-in area.
4. Orders for later collections.
5. Checks and tidying that can wait, with a person and a time against each.

## Follow the work through the warehouse

| Review | What it tells you | Action and completion check |
| --- | --- | --- |
| **Inbound Schedule**, **Inbound Shipments**, **Purchase Orders** | What is expected and what has arrived. | Receiver compares physical arrivals with documents; [plan and receive](../warehouse-processes/inbound/README.md), then verify receipts. |
| **Stock Awaiting Putaway** | Received goods still waiting for storage. | Assign putaway; confirm goods and recorded location agree after the move. |
| **Locations Below Min**, **Replenishment Tasks** | Pick locations needing stock and moves already planned. | Compare stock with pending quantity before asking for more work; [replenish](../warehouse-processes/replenishment/README.md) and check the destination. |
| **Problem Orders**, **Allocation Queue** | Demand not covered and allocation failures. | Correct the cause before retrying; [review the order](../warehouse-processes/outbound/order-management.md) and verify its reservations. |
| **Waves** and **Manage Wave** | Which groups of orders are ready to pick. | Verify allocation and clustering before release; follow [waves and allocation](../warehouse-processes/outbound/waves-and-allocation.md). |
| **Open Work** | Every open task, who has it and how long it has been going. | Speak to the person before you [move the work](#move-work-between-people). |
| **Pack In Containers**, **Pack Out Containers** | Containers waiting for packing or shipment handoff. | Check contents and remaining work; [pack](../warehouse-processes/outbound/packing.md) and identify final cartons. |
| **Unplanned Outbound Work**, **Journeys**, **Shipments** | Work awaiting a plan, loading or dispatch. | Assign final containers, reconcile the load, then [dispatch](../warehouse-processes/outbound/loading-and-dispatch.md) when authorised. |
| **Inspections in progress**, **Stock Conditions** | Goods awaiting a decision or restricted from fulfilment. | Assign an inspector and follow-up time; verify the actual [condition](../warehouse-processes/inventory/stock-conditions.md), not only the inspection outcome. |
| **Open Returns** | Returns expected or only partly received. | Receiver [records what arrived](../warehouse-processes/returns/README.md); compare **Received Units** with the goods. |
| **Count Variances**, **Suspense Workbench** | Differences still needing investigation. | Inventory controller [reconciles the stock](../warehouse-processes/inventory/counting-and-reconciliation.md) and retains the reason for corrections. |

A queue entry is a request for work. A reservation is a claim on stock. Neither proves a physical move has happened. Check the task result and inventory before treating the next stage as ready.

### Where to find these pages

| Folder | Pages |
| --- | --- |
| **Inbound** | **Goods In Diary**, **Receiving**, **Putaway** and **QC** folders |
| **Replenishment** | **Replenishment Tasks**, **Locations Below Min** |
| **Pick** | **Orders**, **Waves** and **Allocation** folders |
| **Pack** | **Pack In Containers**, **Pack Out Containers** |
| **Load & Ship** | **Journeys**, **Unplanned Outbound Work**, and **Shipping → Shipments** |
| **Move Tasks** | **Open Work** |
| **Stock** | **Inventory** and **Counts** folders |
| **Returns** | **Open Returns** |

You can also type a page name into **Search pages**.

## During the shift

Choose fixed times to look again. This is an example for a day shift with a 17:00 collection; use your own times.

| When | Check | Why |
| --- | --- | --- |
| After the first hour | **Open Work**, **Working now** | Everyone has work, and nothing is stuck. |
| Mid-morning | **Stock Awaiting Putaway**, **Locations Below Min** | New stock reaches the pick locations before it is needed. |
| Midday | **Problem Orders**, **Dispatch coverage** | There is still time to fix a shortage or move people. |
| Two hours before the collection | **Outbound control**, **Pack In Containers** | You know which orders are at risk and where they are. |
| Before the vehicle leaves | **Journeys**, **Unplanned Outbound Work** | The load is complete, or the missing items are agreed. |

### Move work between people

1. Open **Move Tasks → Open Work** and find the task. **With** shows who has it, **Lines done** shows progress and **Going for** shows how long it has been in progress.
2. Speak to the person who has it. Find out what they have picked or moved and where it is.
3. Select the task and choose an action.

| Action | Result |
| --- | --- |
| **Give To Someone** | The task becomes the first one that person is offered. |
| **Return To Queue** | Anyone can take it. The person doing it now is taken off it. You can select several tasks. |
| **Change Priority** | Higher numbers are done first. |

4. Tell both people. Goods already picked stay where they are, and the next person carries on from there.

You cannot give out a task marked **Not released**. Release its wave first, or check whether its order is on hold.

### Example: a collection is at risk

At 15:00, 12 orders for the 17:00 collection are open.

| Orders | Where they are | Next action |
| --- | --- | --- |
| 5 | In **Pack In Containers** | Packer finishes these first. |
| 4 | In **Open Work**, being picked | Supervisor raises the priority and checks progress at 15:30. |
| 2 | In **Problem Orders**, waiting for stock | Inventory controller checks the stock and reports back by 15:20. |
| 1 | In **Waves**, not released | Supervisor checks allocation and releases the wave. |

5 + 4 + 2 + 1 = 12, so every order has an owner. At 16:15 the stock for one of the two problem orders still cannot be found. The supervisor agrees with customer service that 11 orders will leave, and records the last one in the handover.

## Hand over the shift

1. Review open references with the next supervisor, including partial receipts, short picks, incomplete cartons, unloaded containers and unresolved counts.
2. Record where the physical goods are, what has already been saved, and which operation remains. Identify goods that must stay held.
3. Confirm who owns each interrupted task and any assigned equipment. Use the supported resume/release procedure; do not give the same remaining work to two operators.
4. Reconcile dispatched quantities and outstanding acknowledgements with the [integration owner](integrations.md).
5. If people record their time, clear any **Stop forgotten** rows in **Working now**. See [correct a mistake](planning/time-and-productivity.md#correct-a-mistake).
6. Close an issue only when physical stock and records agree and the next operator can continue. Use [exception handling](../warehouse-processes/exceptions.md) for recovery.

### Example handover record

The system does not have a handover page. Keep this record wherever your site has agreed.

| Reference | Where the goods are | What is saved | What is left | Owner | Needed by |
| --- | --- | --- | --- | --- | --- |
| Order `SO-1042` (example) | 6 units in tote `TOTE014`, packing area | 6 of 10 units picked | Find 4 units, then pack | Day supervisor | 11:00 |
| Purchase order `PO-2207` (example) | 2 pallets in goods in | 80 of 120 units received | Supplier to confirm the other 40 | Receiver | Tomorrow |
| Location `A-03-2` (example) | In the location | Count recorded: 18, expected 20 | Investigate the difference of 2 | Inventory controller | 14:00 |

Write down what you know and what you are assuming. "Picked, looks complete" is not enough for the next person to act on.

## At the end of the week

- Look for the same location, product or order type coming up again and again, and fix the cause.
- Check **Suspense Workbench** and old **Inspections in progress** for items with no owner.
- Check that every order past its ship-by time has a decision.
- If you use Planning, review **Forecast accuracy** and [plan the next week](planning/forecast-and-rota.md).
- Ask the administrator to review failed jobs and printing on **Admin → Operations**.

## Related guides

- [Dashboards and reports](dashboards-and-reports.md)
- [Planning people and work](planning/README.md)
- [Resolve warehouse exceptions](../warehouse-processes/exceptions.md)
- [Service troubleshooting](../operations/troubleshooting.md)
