# Quantity scoped wave assignments

Implemented and verified on 18 October 2026. The single-quantity database design below was reviewed and approved before migration.

Let one customer order be picked and shipped through several waves, including waves running at the same time. Each wave records how many units of each order line it will handle. A quantity that is not assigned to another wave can be waved without waiting for earlier picks or shipments to finish. Finished waves keep their original history.

For example, a customer orders ten units. The configured SQL selects four for Wave A and six for Wave B. Both can be worked at the same time, and the customer still has one order. There can be many reasons for this split; the assignment model does not prescribe one.

This covers SQL-based wave selection, partial allocation, short picks, multiple parcels, partial shipments and waving the balance while earlier work is still in progress. It does not add a separate fulfilment release or create a new customer order for the balance. Putwalling, merging picks, and new consolidation workflows are outside this build.

## Main rules

An **assignment** is the record of an order line's quantity in a wave. For example: “Wave A will handle four units from order line 1.”

**Defer** means remove unpicked quantity from this wave and leave it on the customer order for later. **Accept short** means agree not to supply that quantity and reduce the order's fulfilment target. These have different effects and must stay separate.

- Support container picking and bulk picking, including several orders in one bulk container and several containers for one order.
- An order line can have several unfinished assignments in different waves. Each owns a separate quantity; their combined quantities and shipments must never exceed what the customer is owed.
- Keep the current filter/SQL approach for defining waves and allocation rules. Update wave selection to choose order lines and quantities, rather than only whole order headers. SQL may select part of the available balance; selecting the whole balance remains the default.
- Release requires enough reserved stock and pick tasks for the quantity the wave will handle. If four of ten units are allocated, the supervisor can defer six and release the four.
- After a short pick, keep the missing quantity in the current wave until it is retried or deliberately deferred.
- Shipping one parcel does not automatically finish the wave or release other quantities for another wave.
- Keep each quantity linked to its original assignment through the existing picking, packing and shipping processes. New ways of bringing picks together can be built later.
- A wave can finish when all its assignments are finished, all pick tasks are complete or cancelled, and no picked stock or open shipment content remains to be shipped.
- Leave deferred quantities unfulfilled on the original order. They can be selected again through the normal waving process when eligible. Deferring does not automatically create a wave or reopen a finished one.

An assignment is **finished** when everything it still needs to supply has shipped. Record deferrals in the existing command history and accepted shorts in the existing order quantity-change history. If all its quantity is deferred or accepted short, it can finish without a shipment, but it must not be shown as shipped.

There is no requirement to finish A before starting B. If A owns four units and six are unassigned, B can take the six while A is allocating, picking, packed or waiting to ship. If A still owns all ten, first defer the six from A before assigning them to B. Picking only four does not by itself release the other six.

## Build constraints

1. **Keep APIs minimal and reusable.** Use the existing APIs first. Before creating any new API, show the user the proposed route, purpose and request/response shape, explain why an existing API cannot do the job, and get their approval. Do not create endpoints specific to one scenario when a generic operation will work.
2. **Use configurable JSON pages wherever possible.** New or edited pages should use the existing dynamic-page system. Where a screen already uses custom code, such as wave screens or allocation-rule configuration, extend that screen using its current layout, components and interaction patterns. Do not invent new dialogs or page layouts for this work.
3. **Keep the current components and technology.** Reuse the existing UI components and application structure. Add no new components, libraries, frameworks, services or technology choices for this change. Put the required logic into the existing parts of the application.
4. **Keep the database simple.** Store the assignment quantities and links needed to identify their work. Derive totals where practical and reuse existing audit and request-retry mechanisms. Avoid extra layers, duplicate ownership tables and a separate rules or event framework.
5. **Do not build backwards compatibility.** The app is in development and has no customers. Update the code, SQL, page definitions and test data together instead of adding old/new modes, compatibility adapters or customer-data migration machinery. Any reset of existing development data must be agreed separately before it is done.

These constraints apply to every implementation step below. In particular, approving this plan does not approve an as-yet unspecified new API.

## What we already have and what needs to change

The [order demand calculation](../../Web/engine/orders/demand.py) already tracks the total quantity to supply, what has shipped and what is allocated. Keep this order-level calculation. We can also reuse allocation splitting and shipment history.

| Today | Needed change |
| --- | --- |
| `WaveOrders` links a whole order to a wave | Replace or adapt that membership to record the lines and quantities each wave handles |
| An active wave can block the whole order from another wave | Subtract quantities owned by all assignments and offer the unassigned balance |
| Allocation requests identify an order line | Also identify its wave assignment and request only the required/missing quantity |
| Only one allocation request can be active per order line | Allow separate active requests for different assignments of that line |
| Wave selection applies SQL at whole-order level | Keep SQL configuration and extend it to select order lines and quantities |
| Clustering finds allocations through the orders in the wave | Use only that wave's allocations that still need pick tasks |
| Old tasks can make a wave look ready | Check whether the current allocations have the right pick tasks |
| Picking checks every wave containing the order | Check the wave that owns this pick task |
| Wave progress follows whole-order statuses | Calculate progress from the work assigned to this wave |
| Packing splits or moves allocations | Keep the assignment link on every resulting allocation |
| Shipping deletes used allocations | Keep the assignment link on task details and shipment lines after shipping |

The [wave lifecycle design](order-based-wave-lifecycle.md) and [wave allocation documentation](wave-allocation.md) now describe the implemented assignment model and APIs.

## Records and quantity calculations

Use a simple assignment record called `wave_orderlines`. Link it directly to the wave and order line; the order can be found through its line. Replace or adapt the existing `WaveOrders` membership rather than keeping a second table just for compatibility. Store:

- A permanent assignment ID and the order-line ID.
- One current `quantity`: how much this assignment must supply. Zero is valid after all work has been deferred or accepted short.
- Who changed it and when.
- When the assignment finished (`settled_at`).
- A version number, so an old screen cannot overwrite a newer change.

Allow one assignment for each line within a wave. Each other wave gets a different assignment ID, including when both waves are unfinished. Keep the unique wave/order-line rule, but do not add a unique rule allowing only one unfinished assignment per line. Protect the combined quantity by locking the order line and checking all its assignments before adding or changing work.

A deferral or accepted short reduces the current assignment quantity. Record its previous and new values, reason, user, time and request ID in the same transaction. Use existing durable command records for assignment changes and existing `orderline_quantity_adjustments` for accepted shorts. Do not add a new history table. Creation records retain the original quantity; reports showing historical deferral totals can read the command history. Do not maintain separate deferred, accepted-short, allocated, picked or shipped counters on assignments. Do not delete assignments with work against them or rewrite their shipping history.

Add the assignment ID to allocation requests, allocations, pick-task details and shipment lines. Check that each record refers to the correct order line and wave. Each pick-task header must belong to one wave. Store that wave directly or find it through its assignment links; a reference such as `WAVE_126_...` is only a label.

Keep these links when stock moves, an allocation splits, a short pick gets replacement stock, a carton is packed, or a shipment is created. They must survive the allocation being deleted at shipping. A bulk group can contain several assignments, but each line keeps its own link.

Preserve assignment links through any allocation split or movement already supported by the app. This keeps the records useful for future putwalling or merging work without adding those workflows now.

Use these calculations for each assignment:

```text
quantity this wave must supply = assignment.quantity
quantity still to ship = quantity this wave must supply - shipped
quantity still to ship = picked but not shipped + quantity still to pick
```

Find picked-but-unshipped quantities from active allocations with `picked_at` set. Preserve this timestamp and assignment link through packing splits. Do not count the same stock again just because it appears in several old tasks. Count shipped quantity from shipment lines marked `SHIPPED`. Open shipment lines are not shipped quantity.

For the customer order line:

```text
balance not assigned to a wave = fulfilment quantity
                                - total shipped
                                - quantities still owed by existing assignments
```

Any positive balance can be selected for another wave immediately, even while earlier assignments are unfinished. For example, A can still owe four units while B takes six unassigned units. If six are deferred from A, they become available once that deferral is committed, without waiting for A's parcels to ship.

Use the existing whole-unit rules. If calculations produce negative quantities or conflicting history, record the problem and block the action. Do not hide it by changing a negative result to zero. Displaying zero is acceptable only after the problem has been recorded and unsafe work has been blocked.

The following checks must always hold:

- Total shipped plus quantities still assigned cannot exceed the order line's fulfilment target.
- An assignment cannot have more shipped or picked stock than it is meant to supply.
- Deferral applies only to unpicked work. It cannot include shipped, picked, packed or loaded stock, or stock already included in an open shipment.
- Allocation requests, reservations and pick tasks must stay within the quantities needed for that assignment. A queue request does not create extra customer demand.
- Accepting a short reduces both the order's fulfilment target and the assignment's target by the same quantity, in one database transaction. Deferring quantity leaves the customer's target unchanged.
- Removing work from one assignment must not release another assignment's stock or tasks.

Keep support for stock explicitly allocated before an order is waved. When a quantity joins a wave, attach only the appropriate unassigned allocations and queue entries in the same transaction. Split an allocation if needed; do not take a reservation owned by another assignment. Reject cases where the correct owner is unclear. Background jobs must process each assignment's missing quantity separately and must not accidentally allocate a deferred balance because the whole order still looks incomplete.

## Approved database design

Store the amount of work an assignment owns; derive operational progress from allocations and shipments. Before allocation exists, the assignment quantity still records the warehouse's commitment. Deferring and accepting a short both reduce that quantity, but only accepting a short reduces the customer order's fulfilment target.

```mermaid
erDiagram
    ORDERS ||--o{ ORDERLINES : contains
    WAVES ||--o{ WAVE_ORDERLINES : owns
    ORDERLINES ||--o{ WAVE_ORDERLINES : divides_between_waves
    WAVE_ORDERLINES {
        bigint id PK
        bigint wave_id FK
        string orderline_id FK
        int quantity "Current amount to supply; at least zero"
        int version
        timestamp settled_at
        timestamp created_at
    }
    WAVE_ORDERLINES o|--o{ ALLOCATION_QUEUE : requests
    WAVE_ORDERLINES o|--o{ ALLOCATIONS : reserves
    WAVE_ORDERLINES o|--o{ TASK_DETAIL : identifies
    WAVE_ORDERLINES o|--o{ OUTBOUND_SHIPMENT_LINES : preserves_ownership
    WAVES o|--o{ TASK_HEADER : owns_pick_work
    TASK_HEADER ||--o{ TASK_DETAIL : contains
    ALLOCATIONS o|--o{ TASK_DETAIL : supplies
```

Add `picked_at` to allocations and preserve it through splits. Add `closed_at` and `close_reason` to waves. Add `wave_assignment_id` to the existing order quantity-adjustment history for accepted shorts. That history table already exists; no new history table is required. Existing durable API command records retain assignment creation and deferral details, including actor and before/after quantities. Generate a server request ID when a caller does not supply one, so successful mutations are always recorded.

Use unique `(wave_id, orderline_id)` assignments and one active allocation request per assignment. Keep a separate active-request rule for unwaved preallocation. Nullable assignment links support existing replenishment and preallocation; wave-owned work must have consistent line and wave links. Calculated SQL views expose the same assignment demand and unwaved balance as the engine.

| Progress value | Source |
| --- | --- |
| Assignment responsibility | `wave_orderlines.quantity` |
| Allocated | Active allocations for this assignment |
| Picked, awaiting shipment | Active allocations with `picked_at` set |
| Shipped | Assignment shipment lines marked `SHIPPED` |
| Still to ship | Assignment quantity minus shipped |
| Missing allocation | Assignment quantity minus shipped minus active allocations |

## Keeping SQL based wave selection

Keep the current SQL/filter approach for defining waves and the existing SQL-based allocation rules. Extend it to choose order-line quantities. Splits may have many business reasons; do not build a special carton, UOM or picking-method rule system for this change.

Keep the current wave profiles, strategies, scheduled processing and configuration screens. Wave selection decides which lines and quantities a wave owns. Allocation rules then choose suitable stock for those assignments, using the existing templates and SQL. A wave assignment limits how much can be allocated; it does not replace the stock-selection rules.

Update the candidate data used by wave SQL to include the order header, order line, fulfilment target, total shipped, quantity still assigned to other waves and available balance. Apply the profile filter to those line-level candidates instead of selecting whole orders and assigning every line in full.

Use the existing profile's SQL configuration for both eligibility and quantity. Keep a single `filter_sql` query in the existing profile. It returns `orderline_id` and may also return `quantity`. If the quantity column is omitted, use the line's full available balance. Expose the order header, order-line and balance data through a shared `wave_candidates` source that the query can select from. For example: `SELECT orderline_id, LEAST(available_quantity, 4) AS quantity FROM wave_candidates WHERE customer LIKE '%ACME%'`. Do not add a separate quantity expression field or a separate rules engine.

The shared selection result must identify an order line and the quantity proposed for this wave. Return one result per line. Reject duplicate line results rather than silently assigning their quantities twice. Existing order-level screens can group these results for display while preserving the line quantities underneath.

Use the same selection calculation for preview, manual waving and scheduled waving. Show both matching lines and their proposed quantities in the existing preview/configuration conventions. Update the example SQL, configured page queries and test data to the new line-level structure; old SQL shapes do not need a compatibility mode.

SQL proposes work; the normal wave service saves it and enforces the quantity limits. Recheck the line's balance and evaluate the selection under the required locks before saving. If another wave has taken quantity since the preview, recalculate using the configured SQL or return a refresh/retry conflict. Do not blindly trim a stale quantity in a way that changes what the SQL rule meant.

Accept only valid whole-unit quantities within the line's available balance. A zero result creates no assignment or pick task; negative, fractional or excessive results are rejected. Save only lines belonging to the selected order/client and reject cancelled or otherwise ineligible work. Repeating a successful request returns its original result rather than selecting the balance again.

No manual quantity-entry screen is required. Extend the existing SQL configuration fields using the same controls and layout already used there, and use dynamic JSON pages for other page changes wherever possible.

## Partial allocation and releasing a wave

Before release, let a supervisor choose **Defer remaining quantity** for stock that could not be allocated. This proposed action calculates the missing quantity; it does not require a field for manually choosing each line's quantity. Leave that extra GUI feature for later.

For ten assigned units with four reserved, deferring six means this wave now needs to supply four. Its allocation percentage and readiness checks use four. The other six stay on the customer order for later.

Clustering means creating pick tasks from allocated stock. Create tasks only for this assignment's allocations that still need them. Running clustering again must not duplicate work. Cancelled tasks do not count as coverage. A completed task from an earlier pick must not cover a new allocation for the same product and order line.

Before release, check quantities, reservations, task links and whether the required pick work exists. An order that has already shipped some units can still have valid work in a new wave. Cancelled orders and inconsistent quantities remain blocked.

## Short picks and recovery

If the picker finds four of ten units, record four picked and keep six outstanding on that assignment. Keep the original task marked `SHORT` with the actual picked quantity. Calculate retry quantities from the current records; repeating a request must not keep adding six to the allocation queue.

Provide two choices:

| Choice | What happens |
| --- | --- |
| Retry in this wave | Allocate the missing quantity to the same assignment and create tasks only for stock that still needs picking |
| Defer the unpicked balance | Stop the unfinished tasks and allocation requests for that quantity, release unused reservations, and record the quantity left for later |

Allow more pick tasks to be created for missing stock in a released wave. Keep its release date and completed work unchanged. If the earlier task header is finished, create a new one. Check the owning wave when the scheduler creates work and when pickers claim or complete it.

Keep Container Picking's existing option to find replacement stock immediately after a short pick. The replacement must keep the same assignment and follow the existing allocation rules. Bulk Picking uses the shared retry process; this plan does not add immediate replacement picking to it.

Apply a deferral as one transaction: recheck the assignment, stop the relevant unfinished work, reduce or close its queue entries, release unused reservations, record the change and update progress. Finish task headers where appropriate. If allocation or picking is already changing those records, reject the deferral and let the supervisor retry. Deferral itself does not move stock.

Include the recovery fixes found during GUI testing:

- A zero pick records the shortage without trying to stage an empty tote.
- A wrong staging scan lets the picker correct it, or leaves a clear way to resume staging later.
- Exiting after picking some stock preserves its assignment and tote. Resuming offers only the unfinished quantity.

Keep **accept short** separate. If ten were ordered, four were found and six are accepted short, the ordered quantity stays ten but the fulfilment target becomes four. The six must never appear in another wave. Update the assignment and the existing order quantity history together. Handle the case where the entire quantity is accepted short too.

## Partial shipments and finishing a wave

An assignment can produce several parcels and ship through several shipments. A shipment can contain lines from several assignments, subject to the existing client, destination, container and journey rules. Find each line's assignment through its allocation and saved links, rather than assuming everything in a container belongs to one assignment.

When a parcel ships, reduce its reserved stock and save the shipped quantity in one transaction. Other parcels keep their assignment. Packing, moving, adding a container to a shipment or loading it does not make that quantity available for another wave. Repeating shipping confirmation must not deduct stock twice.

Existing packing and shipping checks must use the stock and tasks involved in the selected containers. Unfinished work in B must not block ready stock in A merely because both belong to the same order line. A container with unfinished work of its own remains blocked. This is a correction to the existing checks, not a new consolidation or shipment-holding process.

Add **Finish wave and defer remainder** to the existing wave commands. Show which lines and quantities it will affect before confirmation. It can finish only if unfinished unpicked work can be safely stopped and all picked stock that the wave must supply has shipped.

If another parcel belonging to this wave is still picked, packed, added to an open shipment or loaded, show the container or shipment blocking completion and keep this wave open. A supervisor can defer unpicked quantities earlier; those quantities can enter another wave as soon as the deferral is committed. Picked stock still belonging to A must not block separate work in B.

Record when a wave is closed and why. Show shipped, deferred and accepted-short quantities separately. A wave with everything deferred can finish with nothing shipped; it must not be labelled shipped. A normal wave can finish automatically once its quantities have shipped and its tasks and staging work are finished.

Calculate wave progress from its own assignments. Calculate order progress across all its waves and shipments. Wave A must not wait for the whole order to finish in Wave B, and activity in B must not change A's finished totals. Where an existing shipment contains lines from several assignments, shipping must update each owning wave by its own quantities. This does not require a new way of combining picks. Calculate progress in batches rather than making a database query for every assignment.

Update the lifecycle configuration, SQL-backed progress queries and shipped defaults to use assignment quantities rather than whole-order status for wave progress. Update development examples and tests to match. There is no requirement to keep a second mode for the old behaviour.

Keep the existing journey loading and departure rules. If a picked container is left behind, keep its stock and assignment and let it be planned onto another shipment or departure. It does not need picking again. Moving already-picked quantities between waves is outside the first version; that stock must ship or be otherwise accounted for before its assignment finishes.

Check the existing order-level shipment plan, `Orders.planned_outbound_shipment_id`, when creating new work. A new assignment must not inherit a shipment that has already departed, and changing an order default must not relink already packed or loaded containers. Keep the current container/shipment planning flow and preserve assignment links on its stock and shipment lines. Add only the changes needed to keep that existing flow correct; new decisions about holding or combining picks are outside this build.


## Adding the remaining quantity to another wave

List orders with quantities available for waving, even if they already appear in unfinished waves. Show ordered quantity, fulfilment target, shipped quantity, quantities still owned by each wave and the available balance. Existing work reduces that balance by its quantity; it does not block the entire line.

Selecting an order applies the configured SQL to its available line quantities. Without a quantity calculation, assign the full balance selected by the filter. Keep the existing order selection approach; the server creates and checks each line's assignment. There is no manual line-quantity selector in this build. After release, extra quantity needs a new assignment in another wave; it must not silently enlarge the released work.

Deferral leaves the balance on the same order without creating its next wave. Once eligible, that balance can be picked up by the usual manual or scheduled wave selection, just like other outstanding work. Do not add a separate job that automatically creates a wave whenever quantity is deferred.

Recheck quantities when saving. Repeating the same request must return the same result, so a double click cannot assign the quantity twice. Keep old tasks and shipments linked to their original assignment when the line appears in a later wave.

On the wave screen, show what was assigned, what the wave still needs to supply, what is reserved, picked but unshipped, shipped, deferred and accepted short. Make it clear what each percentage measures. On the order screen, show totals across waves and the waves that contributed. Keep the current app styling, page patterns, permissions and confirmation controls.

## Examples the implementation must pass

These are expected results for future tests, not claims that the proposed changes already work.

| Scenario | Expected result |
| --- | --- |
| Ten ordered, four allocated before release | Defer six and release four in A. B can take six as soon as the deferral is committed, even before A starts picking |
| Pick four of ten and short six | Four stay in A's tote; six stay in A until retried or deferred |
| Retry those six in A | Create six units of new pick work without repeating the completed four |
| Defer six while A's four are being picked or waiting to ship | A keeps its four. B can immediately take the six still owed. Deferral itself creates no wave |
| Pack A's four units in two parcels of two | Shipping the first parcel leaves two in A. It creates no new pick demand and does not finish A |
| Pick all ten into parcels of four and six | After four ship, the other six remain picked in A and must not be picked again |
| Pick four and accept six short | Reduce the fulfilment target to four. Ship four and finish; B has nothing to take |
| Pick zero with the normal shortage setting | Do not move stock or stage an empty tote. Retry ten, or defer ten and finish with that reason recorded |
| Pick zero and accept the whole quantity short | Reduce fulfilment to zero and finish without shipping or creating another wave |
| B ships its six in parcels of two and four | The order reaches ten shipped. A's shipped total stays four |
| A bulk group needs four for one order and six for another, but only five are found | Pick four for the first assignment and one for the second. Only the second has a shortage of five |
| Pick four, then exit before picking the other six | Keep the four in their tote and resume only six, without duplicate stock reservations or lost staging work |
| Leave a picked container off a journey | Keep its stock and assignment so it can be planned for a later departure, without picking it again |
| SQL selects four of ten for A and the remaining six for B | Both assignments can be unfinished at once, regardless of the reason for the split |
| Create those assignments in the opposite order or at the same time | Recheck SQL results and available quantities before saving; never assign more than ten in total |
| Ship A's ready stock while B is still picking | The existing shipping flow handles A's stock without waiting for unrelated work in B. Only A's shipped total changes |
| Ship B before A | Finish each assignment from its own work, regardless of order |
| A has a shortage while B is picking the same order line | Retry or defer only A's shortage. Do not change B's queue entries, stock or tasks |
| Accept a short in A while B is active | Reduce the order target and A's target by the same allowed quantity; preserve B's commitment and reject any reduction that would leave existing work exceeding the new target |

## Preventing clashes and duplicate work

Use the existing database transaction and request-retry protections. Creating, deferring, retrying, accepting short, cancelling and finishing work must check the version or current state before making changes. If the records changed since the screen loaded, ask the user to refresh or retry.

Use a consistent approach to locking records across allocation, picking and shipping. Test simultaneous actions before introducing locks that wait on one another. Keep the existing “busy, retry” behaviour where that avoids two operations waiting forever for each other.

Replace the one-active-queue-row-per-order-line rule for wave-owned work with one active queue request per assignment. Two assignments for the same line can therefore wait for or reserve stock independently. Retain a separate one-active-unassigned-request rule for the existing preallocation path, and leave replenishment queue rules unchanged. The schema change must replace the old index so it does not still reject valid parallel requests.

Requests, retries, worker claims and shortages must use the assignment ID, not select the first queue row for the order line. Each worker caps its request to its assignment's uncovered quantity. Lock the relevant order line when changing total commitments, and use normal inventory reservation locks so different assignments cannot reserve the same units. Assignment versions protect individual changes but do not replace the check across all assignments.

An existing request that supplies only an order or line ID must resolve missing demand separately for each active assignment and return their queue results. It must not guess one wave or queue the whole line against each wave. Explicit preallocation of still-unassigned demand stays separate and must not duplicate stock requests already owned by assignments. Use wave/assignment priorities to schedule the work, without mixing quantities because the order line is shared.

Apply the same quantity limits to order edits, cancellations, inventory adjustments, allocation splitting, packing and allocation requests from integrations. Do not reduce the fulfilment target below what has shipped or is still reserved for existing work unless that work is safely dealt with in the same transaction. Cancelling work must not erase shipping history or make picked stock appear to need picking again.

## Implementation steps

| Step | Work | Ready when |
| --- | --- | --- |
| 1. Quantity rules and tests | Define calculations, the SQL selection result and tests for historical tasks, parallel assignments and partial shipping | Tests reproduce the current bugs and check the proposed totals independently |
| 2. Simple database changes | Add or adapt the assignment record and required links; replace queue uniqueness with assignment-based rules; update development setup and fixtures | Fresh setup works, the schema stays straightforward and parallel requests are allowed safely |
| 3. Keep links through existing work | Update allocation, splitting, both clustering methods, picking, replacement stock, current packing operations and shipping | Existing operations keep the right assignment and can be retried safely, without new consolidation flows |
| 4. Wave actions and SQL | Extend the existing SQL/filter setup to line quantities; add retry after release, defer and finish actions; replace whole-order wave checks | A and B handle separate quantities of the same line at the same time and finish independently |
| 5. Existing screens and JSON pages | Update wave selection, progress and recovery prompts using dynamic pages or the current custom-screen conventions | Operators run the examples through the existing UI patterns, without a new page layout or dialog design |
| 6. End-to-end checks | Test schema setup, simultaneous actions, SQL configuration, GUI workflows, permissions and performance; update the guides | Totals agree, wave history stays correct and screens remain responsive |

The main code areas are `Web/models.py`, Alembic database upgrades, `Web/engine/orders/demand.py`, wave and allocation services, `Web/engine/tasks/service.py`, lifecycle services, both clustering workers, stock movement and packing, shipping and journeys, `gui/src/modules/WaveOrderSelection.tsx`, and the relevant page definitions.

Reuse the existing APIs where possible. Review and document the assignment and SQL quantity fields needed in existing requests, responses and configuration before implementation. Any proposed new API needs the user's approval before it is created and must be generic and reusable. This document creates no API. All supported entry points must use the same quantity checks; preserving old request shapes is not a requirement.

## Development database setup

This app has no customers, so use one clear schema and behaviour for the new model. Update the database definition, normal Alembic revision, fresh setup, SQL configuration, page definitions and development fixtures together. Do not keep both whole-order and quantity-based wave implementations running.

Do not build customer-history backfills, legacy ownership records, old/new lifecycle modes, API compatibility adapters or a specialised rollback framework for this change. Remove or update obsolete wave assumptions in the code and tests instead.

If existing development records can be updated simply and reliably, include that in the normal schema change or fixture update. If they would need guesswork or a large migration effort, identify the affected data and propose a targeted reset/reseed. Get agreement before resetting or deleting any existing development data. This plan does not authorise that deletion.

Stop workers before applying breaking changes so old code cannot write records using the old rules. Start the updated services together after the schema and configuration match. Keep the existing development/deployment tools and technology.

Verify that a fresh database can run the complete workflow and that the agreed development-data upgrade or reseed gives the same results. History created after the change must remain correct, including after shipping deletes consumed allocations.

## Testing and completion

Extend the existing PostgreSQL tests for allocation, wave progress, clustering, status changes, task execution, packing and shipping. Calculate expected results independently; do not use the production calculation to generate its own expected answer.

Test two waves competing for the same balance and two waves correctly taking different portions of it. Test SQL line/quantity selection in either order, repeated requests, repeated shortage handling and repeated clustering. Test shortages, accepted shorts and deferral while another assignment is allocating, picking or shipping. Test shipping confirmation being repeated after its first response was lost. Rejected actions must leave no partial quantity or assignment changes.

Also test old shipment plans after departure, adopting stock allocated before waving, and blocking shipping when unfinished pick work still uses that stock.

GUI tests must create orders, wave assignments, allocations and releases through the supported screens. Stock and setup data can be prepared in advance, but the main repeat-wave test must start with a real wave, rather than a manually released task outside a wave.

Cover single-order picking, several totes, mixed orders, grouped bulk picking, zero picks, interrupted picks, existing packing splits, desktop shipping, handset shipping and journey dispatch. Include ready containers whose other assignment still has unfinished picks. Check that users without permission cannot defer or finish waves through either the screen or a direct request. New putwalling, merging, multi-source carton close and consolidation flows are not acceptance requirements for this build.

Run this main test from start to finish:

1. Order ten and assign ten to Wave A.
2. Allocate all ten, create the pick tasks and release A. Pick four and record the other six as short.
3. Defer the six. Check that deferral creates no wave and that normal selection can now assign six to B immediately.
4. Allocate, cluster and release B while A's four are still waiting to ship. Both assignments must stay active with the correct quantities.
5. Pack A's four into two parcels and ship the first two. Check that this creates no additional available pick quantity.
6. Pick and ship B's six while A's second parcel remains unshipped. Check that B can finish independently.
7. Ship A's second parcel and finish A. Check that the order shows ten shipped, A shows four and B shows six.

Also test deferring unallocated quantity before release. Check that deferral leaves the order outstanding, creates no new wave, and makes the balance available to normal wave selection without waiting for earlier picking or shipping to finish.

Run a second end-to-end test using the existing SQL configuration approach: select four units of one order line for A and the remaining six for B while both are active. The reason for the split is not part of this test. Repeat with the assignments created and shipped in the opposite order. Configuration and master-data fixtures may be prepared in advance; operational assignments and stock changes must use supported workflows. Manual line-quantity selection remains outside the GUI scope, but SQL-based quantity selection and simultaneous assignments are part of it.

Measure progress-query performance on waves of 10, 100 and 1,000 orders. Use grouped queries rather than one query per assignment. Changes to an order must not recalculate every old wave unnecessarily.

The change is complete when the examples, quantity checks, schema setup, permissions and GUI tests pass, with saved evidence. Parcel and shipment history created under the new model must remain readable after its allocations have been deleted.

## What this makes possible later

Simultaneous waves for separate quantities of the same order line are part of this version. Permanent assignment IDs and recorded quantities also give us a basis for multiple warehouses and different delivery dates; those later features still need their own routing, scheduling and tests.

A separate fulfilment release could later group assignments when one commitment needs several waves or warehouses. Putwalling, merging picked stock, consolidation, moving already-picked work between waves and splitting deliveries in the way SAP supports are later features. Preserve assignment identity through existing operations so those additions have a sound starting point.

A GUI for manually choosing smaller quantities when adding an order to a wave can still be added later. This build keeps SQL as the way to define selection and quantities, defaulting to the full selected balance when no quantity calculation is provided.


## Implementation and verification

The migration is `20261018_120001`. It replaces whole-order membership with quantity assignments, retains ownership through allocation/picking/packing/shipping, and installs the shared SQL demand views. Unused duplicate wave mutation routes and the old whole-order lifecycle mode have been removed. No new API routes, UI components, libraries or services were introduced.

The database was backed up before schema changes. Its checksum and archive contents were verified, then a full restore and migration rehearsal succeeded in separate databases. A fresh empty-database installation also passed, including page/process/engine catalogs and lifecycle configuration.

Independent implementation and testing agents verified the work. The full backend run passed 2,040 tests with relevant isolated PostgreSQL suites enabled; 134 optional tests requiring other explicit environments were skipped. Three later shipment-reference regressions passed separately. All 379 frontend tests, TypeScript checks, changed-file lint/format checks and the production frontend build passed.

GUI checks used clearly labelled `QWQA-*-1018` development fixtures and separate operators. They covered:

- Four and six units of one line in simultaneous waves, selected through the same SQL query contract.
- Ten assigned, four allocated, six deferred, then clustering and releasing the retained four.
- Short picking four of ten, keeping the six-unit shortage on the same assignment until deliberately deferred.
- Creating and releasing fresh work for those six while the original four stayed picked in their tote.
- Both container and bulk picking, zero picks without empty-tote staging, incorrect staging scans, interrupted staging recovery and immediate negative-quantity rejection.
- Packing four into two parcels, shipping two, then picking another wave's six while the second parcel waited to ship.
- Independent shipment confirmations, repeated container registration, durable assignment history after allocation deletion, refreshed shipment status and informative closed-reference lookup.

The detailed local evidence is under `output/quantity-wave-migration/`, including the backup metadata, migration rehearsals, full test logs, fresh-install report and GUI screenshots/verification records. Test browsers were closed after verification; later browser checks ran headlessly at the user's request.

Two older development lines already had reservations plus shipments exceeding their fulfilment targets: `ORD000009-003` and `UAT30-PARTSHIP-L1`. Their records were preserved. Scoped quantity guards diagnose and block unsafe allocation, picking, packing and shipping for inconsistent lines rather than resetting stock or hiding negative balances; unrelated valid work continues normally.
