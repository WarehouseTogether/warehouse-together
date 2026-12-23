# Warehouse operations

Start with [warehouse setup](../user-guide/warehouse-setup.md), then follow the [worked receiving-to-dispatch example](reference-journey.md). These guides describe the source configuration; menu visibility, prompts, locations, and lifecycle rules can differ by installation. A missing page or handset process should be checked with the administrator before substituting another process.

## Process map

| Stage | Responsible role | Completion and next handoff |
| --- | --- | --- |
| [Plan and receive](inbound/README.md) | Receiver | Receipt exists and quantities agree; stock is ready for putaway. |
| [Put away](putaway/README.md) | Warehouse operator | Stock and container are at the confirmed storage location. |
| [Replenish](replenishment/README.md) | Replenishment operator | Task is complete and stock is available at the pickface. |
| [Manage orders and waves](outbound/README.md) | Supervisor | Eligible stock is allocated, pick work is created, and the wave is released. |
| [Pick](outbound/picking.md) | Picker | Picked containers are staged; shortages are resolved or explicitly accepted. |
| [Pack](outbound/packing.md) | Packer | Completed cartons contain the confirmed stock and are ready for shipment assignment. |
| [Load and dispatch](outbound/loading-and-dispatch.md) | Shipper | Actual departing stock is issued and shipment quantities are confirmed. |
| [Receive returns](returns/README.md) | Receiver and supervisor | Receipt is recorded; configured inspections record answers, outcomes and confirmed moves. |
| [Inspect stock](inspections.md) | Inspector | Applicable questions/actions are saved and the inspection is finished. |
| [Control and reconcile inventory](inventory/README.md) | Inventory controller | Counts, adjustments, locks, and suspense are reviewed with an audit trail. |

Roles here identify operational responsibility; they do not certify the installation's access controls. Confirm permissions during setup.

## Supervise the shift

Use [shift review and handover](../user-guide/daily-checks.md) to follow work from arrival to dispatch. Refer to [warehouse terms](../user-guide/warehouse-terms.md) for unfamiliar names.

**Move Tasks → Open Work** lists every open task with who has it and how long it has been going. From there, give work to someone, return it to the queue or change its priority.

A **Shift Manager** can run orders, waves, counts, stock control and staff planning. They cannot change warehouse setup, users or page designs.

## When work stops

Use [exception handling](exceptions.md) to identify the responsible person, recovery action, and completion check. Use [integration handoffs](../user-guide/integrations.md) for discrepancies between the WMS and an external system, and [service troubleshooting](../operations/troubleshooting.md) for infrastructure problems.

A receipt creates stock. Putaway, replenishment, picking, and packing move it. Allocation reserves stock. Shipping issues it out of the warehouse. Do not count reservations as additional stock or treat a packing/loading confirmation as a shipment confirmation.
