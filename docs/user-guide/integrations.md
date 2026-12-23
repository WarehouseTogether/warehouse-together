# Integration handoffs and reconciliation

This guide is for the implementer and the person responsible for external order/inventory systems. The application exposes generic APIs, but an end-to-end connector and its operational support must be configured and tested for each site. Use the deployed API schema for exact fields and supported actions, together with [API conventions](../components/api-conventions.md).

## Agree ownership before connecting

| Information | Agreement to record |
| --- | --- |
| Clients, owners, products, barcodes, UOMs | Which system creates/updates each record, identifier mapping, and dependency/load order. |
| POs, inbound shipments, and returns | Source reference, expected quantities, owner, amendments, and closure responsibility. |
| Customer orders | Stable order/line references, client/owner, base quantity, ship-by date, and the stage after which amendments require warehouse review. |
| Warehouse results | Which receipt, shipment, shortage, and adjustment results must be sent back, and how acceptance is recorded. |
| Carrier execution | Who books transport, produces shipping documents, supplies tracking, and owns failed bookings. |
| Financial records | Where credits, refunds, stock valuation, and accounting adjustments are performed. |

Keep an example payload and field mapping for each agreed message. Document UOM conversion explicitly and preserve owner/lot information where required. Never infer cross-system identity from customer names alone.

## Run an order round trip

1. Load and validate required master data before creating the order and lines.
2. Submit the external order through the site's connector using the deployed API contract. Record external and WMS IDs and the response.
3. Verify the order, line quantities, client/owner, and ship-by date in **Orders → All Orders** before waving.
4. Let the warehouse complete allocation, picking, packing, and shipping using the normal controls.
5. Read the actual shipped quantities and accepted shortages. Produce the agreed confirmation; do not report planned or packed quantities as shipped.
6. Store the external acknowledgement and compare order/line totals on both sides. Resolve partial shipments and shorts under the agreed policy.

For inbound, perform the equivalent round trip from expected document to receipt result. Report the actual received quantity and receipt reference; distinguish a second delivery from a replay of the first message.

## Retries and failed messages

The connector must retain message identity, attempts, responses, and reconciliation state in its own agreed support mechanism. Supported commands now offer durable request replay, and `/api/events` provides committed outcomes with cursor replay. See the [integration contract](../components/integration-api.md) for exact coverage. Generic API conventions do not promise universal idempotency or an installed webhook/dead-letter service.

After a timeout on a stock-changing request, read back the relevant business document and transactions before replaying. If the outcome cannot be uniquely established, hold the message for investigation. In particular, do not assume replaying a receive request is safe simply because the earlier response was lost.

Handle validation errors by correcting data, access errors by correcting credentials/permissions, and state conflicts by rereading current state. Avoid automatic retries that bypass business validation. Reconcile in base units by document, line, owner, and relevant traceability, with an agreed cutoff for in-flight operations.

### Incremental task completion

For `POST /api/task-details/<id>/complete`, send `expected_actual_quantity` with the task detail's previously recorded `actual_quantity`. `actual_qty` is the additional quantity being confirmed. An omitted expectation means zero, so existing callers can still submit the first scan.

For example, confirm the first two units with `actual_qty: "2"` and `expected_actual_quantity: "0"`. To confirm another two units after refreshing the task, send `actual_qty: "2"` and `expected_actual_quantity: "2"`. Replaying the first request while the task is partial returns HTTP 409 without moving more stock. Completed tasks retain their existing completion response behavior.

Keep the original expectation when retrying a request after a lost response. On HTTP 409, inspect the updated task and reconcile the physical action; do not simply replace the expectation and replay the old movement. The bundled Container Picking and Single Step Replenishment processes send this field automatically.

## Acceptance and routine support

Prove one full order and one receipt round trip, plus a partial quantity, accepted shortage, duplicate message, lost response, invalid reference, and amendment after processing starts. Verify credentials have the required scope and an operator can find failed messages using business references.

At handover, compare expected messages, accepted messages, failed messages, and outstanding acknowledgements. Assign an integration owner and escalation route. A WMS shipment marked shipped and an external confirmation still pending are separate facts; track both until reconciled.

For receipt submissions, follow the specific [receipt retry contract](../components/receipt-retries.md). A retry must retain the original submission key; a new key represents new work.
