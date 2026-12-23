# Directed loading V1

Implemented 5 September 2026. This document records the V1 model, operational rules, interfaces, and deliberately deferred scope.

The smallest coherent model is:

```text
Journey
  └── Outbound shipments
        └── Existing containers
```

A **journey** is one planned vehicle departure from the warehouse. An existing **outbound shipment** becomes one delivery/drop within that journey. The existing **container** remains the physical pallet, cage, tote, or carton that is staged and loaded.

The shipment has an optional `consignment_reference`. This can group several shipments under a carrier, customer, or host-ERP consignment without introducing another lifecycle.

The container has a planned shipment that it is to go on, and this is what directed loading uses. Actual membership of the shipment is represented by the existing shipment lines, which are created only when the container is successfully loaded. The planned shipment can be assigned at several stages:

- On the order header on upload
- After upload but before planning (i.e. waving/allocation/clustering/release)
- After/during picking

Planning, container assignment, and dock assignment are independent, nullable facts. An order plan may be added before clustering or later. The order/container clustering boundary creates the physical containers and is the normal point for copying an explicit shipment plan onto them. Post-clustering planning updates those existing containers deliberately. The data model must not encode a mandatory requirement that transport planning precede order release.

**1. Outbound shipment semantics**

The existing outbound shipment is an execution record for allocated goods that will be issued together:

1. An operator creates an empty `OPEN` shipment with a reference and optional type, carrier, service, tracking reference, and notes.
2. The operator scans one or more existing containers into it.
3. The shipping service expands the container hierarchy and creates one shipment line for each active allocation. The line snapshots order, product, owner, lot, source location, source container, and root container.
4. A shipment cannot mix clients, and an allocation can belong to only one shipment.
5. Confirming the shipment deducts stock, removes the consumed allocations, marks the shipment lines shipped, updates order lifecycle, and marks the shipment `SHIPPED`.

Before directed loading, the shipment had no destination, consignee, journey, vehicle, dock, departure, delivery sequence, or planned-order relationship. V1 extends it as the journey's delivery and dispatch record while the journey remains the vehicle departure.

**2. Business relationships and terminology**

| Concept | First-release meaning |
| --- | --- |
| Journey | One scheduled departure of one vehicle/load from this warehouse. It groups several outbound shipments and owns dock and loading progress. |
| Outbound shipment | One delivery/drop on the journey. It can contain several orders and containers, subject to compatibility rules. It retains the existing stock-issue responsibility. |
| Container | The existing scannable physical handling unit. A root container scan includes its descendants. It is the unit staged and loaded. |
| Consignment reference | Optional external/commercial grouping value on a shipment. The same value may appear on several shipments. It has no separate Warehouse Together lifecycle in v1. |
| Planned order shipment | A nullable shipment link on the order, representing the intended drop for the whole remaining order before a physical container is known. |
| Planned container shipment | A nullable planned shipment link on a root container, representing where that physical hierarchy is intended to be loaded. Descendants inherit the root assignment. |
| Shipment line | Existing record of the actual allocated quantity loaded from a container for shipping. It is created only when loading succeeds. |
| Dock | An existing location configured as a loading door. |
| Staging lane | An existing location eligible to stage outbound containers for one or more docks. |

```mermaid
flowchart LR
    J[Journey] -->|contains| S1[Shipment: delivery 1]
    J -->|contains| S2[Shipment: delivery 2]
    O[Order] -->|optional early plan| S1
    S1 -->|actual loaded contents| SL[Existing shipment lines]
    C[Existing root container] -->|planned assignment| S1
    SL -->|root/source snapshots| C
    J -->|nullable assignment| D[Dock location]
```

Store one `delivery_sequence` on each shipment. V1 presents and validates loading in reverse delivery sequence: a vehicle travelling to deliveries 1, 2, and 3 is loaded 3, 2, and 1. Do not add a loading-order field or configuration setting in V1. Keep the sorting logic behind one small service function so a configurable policy can be added later without changing the data model. An authorised override may relax the next-shipment check for an operational exception, but it does not create another sequence. Changing delivery sequence increments the journey plan version and immediately changes the loading order. The system provides sequence control; it does not claim to perform restraint, axle-weight, dangerous-goods, or vehicle-stability planning.

**3. Minimal durable data changes**

| Change | Implemented data |
| --- | --- |
| New `journeys` table | ID/reference, status, planned departure, optional carrier/vehicle/trailer text references, nullable dock location, dock assignment state/source/time, created/updated timestamps, version, cancellation/dispatch timestamps. |
| Extend `outbound_shipments` | Nullable journey ID, nullable consignment reference, delivery sequence, consignee and delivery-address snapshot, optional delivery window, planning/release timestamps, version. Preserve current fields and status compatibility. |
| Extend `orders` | Nullable `planned_outbound_shipment_id` plus assignment source/time. This is a whole-order planning intention and does not increase or copy demand. |
| Extend `containers` | Nullable `planned_outbound_shipment_id` plus assignment source/time/version. This is the planned physical routing assignment on the root container; it is cleared when the container leaves outbound execution or is left off a departing shipment. |

Outbound docks and staging lanes use existing locations. A dock used as the loading destination must be ship-enabled and must not explode containers. In V1, the confirmed dock location acts as the WMS location representing the vehicle load. The migration adds only the `journeys` table and nullable fields on existing records.

- An order can have at most one planned outbound shipment in v1.
- A shipment's planned and actual contents must be from compatible client, destination, and service contexts.
- Multiple shipments can have the same delivery sequence in the journey - in this case they are loaded together.
- A prepared root container cannot span multiple shipments.
- Planned shipment assignment is stored on the root container. Descendants inherit it and cannot have a conflicting assignment.
- A root container or descendant cannot be loaded onto two active journeys.
- The hierarchy of a loaded root container cannot be changed before unloading or dispatch.
- Only one journey can be actively loading at a dock at a time.
- A dispatched journey and its shipment membership are immutable through ordinary editing.
- A confirmed dock must be a ship-enabled, non-exploding location that permits stock movement in and out.

An empty open shipment is useful as the planning shell. Early planning creates it before picking and links whole orders to it. Order/container clustering already groups allocations by order, calculates and splits for container capacity, generates deterministic LPNs, and creates the container and pick task together. Extend that existing boundary to pass the order's explicit `planned_outbound_shipment_id` into each generated root container. The task API validates and writes the assignment in the same transaction as container/task creation.

Do not infer a shipment after picking by inspecting whichever allocations happen to be in a container. If the order was unplanned when clustering ran, its generated containers remain unassigned. A later planning action creates or selects the shipment and explicitly updates the order plus all eligible clustered root containers. It does not update task destinations in V1. An unassigned container may be assigned after picking starts provided it has not been loaded or shipped. Reassignment from one shipment to another requires supervisor authority, optimistic version checking, and validation that neither shipment has been dispatched and the container has not been loaded.

Bulk-container clustering can group compatible demand from several orders into one interim container. Do not assign that bulk container to an outbound shipment in V1. Shipment assignment occurs when its contents are sorted or packed into final order/shipping containers. This avoids pretending that a mixed bulk tote has one delivery destination, but again, will not be part of V1 scope.

**4. Flexible planning and dock model**

The nullable planning model supports installation-specific workflows without adding scenario-specific tables.

The base workflow supports:

- Orders being assigned to outbound shipments before clustering or release.
- Containers being assigned to outbound shipments at any eligible stage, including after picking.
- Outbound shipments being assigned to journeys before or after warehouse work begins.

These operations use shared services exposed through REST actions and dynamic WMS pages. Journey membership is always derived through the shipment; orders and containers are not linked directly to journeys.

V1 does not direct or reserve staging lanes. It assumes that required containers have reached a suitable staging location. Loading moves the selected container hierarchy to the journey's confirmed dock location, which represents placement on the vehicle in the WMS. The journey must be linked to a dock before loading begins; dynamic pages plan and confirm that assignment.

**5. Directed loading, worksheet, and dispatch**

The `2. Shipping/4. Directed Loading` handset process performs the following flow:

1. Scan/select a journey or scan the journey barcode from the worksheet.
2. Confirm the dock and vehicle/trailer identity. Loading cannot begin with only a provisional dock.
3. Show the next shipment group in reverse delivery sequence, including its consignment reference, actual container locations, and expected containers. Shipments sharing the same delivery sequence may be loaded in any order within that group. Do not add a loading-order policy setting in V1.
4. Scan a planned root container from the list. Validate its full hierarchy, actual location, planned shipment, journey membership, sequence, locks, and active tasks. Depending on the handset process settings, either any eligible container can be scanned or strict mode requires the selected container.
5. Confirm physical placement at the dock. In one transaction, move the complete hierarchy to the confirmed dock and create the existing outbound shipment lines from its active allocations. The container becomes actual shipment content only when both operations succeed.
6. Repeat. Support authorised sequence override, damaged or missing container handling, and `UNLOADED` reversal with a destination scan and reason. Unloading removes the container's open shipment lines and moves the full hierarchy to the scanned destination in one transaction.
7. Reconcile and close loading, then dispatch through a separate authorised action. The handset process setting `allow_left_offs` determines whether planned containers may remain unloaded. If false, every eligible planned root container must be loaded. If true, unloaded containers remain in staging with their inventory and allocations unchanged and receive no shipment lines. Closing loading detaches those leftover containers and any remaining unshipped order work from the departing shipment plan so that they can be replanned deliberately.

The Journey Loading Worksheet uses the existing dynamic report and printing pipeline. It includes the journey barcode/reference, confirmed dock, vehicle/trailer, departure, plan revision, print time, shipments sorted in reverse delivery sequence, delivery sequence, optional consignment reference, expected root containers, actual locations, expected/loaded/missing totals, and a preparation-exception section. Planned root containers come from `containers.planned_outbound_shipment_id`; actual loaded roots come from existing shipment-line root snapshots and must be at the confirmed dock.

The barcode identifies the journey; it is not an authorisation token. The printed plan version is shown beside it. Scanning retrieves live data, and all mutations use the current record version and server-side state, so paper cannot override a changed plan.

The journey lifecycle is `PLANNED → RELEASED → LOADING → LOADED → DISPATCHED`, with controlled cancellation before dispatch and reopening from `LOADED` to `LOADING`. Readiness and shipment progress are derived, not manually set.

Dispatch locks the journey and validates:

- Every open shipment line belongs to a currently loaded root container.
- No unexpected container is loaded.
- All shipments are open and operationally compatible with the journey.
- No blocking pick, pack, move, or exception work remains for the loaded containers or departing shipment content.
- The journey has passed loading reconciliation and is in `LOADED` status.

Dispatch calls the existing shipment stock-issue logic for every journey shipment that has loaded content and commits once. A shipment with no loaded content must be removed from the departing journey and replanned before dispatch. Refactor shipment-line creation, shipment-line removal, container movement, and shipment stock issue to support a caller-owned transaction while preserving existing API behaviour. One failure must roll back the whole journey; a retry must not deduct stock twice. The ordinary single-shipment ship action must reject journey-controlled shipments outside journey dispatch.

For shortages or left-offs, do not create shipment lines or change inventory for an unloaded container. Leave the container and inventory in its current location. When left-offs are allowed, loading reconciliation clears the leftover containers' planned shipment assignments and clears the affected orders' shipment plan where unshipped work remains, leaving that work available for deliberate replanning. Because shipment lines are created only during successful loading, the departing shipment contains only loaded inventory.

**6. Dynamic pages and API boundaries**

Use existing page types and the Load & Ship area:

| Page | Purpose |
| --- | --- |
| Journeys | Searchable Table showing departure, dock state, shipment count, preparation/loading readiness, shortages, and status. |
| Create/edit journey | Forms for reference, departure, vehicle details, and manual/provisional dock assignment. |
| Journey detail | Process view linking shipments, actual container locations, loading progress, exceptions, worksheet, and dispatch. |
| Shipment planning | Extend existing shipment pages with journey, delivery sequence, destination, consignment reference, planned orders, and assigned containers. |
| Unplanned outbound work | Orders and containers without a required shipment assignment, plus shipments without a journey where relevant. |
| Dock setup | Existing location and location-type pages used to configure ship-enabled, non-exploding dock locations. |
| Journey Loading Worksheet | Existing parameterised report type with barcode, preview, print, and reprint. |

Mutations remain in shared services called through REST form actions. Assignment, loading, and dispatch transactions are not implemented in page SQL or handset code.

Keep API growth restrained:

- `/api/journeys` is the single new top-level resource, with normal list/create/read/update behaviour.
- `POST /api/journeys/{journey_id}/transitions` handles release, start loading, close, reopen, dispatch, and cancel without arbitrary status patches.
- `POST /api/journeys/{journey_id}/container-movements` handles atomic load and unload operations.
- `/api/outbound-shipments` carries journey, delivery sequence, destination, and consignment fields; `POST /api/outbound-shipments/{shipment_id}/assignments` handles whole-order and root-container planning.
- Extend the existing wave-allocation response with the order's nullable planned shipment, and extend the existing task-creation `container` object with a nullable `planned_outbound_shipment_id`. This lets the API-driven clustering scheduler pass the assignment without a new clustering-specific endpoint.
- Reuse existing container, movement, task, report, and printing endpoints. The journey loading service composes their internal services atomically rather than having the handset orchestrate several commits.
- Return optional outbound planning context on container/task responses where it helps existing clients; avoid screen-specific “what next” endpoints.
- Keep the loading operation in one shared service that validates, moves the container hierarchy, and creates shipment lines in one transaction. The handset must not orchestrate separate commits.

Use current request/response envelopes, authentication, pagination, and error conventions. Apply shipper/supervisor personas to visible and hidden pages and enforce equivalent service/API permissions. Preserve ordinary direct shipping for unassigned workflows when configuration allows it.

**7. Acceptance and regression scenarios**

The implementation and its regression suite are assessed against these scenarios:

- Preplanned orders copy their shipment plan onto every root container created by order/container clustering; unplanned orders remain unassigned.
- Late planning assigns eligible existing root containers without inferring from their allocation contents or changing task destinations.
- Loading validates journey, shipment, sequence, hierarchy, location, locks, and tasks, then moves the full hierarchy and creates shipment lines atomically.
- A failed move or shipment-line operation rolls back the complete loading scan, and retrying a completed scan is idempotent.
- Unloading removes only that root container's open shipment lines and moves the full hierarchy atomically with an auditable reason.
- Reverse delivery sequence, equal-sequence groups, strict container selection, and authorised sequence override behave as defined.
- Loading close rejects leftovers when `allow_left_offs` is false and safely detaches them for replanning when it is true.
- Journey dispatch is atomic across shipments, rejects direct shipping of journey-controlled shipments, and cannot deduct inventory twice on retry.
- Existing direct shipment workflows continue to work for shipments that are not controlled by a journey.

**8. Explicitly deferred scope**

Defer first-class consignments, route optimisation, yard and appointment management, fleet masters, multi-vehicle journeys, vehicle compartments, automatic axle/weight balancing, dangerous-goods placement, carrier booking/rating, proof of delivery, offline loading, and multi-leg transport.

Do not include marshalling in V1. The focus is directed loading. Additional ways to assign containers to shipments can be added later for installation-specific requirements.

The model deliberately leaves room for these. Future directed-staging work can introduce an appropriate dock/lane relationship and create reservations or task destinations through shared services. A future configurable loading policy can replace the fixed reverse-sequence sorter without a migration. A future consignment entity can replace the shipment's grouping reference while retaining shipment membership. None requires replacing journeys, shipments, or containers.
