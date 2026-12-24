# Integration handoffs and reconciliation

This guide is for the person who sets up a connection between Warehouse Together and another system, and for the person who checks each day that the two agree. The other system might be an ERP, a shop, a carrier system or a finance system.

Warehouse Together provides a general API and an event feed. It does not include a ready-made connector for a named system, webhooks or a store for failed messages. Your connector must do that work, and someone must support it. Developers should start with the [API quick start](../components/api-quick-start.md).

If you only need to load records from a spreadsheet, use [import and export](import-and-export.md) instead.

## Agree ownership before connecting

Decide which system is in charge of each kind of information. Write it down. Most integration faults come from two systems changing the same record.

| Information | Agreement to record |
| --- | --- |
| Clients, owners, suppliers, products, barcodes and units | Which system creates and updates each record, how IDs match, and the order to load them |
| Purchase orders, deliveries and returns | Source reference, expected quantities, owner, changes, and who closes the document |
| Customer orders | Stable order and line references, client and owner, base quantity, ship-by date, and when a change needs a call to the warehouse |
| Warehouse results | Which receipts, shipments, shortages and adjustments go back, and how the other system confirms them |
| Carrier work | Who books transport, produces documents, supplies tracking numbers and deals with failed bookings |
| Finance records | Where credits, refunds, stock value and accounting adjustments are made |

Keep an example message and a field list for each one. Then settle these details:

- **Identifiers.** Use IDs that never change. Do not match records on a customer or product name.
- **Units.** The API uses whole base units. If the other system sends 5 cases of 12, the connector sends 60.
- **Owner, lot and expiry.** Decide which products need them and which system supplies them.
- **Stock figures.** Decide whether the other system wants all stock, or only stock in good condition that is not reserved.

## Set up access

1. Ask an administrator to create one key for each connected system under **Admin → Integration → API Keys**. Follow [create an API key](../components/api-quick-start.md#1-create-an-api-key).
2. Tick only the capabilities that system needs. A key with nothing ticked has full access.
3. Keep the key in the connector's secret store, not in a script or a message.
4. Record who owns the key and when it expires.
5. Test in a separate system before you connect the live one.

| The system | Typical capabilities |
| --- | --- |
| Sends orders and reads shipments | `orders:read`, `orders:write`, `shipping:read`, `events:read` |
| Sends purchase orders and reads receipts | `receiving:read`, `receiving:write`, `events:read` |
| Maintains products | `products:read`, `products:write` |
| Compares stock | `inventory:read`, `inventory:write` (needed to create a snapshot) |

The **Last Used** column on the API Keys page shows whether a system is still calling.

## Run an order round trip

1. Load the client, owner and products first. An order for an unknown product is refused.
2. Send the order through the connector. Record the ID from both systems and the answer.
3. Find the order in **Pick → Orders → Orders**. Check the lines, quantities, client, owner and ship-by date before anyone adds it to a wave.
4. Let the warehouse allocate, pick, pack and ship it in the normal way.
5. Read the shipped quantities and any accepted shortage. Send the agreed confirmation. Do not report planned, picked or packed quantities as shipped.
6. Save the other system's confirmation. Compare the order and line totals on both sides.

### Worked example

Order `SO-9001` asks for 10 of `SKU-1`. These numbers are examples.

| Step | Warehouse Together | Other system |
| --- | --- | --- |
| Order sent | 10 ordered | 10 open |
| First shipment leaves | 6 shipped | Confirmation for 6, 4 still open |
| Second shipment leaves | 3 more shipped, 9 in total | Confirmation for 3, 1 still open |
| The last unit cannot be found and the shortage is accepted | Agreed quantity is now 9 | 1 closed as short |

At the end, 9 shipped plus 1 short equals the 10 ordered. A confirmation carries the quantity on that shipment, not the running total. Agree this with the other system, because mixing the two is a common cause of double counting.

## Run a receipt round trip

1. Send the purchase order, and an ASN if you have one.
2. Check it in the inbound pages.
3. Let the warehouse receive the goods.
4. Read the received quantity on each line and the receipt references.
5. Send the result. Use the receipt reference to tell a second delivery from a repeat of the first message.

For example, a purchase order for 120 arrives as 80 and then 40. The other system should get two receipts that add up to 120. If it gets 80 twice, it processed the first message twice.

## Handle changes and cancellations

| Request | What happens |
| --- | --- |
| Change a new order | Accepted while the order is `NEW` and nothing has been allocated, waved or shipped |
| Change the delivery details later | Accepted until the order goes on a shipment |
| Change lines after work has started | Refused. Call the warehouse. |
| Cancel an order | Accepted until its stock is picked. Reservations are released. |
| Cancel an order after picking | Refused. The warehouse must put the stock back first. |
| Hold an order | Accepted until it is shipped or cancelled |

A refusal has status `409` and says why. Send it to a person who can call the warehouse. Do not retry it automatically. The exact rules are in the [integration API](../components/integration-api.md#documents-and-master-data).

## Retries and failed messages

The connector must keep, for each message, its identity, content, attempts, answers and state. Someone must be able to find a message by order or purchase order number.

| Outcome | Action |
| --- | --- |
| Accepted | Store the answer and mark the message done |
| Refused because of the data (`400` or `422`) | Correct the data or the mapping, then send it again |
| Refused because of access (`401` or `403`) | Ask an administrator to check the key |
| Refused because of the state (`409`) | Read the current record and decide |
| No answer, or a server error | The outcome is unknown. Use the rules below. |

When the outcome is unknown:

1. If the command supports an `Idempotency-Key`, send the same message again with the same key.
2. If it does not, read the document first. Send the message again only if the document is not there.
3. If you still cannot tell, hold the message for a person to investigate.

Never create a new key just to get past an error. A new key means new work. The [list of commands that can be repeated](../components/integration-api.md#safe-command-retries) shows which method each one uses. Receipts have their own [retry rules](../components/receipt-retries.md).

## Reconcile every day

1. **Compare messages.** Count what was expected, accepted, failed and still waiting for a confirmation. Every expected message must be in one of those groups.
2. **Compare documents.** For yesterday's shipments and receipts, compare quantities by document and line.
3. **Compare stock.** Create an [inventory snapshot](../components/integration-api.md#reconciliation-snapshots) at an agreed time, and compare totals by product and owner. Include lot and condition if the other system holds them.
4. **Explain each difference** before you correct anything. Look for work in progress at the cut-off, an unsent adjustment, or a unit mistake such as 5 instead of 60.
5. **Correct it once**, in the system that owns the record.

A difference that is a multiple of a case size is usually a unit fault. A difference equal to one receipt is usually a missed or repeated message.

A shipment that has left and a confirmation that has not been accepted are two separate facts. Track both until they agree.

## Test before you go live

Prove each of these with real screens and real stock in a test system:

- one full order and one full receipt
- a part shipment and a part receipt
- an accepted shortage
- the same message sent twice
- a lost answer, by stopping the connector after it sends
- an unknown product or owner
- a change and a cancellation, before and after picking starts
- an expired key
- the connector stopped for an hour, then started again

Then check that an operator can find a failed message using the business reference. At handover, name the owner of the integration, the person to call, and the time of the daily check.

## Problems and what to do

| Problem | Check |
| --- | --- |
| Nothing is arriving | **Last Used** on the API key, then its status and expiry |
| Orders are refused | The product, owner and client exist, are active and belong together |
| Orders arrive but are not picked | The order is on hold, short of stock or not in a wave |
| Shipments are missing in the other system | The saved event cursor, then the connector's failed messages |
| Quantities are doubled | Whether the connector created a new key when it retried |
| Stock differs only during the day | The two systems were read at different times. Compare at the cut-off. |

## Related guides

- [API quick start](../components/api-quick-start.md)
- [Integration API](../components/integration-api.md)
- [Import and export](import-and-export.md)
- [Order management](../warehouse-processes/outbound/order-management.md)
- [Monitoring](admin/monitoring.md)
- [Go-live checklist](../operations/go-live-checklist.md)
