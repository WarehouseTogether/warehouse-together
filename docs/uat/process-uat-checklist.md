# Warehouse Together — process UAT checklist

This is a reusable acceptance test inventory, not an execution report. All scenarios start **Not run**. Source availability does not establish that a process is installed, configured, permitted, or working in the target warehouse.

## Purpose and use

Accept business outcomes across desktop pages, handset processes, background work, and physical handoffs. A page opening successfully is not a passed warehouse process. Run supported operator actions through the actual interface; use read-only records/transactions to corroborate quantities and status. Have an implementer assist with controlled failure and concurrency scenarios in an isolated UAT environment.

Priorities: **P0** = proposed go-live gate for stock integrity, access, or an essential journey; **P1** = required operational coverage; **P2** = usability or optional operational convenience. These are proposed test priorities, not defect severities. An optional feature's P0 scenarios become gates when that feature is in launch scope.

Rows marked **[C]** depend on a configured/installed variant. Rows marked **[A]** require an agreed site policy or acceptance decision; they must not be treated as promises that the application enforces the desired business rule. Record out-of-scope decisions with an owner and reason. Split a row into separate execution records where it specifies multiple inputs or variants.

For each execution record capture: case ID; configuration variant; tester and role; date/build; starting document IDs and stock; steps and input; expected result; actual result; Pass/Fail/Blocked/Not run/Not applicable; evidence; defect reference; retest result. A blocked downstream step is not a pass. Keep business references and before/after quantities with screenshots; avoid credentials and unnecessary personal data.

## Preparation and test data

1. Freeze the target application build, database migrations, live page versions, handset installations/settings, lifecycle rules, and scheduler jobs. Current checkout has substantial local changes; record the actual tested build separately.
2. Agree launch scope: receipt methods, picking methods, packing variants, standalone or journey dispatch, returns/QC, count modes, integrations, and printing. Record the responsible operational owner for each.
3. Use separate accounts for receiver, inventory controller, replenisher, picker, packer, shipper, supervisor, configurator, and administrator. Configure handset permissions independently of desktop roles.
4. Prepare two clients; two owners for one client and an owner for the other; inactive references; ordinary, lot-tracked, expiry-tracked and receipt-tracked products; multiple barcodes/UOMs; valid cube data; and a deliberately invalid configuration set.
5. Prepare receiving, returns, QC, reserve, pickface, packing, shipping dock, and suspense locations. Include IN/OUT locks, owner restrictions, container-preserving and container-exploding destinations, zones/areas, nested containers, and two equipment units.
6. Prepare multi-line POs, duplicate-SKU PO lines, linked/unlinked shipments, multi-line ASNs, partial arrivals, multi-order waves, mixed totes, shortages, and two receipt layers of the same non-receipt-tracked SKU (2 + 3 units).
7. Use a physical scanner and target handheld, a packing workstation, and the actual label printer. Match physical test stock to the opening inventory ledger. Agree acceptable response times and peak operational volumes before testing.
8. Record opening stock, allocations, suspense, and in-flight work. Use isolated UAT references and an approved cleanup/reset procedure; do not erase evidence until defects and reconciliation are signed off.

## 1. Access and shift start

Owner: supervisor and administrator. Sources: [page persona policy](../../Web/page_system/catalog/README.md), [handset catalog](../../Handset_Server/process_catalog/README.md), [handset guide](../user-guide/handset-operations.md).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| ACC-01 | P0 | Log in as each operational persona and complete its normal workflow, including child forms and details. | Required work is accessible without using an administrator account or encountering an unexpected permission barrier. |
| ACC-02 | P0 | As each persona, attempt unrelated administrative and stock-changing actions, including direct links. | Restricted actions fail without changing records; hiding a menu alone is insufficient. |
| ACC-03 | P0 | Test supervisor/configurator separation. | Supervisor cannot administer users; configurator cannot execute ordinary order, pack, or ship work unless explicitly assigned another role. Validate separately protected administration. |
| ACC-04 | P0 | Configure handset installations and allowed roles; log in as each operator. | Only assigned processes appear and launch; desktop permissions do not accidentally substitute for handset permissions. |
| ACC-05 | P1 | Set a user homepage/group, sign out, then sign in. | Appropriate landing page and navigation work; inaccessible homepages have a usable recovery path. |
| ACC-06 | P0 | Expire/revoke access during work and attempt another submission. | No unauthorised stock change; operator can establish whether the last authorised transaction committed. |
| ACC-07 | P1 | Start a shift with no equipment, occupied equipment, inactive equipment, and permitted equipment. | Operator can acquire permitted equipment; conflicting assignment is rejected clearly. |
| ACC-08 | P1 | Change/drop equipment and end a shift with unfinished work. | Equipment and task ownership are released or handed over predictably; another operator can resume remaining work. |

## 2. Warehouse and master-data readiness

Owner: configurator and inventory controller. Sources: [warehouse setup](../user-guide/warehouse-setup.md), [page catalog](../../Web/page_system/catalog/pages).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| SET-01 | P0 | Create clients, owners, products, and operational documents with valid and cross-client relationships. | Correct ownership flows through transactions; invalid owner/product/client combinations are rejected. |
| SET-02 | P1 | Create/edit an item, barcode, UOM and conversion; try duplicate identifiers. | Records are uniquely identifiable and operator scans resolve the intended product/UOM; ambiguous data is detected. |
| SET-03 | P0 | Receive using base units and cases, including a conversion that does not produce a valid base quantity. | Base quantities are correct; non-representable quantities are rejected without stock creation. |
| SET-04 | P1 | Archive/deactivate a product or owner and attempt new work; inspect existing history. | New-work eligibility matches supported rules and history remains interpretable; agree treatment of already-open work. **[A]** |
| SET-05 | P1 | Create individual/bulk locations, zones and area membership; verify physical labels and sorting. | Unique usable locations exist in the intended areas with correct operator-visible references. |
| SET-06 | P0 | Configure receive, pick-from, replenish-from, shipping, and container-explosion behavior. | Actual transactions follow the configured purpose; a location name alone grants no eligibility. |
| SET-07 | P1 | Create container types, containers, numbering sequences, equipment and capacity data used for clustering. | Generated IDs are unique; permitted types work; missing configuration is actionable before operational release. |
| SET-08 | P0 | Configure reason codes by use, then deactivate or use a code for the wrong operation. | Valid reasons are recorded against the correct event; invalid reasons cannot silently authorise a stock correction. |
| SET-09 | P1 | Maintain carriers, accounts and services and select them in shipping. | Selected references remain correct; any booking/document service is explicitly tested separately. **[C]** |
| SET-10 | P2 | Use the 3D warehouse view and drill into locations after stock/location changes. | Display and detail identify the right physical locations; visual geometry does not replace inventory truth. **[C]** |

## 3. Inbound planning and arrival

Owner: receiving supervisor. Sources: [arrival planning](../warehouse-processes/inbound/planning-and-arrival.md), [receiving pages](../../Web/page_system/catalog/pages/receiving).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| INB-01 | P1 | Create a PO with several lines, edit exposed header/line fields, and reopen its contents. | Owner, supplier, expected date, product and expected totals persist against the intended PO. |
| INB-02 | P0 | Attempt zero/negative quantities, unknown references, and invalid owner/product combinations. | Invalid planned work is rejected without partial or orphaned records. |
| INB-03 | P1 | Create a delivery shipment and add all/part of a PO line; repeat planning against its remaining capacity. | PO link and owner are retained; combined planned quantity cannot exceed eligible remaining PO quantity. |
| INB-04 | P1 | Maintain receiving slots; schedule an existing shipment and create a scheduled arrival. | Diary and shipment show the same reference, slot, start/end, type and indicative quantity. |
| INB-05 | P1 | Reschedule, overlap appointments, use an inactive slot, and enter reversed times. | Validation and actual conflict behavior are understood; manual capacity control is documented where needed. **[A]** |
| INB-06 | P0 | Mark arrival/update schedule without receiving physical goods. | No inventory or receipt is created solely by scheduling or arrival status. |
| INB-07 | P1 | Print a receiving worksheet, then amend expected work. | Operator can identify the current document and reconcile changes before receiving from an older printout. **[C]** |
| INB-08 | P1 | Build ASN advice with all container IDs, then leave one line unassigned. | Fully container-advised shipments appear in the ASN view; incomplete advice is distinguishable and not falsely treated as complete. |

## 4. PO, delivery, and blind receiving

Owner: receiver. Sources: [receipt methods](../warehouse-processes/inbound/receiving/README.md), [receipt engine](../../Web/engine/receiving/service.py), [handset receiving](../../Handset_Server/Handset/Processes/Receive).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| REC-01 | P0 | Fully receive a single-line PO into an LPN. | Exactly one confirmed receipt effect; PO received total, stock, owner and container/location agree. |
| REC-02 | P0 | Receive a PO partially, leave, then receive the balance in a later session/container. | Outstanding quantity decreases accurately; cumulative receipt equals the physical total. |
| REC-03 | P1 | Receive a multi-line PO with the same SKU on two lines, using scan and line-selection variants. | Receiver can select the intended line; only that line's received total changes. **[C]** |
| REC-04 | P0 | Try an unknown PO, wrong SKU, fully received line, closed/cancelled document, and excess receipt. | Rejection names the business cause and produces no extra stock. |
| REC-05 | P1 | Receive a delivery by ID and human reference, including a linked PO line. | Intended delivery resolves; receipt retains shipment-line and applicable PO-line references. |
| REC-06 | P0 | Receive linked demand first through PO and then through delivery, attempting to exceed the shared allowance. | The same physical entitlement cannot be double received through two document paths. |
| REC-07 | P1 | Blind receive with one/multiple eligible owners and no eligible owner. | Correct owner is selected or required; unavailable/ambiguous ownership does not silently create stock. **[C]** |
| REC-08 | P1 | Receive loose stock, reuse a valid LPN, create a new LPN, and scan an LPN in an invalid location. | Container policy is enforced; loose receipt remains traceable; invalid association is rejected. **[C]** |
| REC-09 | P1 | Generate/print a new container label; cancel before receipt. | Label ID is usable and unique; label generation or cancellation alone creates no received quantity. **[C]** |
| REC-10 | P0 | Finish all PO lines; accept/decline the closure prompt; separately close a short PO with its warning. | Accepted closure records closure and blocks further receipt; declining keeps PO open; short closure is deliberate. |
| REC-11 | P0 | Interrupt or fail PO closure after receipt has succeeded. | Receipt stays recorded; closure can be checked/completed without receiving the same goods again. |
| REC-12 | P1 | Use configured desktop receipt actions, including bulk/all-PO receipt where exposed. | Exact scope is clear and totals match the selected eligible quantities; unwanted lines are not received. **[C]** |

## 5. ASN, traceability, and receipt recovery

Owner: receiver and inventory controller. Sources: [ASN rules](../warehouse-processes/inbound/receiving/asn-receipts.md), [traceability](../warehouse-processes/inbound/receiving/traceability-and-quantity.md), [receipt retry implementation](../../Web/engine/receiving/requests.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| ASN-01 | P0 | Scan a multi-SKU ASN container and confirm all remaining lines. | All eligible lines commit together; stock and history identify actual products/quantities and receipt type ASN. |
| ASN-02 | P0 | Make one line invalid within a multi-line ASN receipt. | Entire container receipt is rejected without partial stock or receipt rows. |
| ASN-03 | P1 | Test confirm-expected and enter-quantity modes, with summary enabled and disabled. | Operators understand the committing action; received quantities match the chosen mode. **[C]** |
| ASN-04 | P0 | Part-receive an ASN with partial permission on/off, then receive the remainder. | Permitted short remains PARTIALLY_RECEIVED; complete becomes CLOSED; disallowed partial/excess is rejected. |
| ASN-05 | P1 | Set the reserved short-close option and make a short receipt. | It does not silently close the line; unsupported variance closure is not assumed implemented. **[C]** |
| ASN-06 | P0 | Receive lot/expiry/custom-attribute goods with required values missing, invalid, and valid. | Valid values persist; invalid required traceability blocks stock creation. |
| ASN-07 | P0 | Accept pre-advice; attempt correction with override disabled/enabled. | Mismatch is blocked when forbidden; authorised changes retain expected/actual values and override evidence. **[C]** |
| ASN-08 | P0 | Supply serial-number pre-advice. | Unsupported serial capture is rejected, not stored as ordinary lot data or presented as serial control. |
| ASN-09 | P0 | Lose a receipt response and retry the same receipt request identity; repeat concurrently. | One business receipt effect and the original result, where the implemented receipt-request mechanism is used. |
| ASN-10 | P0 | Reuse the same receipt request identity with changed quantity; then test a genuinely new delivery. | Changed payload conflicts; a distinct legitimate receipt is not mistaken for a retry. |
| ASN-11 | P0 | Have two receivers compete for the final PO/ASN quantity. | Combined committed receipts never exceed capacity; the other operator receives a recoverable conflict. |
| ASN-12 | P1 | Find receipts after stock becomes loose or splits across containers; view attributes. | History remains searchable by business reference and product with readable attributes and original provenance. |

## 6. Putaway, movements, and container handling

Owner: receiver/inventory operator. Sources: [putaway](../warehouse-processes/putaway/README.md), [inventory movement](../warehouse-processes/inventory/movement/README.md), [inventory service](../../Web/engine/inventory/service.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| MOV-01 | P0 | Put away a received LPN using handset and desktop variants. | Source decreases and destination increases by the same quantity; receipt and owner remain intact. |
| MOV-02 | P0 | Put away part/all loose stock from a selected receipt/lot layer. | Only the selected eligible stock moves; remainder and traceability stay correct. |
| MOV-03 | P1 | Accept a suggested location; enter a valid alternative and an invalid destination. | Allowed moves work; rejected moves explain the cause without changing inventory. |
| MOV-04 | P0 | Move a container to destinations with explosion off/on; wait for configured background processing. | Container association is preserved or converted to loose stock as configured; no quantity/provenance is lost. |
| MOV-05 | P0 | Move stock reserved for picking/replenishment through an ordinary loose-stock action. | Reserved quantity cannot be consumed or invalidated by an unauthorised ordinary move. |
| MOV-06 | P0 | Move between owners' restricted locations and across IN/OUT locked locations. | Ownership and movement restrictions apply to the actual source and destination. |
| MOV-07 | P1 | Assign child totes/parcels to a cage; try self-parenting, cycles, and conflicting hierarchy. | Valid hierarchy is visible; invalid relationships fail without corrupting contents. |
| MOV-08 | P0 | Move a mixed/nested root container and inspect every descendant. | Entire eligible hierarchy and stock agree with the physical destination; no stranded child stock. |
| MOV-09 | P0 | Change source stock/container hierarchy in another session before confirming a move. | Stale action is rejected or safely revalidated; no double movement or lost quantity. |
| MOV-10 | P1 | Execute bin-to-bin movement with mixed loose/container stock. | Supported scope moves consistently; unsupported stock gives a clear recovery path. **[C]** |

## 7. Replenishment planning and execution

Owner: inventory controller and replenisher. Sources: [replenishment](../warehouse-processes/replenishment/README.md), [generation](../../Web/engine/movement/generate_replenishments.py), [scheduler jobs](../../Scheduler/tasks).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| REP-01 | P1 | Create/edit min/max rules; attempt duplicates, min greater than max, and wrong owner. | Valid rule is usable; invalid/duplicate rules are rejected. |
| REP-02 | P0 | Set min 10/max 30 with current quantity 4; generate replenishment, then run again. | First request is 26, subject to eligible supply; existing open quantity prevents duplicate demand. |
| REP-03 | P1 | Test quantity exactly at min, above min, and with inbound open replenishment already covering min. | No unnecessary top-up is generated under the documented strict-below-min rule. |
| REP-04 | P0 | Provide reserve stock of wrong owner, locked stock, allocated stock and eligible stock. | Only eligible available source stock supplies the task; unmet quantity remains visible. |
| REP-05 | P0 | Create waved unallocated demand without a static rule; run dynamic generation repeatedly. | Product/owner demand accounts for current destination stock and open replenishment without duplicate work. **[C]** |
| REP-06 | P1 | Compare dynamic destination strategies, area limits and SKU limits. | Destination follows configured ranking and limits; general dimensional/capacity policy is not assumed. **[C,A]** |
| REP-07 | P0 | Include cancelled/ineligible orders and statically replenished products in dynamic-generation fixtures. | Configured lifecycle filters exclude ineligible demand; static/dynamic processes do not double replenish. Verify explicit filters. **[C]** |
| REP-08 | P1 | Reprioritise a task and run Single Step Replen. | Intended task is offered; source, product, quantity and destination are verified; completed stock becomes available. |
| REP-09 | P0 | Enter a short quantity, wrong SKU/destination, or cancel mid-replenishment. | Confirmed movement and remainder are explicit; no stock/task loss or abandoned ownership. Record actual short policy. |
| REP-10 | P0 | Complete replenishment for an order that previously failed allocation. | Pickface stock becomes eligible and retry reserves the correct amount; source receipt lineage is preserved. |

## 8. Orders and allocation exception management

Owner: supervisor/inventory controller. Sources: [orders](../warehouse-processes/outbound/order-management.md), [order service](../../Web/engine/orders/service.py), [allocation](../../Web/engine/allocation).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| ORD-01 | P0 | Create a manual order and multiple lines; reopen header and line workbench. | Correct client, owner, product, ship-by date, ordered and fulfilment quantities persist. |
| ORD-02 | P0 | Try duplicate order IDs, wrong-client product/owner, inactive owner, and zero/negative/fractional quantities. | Invalid entry is rejected; manual order quantity remains positive whole units. |
| ORD-03 | P0 | Add a line after processing begins; attempt unsupported existing-line edit/delete. | NEW-only addition is enforced; operator has an agreed amendment/escalation route. No general edit/delete flow is assumed. |
| ORD-04 | P0 | Allocate an order from eligible stock and rerun allocation. | Reserved quantity covers demand exactly once and never counts as additional on-hand stock. |
| ORD-05 | P0 | Allocate with insufficient stock, wrong owner, non-pickable stock, locks, or configured lot/expiry constraints. | Ineligible stock is excluded; failure/partial coverage and cause can be investigated. |
| ORD-06 | P1 | Apply different ordered allocation-template rules to competing eligible stock. | Selected sources follow the configured policy; FIFO/FEFO is tested only where actually configured. **[C]** |
| ORD-07 | P1 | Use Problem Orders, Diagnose, View Inventory, Retry Line and Retry Order after correcting stock. | User identifies cause and recovers demand without duplicate queue rows/reservations. |
| ORD-08 | P0 | Fulfil an order partly, then review unallocated/problem quantities. | Active allocations and already shipped quantities are accounted for; shipped demand is not allocated again. |
| ORD-09 | P0 | Two allocation runs compete for the last units. | Inventory is not over-reserved; unavailable demand remains unresolved explicitly. |
| ORD-10 | P1 | Cancel/amend an externally supplied order at NEW, allocated and released stages. | Supported transitions and reservation/work disposition follow the agreed integration policy; unsupported reversal is escalated. **[C,A]** |

## 9. Wave planning, clustering, and release

Owner: supervisor. Sources: [waves](../warehouse-processes/outbound/waves-and-allocation.md), [wave service](../../Web/engine/waves/service.py), [clustering jobs](../../Scheduler/tasks).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| WAV-01 | P1 | Create profiles/waves with filters and order/line/unit limits; select eligible orders. | Selection and limits match the configured profile and chosen business references. |
| WAV-02 | P0 | Try empty-wave actions, ineligible/already assigned orders and repeated add actions. | No invalid membership or duplicate demand; unavailable actions are explained. |
| WAV-03 | P1 | Fill waves from profiles with none, some and all of the automatic steps ticked; include one that is short of stock. | Ticked steps happen without a click, unticked steps wait for their button, and the short wave waits for stock or a deferral. **[C]** |
| WAV-04 | P0 | Remove an order before release; repeat after picks exist or release. | Permitted removal releases relevant reservations/queue work; prohibited removal cannot strand live pick work. |
| WAV-05 | P0 | Cluster fully allocated order/container work with different carton capacities/product cube. | Tasks, quantities and destination containers cover demand without mixing orders incorrectly. |
| WAV-06 | P0 | Cluster compatible multi-order bulk demand. | Correct bulk subtype, source sequence, allocation links and total task quantity are produced. **[C]** |
| WAV-07 | P1 | Cluster with missing cube/container configuration; retry after correction. | Actionable failure and recoverable work; no duplicated tasks from repeated requests. |
| WAV-08 | P0 | Release with missing allocation, incomplete clustering, missing pick work or cancelled/shipped orders. | Release is blocked; no unsupported partial-wave release bypass. |
| WAV-09 | P0 | Release a valid wave and repeat the action. | Planned tasks become released once and orders progress correctly; operators can claim work. |
| WAV-10 | P1 | Pause/resume background processing during allocation/clustering; inspect progress. | Supervisor can distinguish waiting from failure, find causes and resume without duplicating work. |

## 10. Container and bulk picking

Owner: picker and supervisor. Sources: [picking rules](../warehouse-processes/outbound/picking.md), [handset picking implementation](../../Handset_Server/Handset/Processes/Picking).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| PCK-01 | P0 | Complete a released single-order container pick from claim through staging. | Source, allocation, tote, completed quantities and task/order status reconcile. |
| PCK-02 | P0 | Complete multi-order/tote work on one trolley. | Each confirmed unit goes to the intended order/tote; no cross-order contamination. |
| PCK-03 | P1 | Link maximum totes; try extra, nonempty/disallowed totes and wrong equipment type. | Installed capacity/type/empty-tote rules hold; valid setup remains usable. **[C]** |
| PCK-04 | P0 | Scan wrong source, SKU or destination tote; use alternate product barcode. | Wrong goods/tote cannot be confirmed; barcode support is proven per process, not assumed from receiving. |
| PCK-05 | P1 | Compare mandatory scan/acknowledgement options and quantity entry. | Installed confirmation policy is followed; invalid/fractional or excessive quantities are handled explicitly. **[C]** |
| PCK-06 | P0 | Two pickers claim the same last released task. | Exactly one obtains the work; ownership and equipment stay consistent. |
| PCK-07 | P0 | Complete a real bulk pick spanning several order lines with a shared source/destination. | Group total is apportioned correctly across details/allocations and staged once. **[C]** |
| PCK-08 | P1 | Select bulk work automatically and by configured task/container/wave selection. | Correct eligible work loads; standard picking does not claim excluded bulk work. **[C]** |
| PCK-09 | P0 | Exit, lose connection or encounter an error before/after a confirmed pick; resume with another operator. | Completed stock remains; remaining task is recoverable without duplicate picks or stuck equipment. |
| PCK-10 | P0 | Stage completed totes at correct/wrong destinations, with scan required and optional. | Correct staging is recorded once; wrong destination is rejected where required. **[C]** |
| PCK-11 | P1 | Offer tasks across priorities, zones and areas. | Actual selection is accepted by operations; global highest-priority selection is not misrepresented as area/skill routing. **[A]** |
| PCK-12 | P1 | Start with no eligible work and inspect menus for unfinished/legacy processes. | Clear no-work/retry/exit path; unavailable Order Pick to Container is not presented as an accepted production workflow. |

## 11. Short picking and shortage resolution

Owner: picker, supervisor and inventory controller. Sources: [short-pick policy](../warehouse-processes/outbound/picking.md), [task engine](../../Web/engine/tasks/service.py), [lifecycle](../../Web/engine/lifecycle/service.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| SHT-01 | P0 | Pick part and zero of a planned detail with short picking enabled; choose an approved reason. | Found quantity is recorded, original detail is SHORT, and unresolved quantity follows configured resolution. |
| SHT-02 | P0 | Attempt a shortage when disabled or with missing/invalid reason. | No silent reduction of customer commitment or stock. **[C]** |
| SHT-03 | P0 | Use default shortage requeue; obtain replacement stock and finish fulfilment. | Original ordered/fulfilment quantity stays intact; replacement demand is processed once. |
| SHT-04 | P0 | Enable accepted shorts for a partial and entire order. | Ordered quantity stays; fulfilment reduces with adjustment history; PICKED_WITH_SHORTS/SHIPPED_WITH_SHORTS/SHORTED reflect outcome. **[C]** |
| SHT-05 | P1 | Generate cycle count on shortage, including repeated shortages at the same source. | Appropriate committing count work is created/reused without uncontrolled duplicate tasks. **[C]** |
| SHT-06 | P0 | Inline reallocate a complete shortage from eligible alternative stock. | Replacement keeps product/owner/template rules, another pickable source and current picker/equipment/tote. **[C]** |
| SHT-07 | P0 | Inline reallocate with insufficient replacement, same-location stock, or an Area gate excluding the normally selected source. | No partial replacement attachment or silent policy re-ranking; shortage follows normal fallback resolution. **[C]** |
| SHT-08 | P0 | Short a grouped bulk pick and inspect each affected order line. | Found and short quantities distribute correctly; bulk behavior does not falsely promise container-pick inline reallocation. **[C]** |

## 12. Packing and carton completion

Owner: packer. Sources: [packing process/limits](../warehouse-processes/outbound/packing.md), [packing implementation](../../gui/src/modules/PackingBench.tsx), [bench settings](../../Web/page_system/catalog/pages/pack/pack_bench.json).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| PAC-01 | P0 | Pack a single-order tote into one carton and inspect stock/allocations. | Confirmed quantity moves to the carton/destination; picking tote decreases; stock is not shipped yet. |
| PAC-02 | P0 | Split one order across cartons and pack multi-line orders. | Per-order/product quantities and remaining work reconcile across all cartons. |
| PAC-03 | P0 | Attempt wrong SKU, overpacking, empty/invalid tote, or unusable allocation context. | Invalid packing is rejected and no unrelated inventory is moved. |
| PAC-04 | P1 | Stage quantities, correct them before completion, then switch tote or close the page. | Uncommitted staging is distinguishable; operator can restore physical contents to recorded stock. |
| PAC-05 | P0 | Pack a mixed tote where the same SKU belongs to several orders. | Order selection is clear and final cartons retain correct order/allocation ownership. **[C]** |
| PAC-06 | P0 | Test mixed single-line auto-completion and auto-full-quantity selection. | Operator understands these committing actions; carton/stock appear once with correct quantities. **[C]** |
| PAC-07 | P1 | Test required/optional weights, lower/upper bounds, scanned/default destination. | Manual flow enforces configured requirements; any auto-completion bypass is explicitly accepted or configuration changed. **[C,A]** |
| PAC-08 | P0 | Fail the second item movement during carton completion or lose its response. | Existing carton and moved/unmoved quantities can be identified and reconciled before retry; blind repeat is not accepted as recovery. |
| PAC-09 | P0 | Two benches attempt the same tote and a user repeats carton completion. | No duplicate packing or lost stock; any partial state is visible and has a proven recovery procedure. |
| PAC-10 | P0 | Inspect newly packed cartons for downstream shipment plan and shipping eligibility. | Final cartons, not just source totes, have the correct destination/plan; missing planning is resolved before loading. |

## 13. Standalone shipments and dispatch

Owner: shipper. Sources: [shipping](../warehouse-processes/outbound/loading-and-dispatch.md), [shipping engine](../../Web/engine/shipping/service.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| SHP-01 | P1 | Create/edit an open shipment via desktop and handset; resolve by reference. | Operator can select the intended shipment and review correct details. |
| SHP-02 | P0 | Add eligible cartons or a root cage with nested containers; scan again. | Actual eligible contents appear once on the intended shipment. |
| SHP-03 | P0 | Add wrong-location, unallocated/partly allocated, conflicting-shipment or blocked-task stock. | Ineligible contents cannot silently become shippable; cause is clear. |
| SHP-04 | P0 | Review shipment lines, cancel the ship confirmation, then confirm physical departure. | Cancellation issues no stock; successful confirmation issues exactly actual shipment quantities. |
| SHP-05 | P0 | Ship the order across multiple shipments/cartons. | Earlier shipment does not falsely complete the order; final fulfilment/shipped totals reconcile. |
| SHP-06 | P0 | Retry a lost ship response and attempt repeat dispatch of a shipped shipment. | No second stock issue; user establishes actual committed state before recovery. |
| SHP-07 | P0 | Attempt ordinary ship action on a journey-controlled shipment. | Journey dispatch control cannot be bypassed. **[C]** |
| SHP-08 | P1 | Record tracking and produce the site's shipment documentation/handoff. | Tracking belongs to the right shipment; external carrier booking is separately verified. **[C,A]** |

## 14. Journey planning, directed loading, and departure

Owner: supervisor, loader and dispatcher. Entire section **[C]**. Sources: [journey workflow](../warehouse-processes/outbound/loading-and-dispatch.md), [journey engine](../../Web/engine/journeys/service.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| JRN-01 | P1 | Create journey, vehicle/trailer, dock and shipments with delivery sequences. | Load plan exposes the correct vehicle, destination, sequence and version. |
| JRN-02 | P0 | Plan whole orders before clustering and root containers after packing. | Final eligible work maps to intended shipments; conflicts/child-only assignment are rejected. |
| JRN-03 | P0 | Reassign planned work; try reassigning loaded work without unloading. | Valid unladen work can be replanned; loaded content is protected. |
| JRN-04 | P0 | Release with missing shipments/sequences and start loading without a confirmed dock. | Invalid plan/loading start is blocked. |
| JRN-05 | P0 | Have two journeys attempt to use the same active dock. | Conflicting use is rejected and the actual active journey remains identifiable. |
| JRN-06 | P0 | Load containers across reverse delivery sequence and equal-sequence groups. | Offered order matches the policy; scan records hierarchy move and shipment contents together. |
| JRN-07 | P0 | Test strict selection and allowed sequence override. | Out-of-sequence handling follows configuration and any required reason/authorisation. |
| JRN-08 | P0 | Scan wrong journey/root, stale plan, locked stock or container with active work; repeat a valid load scan. | Invalid load has no partial business effect; repeated valid scan does not duplicate contents. |
| JRN-09 | P0 | Unload a container to a valid destination with reason, then reload it. | Inventory location and open shipment content stay aligned; no duplicate quantity. |
| JRN-10 | P0 | Close loading with missing containers, with left-offs forbidden/allowed. | Missing work blocks closure or is deliberately detached for replanning; left-off stock remains in warehouse. |
| JRN-11 | P0 | Reopen loaded work before dispatch; try cancelling a loaded journey improperly. | Supported transitions preserve control; loaded contents require explicit recovery. |
| JRN-12 | P0 | Dispatch a reconciled journey; test premature dispatch, empty shipment, carrier mismatch and unrelated dock stock. | Valid dispatch issues loaded content together; blocking inconsistencies prevent departure confirmation. |
| JRN-13 | P0 | Lose dispatch response or compete with a second dispatcher. | One dispatch effect; all linked shipments, inventory and orders reconcile on read-back. |

## 15. Returns authorisation and disposition

Owner: receiver and supervisor. Sources: [returns](../warehouse-processes/returns/README.md), [returns pages](../../Web/page_system/catalog/pages/returns).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| RET-01 | P1 | Create an RMA, add lines and edit exposed details. | Correct owner, expected quantity and return reference are available to receiving. |
| RET-02 | P0 | Receive full/partial returned quantities through the configured return handset process. | Receipt is attributed to the RMA and correct returns location; stock and remaining authorisation agree. |
| RET-03 | P0 | Receive wrong SKU, excess quantity, or closed/cancelled return. | Invalid return receipt is blocked without creating unrelated stock. |
| RET-04 | P1 | Close a partial return; cancel unused and used authorisations. | Closure deliberately ends receiving; cancellation of used authorisations is protected; history remains available. |
| RET-05 | P0 | Receive with RETURN inspection configured and without it. | Configured inspection is created; absence is explicit and manual handling agreed. Receipt does not prove inspection. **[C,A]** |
| RET-06 | P0 | Restock, hold and scrap separate returned quantities. | Actual moves/approved adjustments and reasons support the outcome; closing RMA alone performs none of these actions. **[A]** |
| RET-07 | P0 | Attempt allocation of uninspected returned goods. | Site controls demonstrably enforce the intended hold; a RETURNS location name or QC outcome alone is insufficient. **[A]** |
| RET-08 | P1 | Reconcile authorised, received, restocked, held and disposed quantities; hand off refund/credit. | Physical/recorded outcomes reconcile; finance acknowledgement is handled externally and separately. **[C,A]** |

## 16. Quality inspection

Owner: inspector and configurator. Entire section **[C]**. Sources: [QC workflow](../warehouse-processes/inspections.md), [inspection engine](../../Web/engine/inspection/service.py), [definitions](../../Web/engine/inspection/definition.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| QC-01 | P1 | Configure default profile/product override and invalid/inactive profiles. | Applicable active profile is selected; override precedence and invalid configuration are clear. |
| QC-02 | P0 | Start exact-stock inspection on desktop/handset and resume a receipt-created inspection. | Correct owner, quantity, receipt/lot, container and location are inspected. |
| QC-03 | P1 | Answer required/optional text, numeric, choice and acknowledgement steps, including zero/false. | Valid answers persist; validation does not discard meaningful zero/false responses. |
| QC-04 | P0 | Follow each configured branch and terminal outcome; test skipped questions. | Only applicable steps/actions execute and the recorded outcome matches the answers. |
| QC-05 | P0 | Move inspected stock from a mixed container and retry the move confirmation. | Only selected stock moves once, as loose stock; unrelated container contents remain. |
| QC-06 | P0 | Leave/resume after saved answers or a move; change the live profile meanwhile. | Progress and original profile snapshot remain coherent and no action repeats. |
| QC-07 | P0 | Alter inspected stock in another session or submit a stale step. | Stale quantity/identity/revision is rejected rather than inspecting different stock. |
| QC-08 | P1 | Correct an erroneous saved answer by cancellation with reason and restart. | Original history remains; saved answers are not silently overwritten and previous moves are not reversed. |
| QC-09 | P0 | Fail inline QC continuation after successful receipt. | Existing inspection can resume; operator does not re-receive goods. |
| QC-10 | P0 | Finish pass/fail/scrap-labelled outcomes and inspect stock eligibility/quantity. | Only configured actual actions occurred; no automatic condition change, disposal, refund or allocation block is assumed. **[A]** |

## 17. Inventory visibility, locks, and traceability

Owner: inventory controller. Sources: [holds/traceability](../warehouse-processes/inventory/holds-and-traceability.md), [lock engine](../../Web/engine/location_lock.py), [traceability engine](../../Web/engine/inventory/traceability.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| INV-01 | P0 | Compare product/location/container inventory and transactions after receipt, movement, picking and packing. | On-hand, reserved and available quantities are consistent without double-counting reservations. |
| INV-02 | P1 | Filter/search by product, owner, location, container and receipt, including loose stock. | Correct rows and totals are discoverable; empty results do not conceal matching loose stock. |
| INV-03 | P0 | Apply IN-only, OUT-only and combined locks; exercise receive/move/allocation/pick paths. | Effective restrictions match the agreed hold policy and enforced operations. |
| INV-04 | P0 | Apply overlapping locks; release only one, then the remaining lock. | Restrictions stay active while another applicable lock remains. |
| INV-05 | P0 | Lock a location with existing pick/replenishment work. | Operators cannot silently bypass applicable restrictions; supervisor can identify and resolve affected work. |
| INV-06 | P0 | Trace a receipt/lot through splitting, loose conversion, replenishment, picking, repacking and shipping. | Remaining/shipped quantities can be attributed back to original source stock and owner. |
| INV-07 | P0 | Trace a shipped order backwards to its receipt/lot and run a mock affected-lot investigation. | Site can identify relevant stock/orders from available records; gaps in a recall workflow are explicitly recorded. **[A]** |
| INV-08 | P0 | Use identical SKU/lot identifiers under different owners and move/count/allocate them. | Owner boundaries remain distinct through all downstream records. |

## 18. Location counts, adjustments, and suspense

Owner: inventory controller. Sources: [reconciliation](../warehouse-processes/inventory/counting-and-reconciliation.md), [count engine](../../Web/engine/counts/service.py), [count regression coverage](../../tests/web/engine/counts/test_receipt_scope.py).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| CNT-01 | P0 | Run queued/ad hoc COUNT_CHECK on an exact whole location. | Submission/history records zero variance with no inventory change. **[C]** |
| CNT-02 | P0 | Count loose/container stock with shortages, surplus, omitted stock, and a genuinely empty location. | Whole-location comparison treats omitted expected stock as zero; operator clearly understands full scope. |
| CNT-03 | P0 | Count 5 units represented by receipt layers 2 + 3 for a non-receipt-tracked SKU. | One physical match, no false receipt-layer variances or unnecessary follow-up count. |
| CNT-04 | P0 | Count receipt-tracked stock and different owners/containers/lots/expiries. | Required distinct scopes remain separate; untracked receipt aggregation does not merge business identities. |
| CNT-05 | P1 | Re-scan a line, enter invalid quantities, and review more than three lines before submit. | Duplicate/accumulating input behavior is visible and understood; operator can verify the complete submission or record a usability gap. |
| CNT-06 | P0 | Run committing COUNT for shortage/surplus across untracked receipt layers. | Physical location corrects through the supported reconciliation policy; corresponding suspense and transactions balance. **[C]** |
| CNT-07 | P0 | Count allocated stock; move stock concurrently; repeat/lost-response submission. | Reservation integrity is preserved; no duplicate correction; stale/ambiguous outcomes have a safe recovery route. |
| CNT-08 | P0 | Run COUNT without valid reason or suspense configuration. | No unexplained inventory change; missing setup blocks or clearly fails the operation. **[C]** |
| CNT-09 | P0 | Enter inventory adjustment as delta and as counted total, including gains/losses. | Operator understands the mode; resulting quantity is correct for each input semantics. **[C]** |
| CNT-10 | P0 | Compare DIRECT and SUSPEND adjustments and adjust a specific traced stock layer. | Correct gain/loss or suspense entry occurs with owner/traceability and reason retained. **[C]** |
| CNT-11 | P0 | Attempt excessive reduction, allocated-stock reduction, wrong receipt/owner or missing traceability. | Invalid correction is rejected without corrupting stock or commitments. |
| CNT-12 | P0 | Resolve positive/negative suspense balances; change the balance in another session before posting. | Exact approved balance clears with its opposite adjustment; stale snapshot is rejected/reviewed. |
| CNT-13 | P1 | Reconcile count follow-up tasks, histories, variance lines and reason-code usage. | Investigator can explain each correction and identify unresolved suspense with an assigned owner. |

## 19. Printing, integrations, usability, and operational recovery

Owner: operational leads and implementer. Sources: [printing](../components/print-worker/overview.md), [integrations](../user-guide/integrations.md), [service recovery](../operations/troubleshooting.md).

| ID | Priority | Task / scenario | Expected business result |
| --- | --- | --- | --- |
| OPS-01 | P0 | Print/scan receiving and carton labels on actual equipment. | Correct unique business ID, readable content, intended printer and scanner recognition. **[C]** |
| OPS-02 | P1 | Make printer unavailable, recover queued work, and reprint an existing label. | Failure is discoverable; reprint does not create another receipt/carton/shipment. **[C]** |
| OPS-03 | P1 | Produce receiving/loading worksheets and required packing/shipping documents. | Documents match current plan/content; required packing-slip route is independently proven. **[C]** |
| OPS-04 | P0 | Import an order, fulfil it and reconcile actual shipment confirmation externally. | Stable IDs, client/owner, base units, quantities and acknowledgements agree end to end. **[C]** |
| OPS-05 | P0 | Import expected inbound work and return actual receipt results, including partial receipts. | External expected/received balances agree and each physical receipt is distinguishable. **[C]** |
| OPS-06 | P0 | Send duplicates, lose responses, deliver invalid/out-of-order references and retry failed integration messages. | Connector identifies outcome and avoids duplicate business effects; no universal API retry guarantee is assumed. **[C]** |
| OPS-07 | P0 | Reconcile accepted shorts, adjustments, returns and external credits under site mappings. | Fulfilment/financial implications are explicit; planned or packed quantities are never reported as shipped. **[C]** |
| OPS-08 | P1 | Use target scanner suffixes, rapid repeated scans, gloves, keyboard, small screen and landscape. | Correct input focus and usable controls; rapid scans cannot silently confirm wrong/repeated operations. |
| OPS-09 | P1 | Use navigation shortcuts, modal/full-page forms, back/cancel and refreshed tables through a complete process. | Business context survives navigation; validations preserve useful input and committed changes become visible. |
| OPS-10 | P0 | Disconnect/reconnect handset and restart relevant services during a stock-changing journey. | Operator can establish last committed action and resume safely; no duplicated inventory effect. |
| OPS-11 | P1 | Run realistic concurrent receiving, waving, picking, packing and counting at agreed peak volume. | Agreed response/wait targets hold and stock/task integrity survives concurrent operation. |
| OPS-12 | P1 | Stop allocation/replenishment/printing background services then restore them. | Backlog is visible and recovers without duplicate work; supervisor has a usable escalation path. |
| OPS-13 | P0 | Reconcile end-of-shift physical stock, transactions, allocations, shipments and suspense. | All discrepancies have a cause/owner; no unexplained stock loss or falsely completed orders. |
| OPS-14 | P1 | Restore a UAT backup and perform a small receipt-to-dispatch smoke journey. | Operations can resume with agreed recovery point/time and reconciled in-flight work. **[C,A]** |

## End-to-end sign-off journeys

Execute these with real handoffs between separate role accounts. Preserve the same business references throughout; do not substitute pre-existing picked stock to skip a broken picking stage.

| Journey | Priority | Process to execute | Final proof |
| --- | --- | --- | --- |
| E2E-01 | P0 | PO → part receipt → balance receipt → close → putaway → order → allocate → cluster → release → container pick → pack → standalone ship. | Exact received/shipped/remaining stock and source-to-order lineage; appropriate order/wave completion. |
| E2E-02 | P0 | Receive to non-pickable reserve → order allocation fails → replenish → allocation retry → bulk cluster/pick → mixed-tote pack → ship. | Reserve/pickface/tote/carton balances reconcile and every order receives its intended quantity. **[C]** |
| E2E-03 | P0 | Multi-SKU, lot/expiry ASN → atomic receipt → inspection → approved move → order fulfilment → trace shipped stock back. | Pre-advice/actual traceability and inspection history survive the complete journey. **[C]** |
| E2E-04 | P0 | Short pick → cycle count → suspense investigation/correction → replenishment/reallocation → complete order. | No lost or duplicate demand; stock discrepancy and customer fulfilment both resolved. **[C]** |
| E2E-05 | P0 | Partially accept short → pack/ship reduced quantity; separately accept whole-order short. | Original ordered quantity retained; actual fulfilment and short statuses/adjustment history agree. **[C]** |
| E2E-06 | P0 | Several orders → final cartons/cages → multi-stop journey → unload/reload → close loading → dispatch. | Final planned/loaded/shipped hierarchy and quantities agree; no premature stock issue. **[C]** |
| E2E-07 | P0 | Journey with left-off carton → dispatch actual load → replan retained carton → later departure. | Left-off stock remains available for deliberate replanning; no false first-dispatch confirmation. **[C]** |
| E2E-08 | P0 | Ship order → authorise return → return receipt → inspect → split restock/hold/disposal → external credit handoff. | Returned quantity is accounted for once and each disposition has physical/transaction evidence. **[C]** |
| E2E-09 | P0 | Repeat core receipt-to-ship journey with two owners sharing a SKU and concurrent operators. | No cross-owner selection or stock leakage and all quantities reconcile. |
| E2E-10 | P0 | Lose responses at receipt, pick, pack and dispatch boundaries, recovering each before continuing. | Each business event occurs once or partial state is explicitly reconciled; recovery is practical for warehouse staff. |

For an isolated journey, reconcile by product/owner and required traceability: closing on-hand equals opening on-hand plus receipts/returns plus net approved adjustments minus actual shipped quantity, including suspense consistently. Internal moves, reservations, picking and packing do not themselves reduce total warehouse stock. Reconcile document commitments separately: ordered, accepted short, remaining fulfilment, picked and shipped quantities must agree with the supported lifecycle.

## Suggested execution order and sign-off

First run access/setup and E2E-01/E2E-02 to expose foundational blockers. Then execute the applicable detailed scenarios, exception and recovery cases, integrations and physical-device checks. Finally repeat all launch-scope end-to-end journeys with the release candidate and reconcile opening/closing stock.

Suggested exit criteria: all in-scope P0 tests and journeys pass; all P1 scenarios are executed with unresolved defects explicitly accepted by the accountable operational owner; no unexplained stock/ownership/traceability discrepancy; no unresolved duplicate transaction or dispatch-control issue; every critical exception has a tested operator/supervisor recovery route. Record justified Not applicable decisions and outstanding P2 improvements. Obtain sign-off from receiving, inventory, outbound, shipping, system administration and integration owners as applicable.
