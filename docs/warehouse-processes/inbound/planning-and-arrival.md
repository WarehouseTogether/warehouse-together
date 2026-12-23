# Plan inbound work and hand over arrival

The receiving supervisor prepares expected documents and receiving capacity before operators record stock. Use [Receiving](receiving/README.md) to choose PO, shipment, ASN, or blind receipt according to what is known about the delivery.

## Prepare expected work

1. Confirm the client/owner, products, quantities, UOMs, and required traceability information.
2. Create the PO and its lines, or prepare the inbound shipment and shipment lines. Use [Shipment Receipts](receiving/shipment-receipts.md) for optional PO-line links and [ASN Receipts](receiving/asn-receipts.md) for pre-advised container requirements.
3. In **Goods In Diary → Receiving Slots**, maintain the active slots used by the site's schedule.
4. Use **Goods In Diary → Inbound Schedule** to review planned arrivals. The scheduled shipment form captures reference, client, type, status, planned start/end, receiving slot, and indicative quantity. Schedule the appropriate existing shipment or create the scheduled shipment through the configured schedule controls.
5. Review overlapping work and agree staffing/space. Indicative quantity and a time slot do not replace the detailed expected shipment lines or guarantee capacity enforcement.

## At arrival

Compare the delivery reference and physical documents with the expected PO/shipment. Review schedule state and record arrival/receiving progress through the installed scheduling controls where used. Give the receiver the correct receipt process, reference, expected containers, receiving location, and discrepancy contact.

A diary entry or arrival status does not create inventory. Operators must complete the appropriate receipt process. Do not receive against both the PO and shipment for the same physical units.

## Complete and follow up

Review [receipt records and follow-up](receiving/receipts-and-follow-up.md), remaining expected quantities, and the receiving area's physical stock. Close documents only when no further receipt is expected under the site's policy. Hand recorded containers to [putaway](../putaway/README.md); give partial, rejected, or unexpected arrivals to the supervisor using [exception handling](../exceptions.md).

Retain references for unresolved discrepancies and agree whether the balance will arrive later or the source document should be amended/closed. Scheduling completion and quantity reconciliation are separate checks.
