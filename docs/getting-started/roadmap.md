# Roadmap and process coverage

Warehouse Together is in active development. Documentation describes the current source configuration; release availability and site acceptance must be checked separately.

## Documented process coverage

- [Inbound](../warehouse-processes/inbound/README.md): PO, shipment/ASN, and blind receipts.
- [Putaway](../warehouse-processes/putaway/README.md): container/loose moves and directed rules.
- [Replenishment](../warehouse-processes/replenishment/README.md): min/max and dynamic generation, single-step execution.
- [Outbound](../warehouse-processes/outbound/README.md): orders, waves/allocation, container/bulk picking, Packing Bench, standalone shipments, and journey loading/dispatch in current source.
- [Inventory](../warehouse-processes/inventory/README.md): movement, counts, adjustments, suspense, location locks and stock conditions.
- [Returns](../warehouse-processes/returns/README.md): authorisation, receiving, and configurable inspection questions, outcomes and movement actions.

## Remaining implementation boundaries

Stock supports one [condition per inventory line](../warehouse-processes/inventory/stock-conditions.md), with fulfilment blocking and explicit inspection actions. Multiple independent holds, disposal/financial disposition, equipment inspection subjects, carrier booking, external-system connectors, and site-specific exception controls need explicit implementation scope. Directed loading excludes route optimisation, proof of delivery, and offline loading. Replenishment is single-step.

Use the [reference journey](../warehouse-processes/reference-journey.md) to establish operational acceptance.

## Development philosophy

Provide capable warehouse systems that small businesses can configure and maintain. Prefer reusable workflows and consistent application behaviour over scenario-specific APIs.
