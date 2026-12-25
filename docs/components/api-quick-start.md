# API quick start

This guide takes an integrator from no access to a working round trip. You create an API key, read stock, send a purchase order, an advance shipping notice (ASN) and a sales order, then read what the warehouse did. Run it against a test system first, because every write is real.

The host `https://wms.example.com`, the key `YOUR_API_KEY` and all product, client, owner and order IDs below are examples. Replace them with your own.

## Before you start

You need:

- an administrator account, or an administrator who can create a key for you
- `curl`, or another HTTP client
- at least one active client, owner and product in Warehouse Together
- a supplier set up for the client, if you want to name one on the purchase order

The examples use:

| Record | Example ID |
| --- | --- |
| Client | `CLIENT-1` |
| Owner of the stock | `OWNER-1` |
| Supplier of `CLIENT-1` | `SUPPLIER-1` |
| Product, base unit `EA` | `SKU-1` |

See [master data](../user-guide/master-data.md) to set these up. Quantities in the API are always whole base units. If your system sends cases, convert them before you call.

## 1. Create an API key

1. Sign in as an administrator and open **Admin → Integration → API Keys**.
2. Choose **New**.
3. Enter a **Key Name** of 3 to 100 characters. Use the name of the connecting system. It must be unique, and it appears against the changes the key makes.
4. Under **Capabilities**, tick only what the connection needs. For this guide tick `inventory:read`, `products:read`, `receiving:read`, `receiving:write`, `orders:read`, `orders:write`, `shipping:read` and `events:read`.
5. Leave **Client IDs** and **Owner IDs** blank. A key limited to clients or owners can only read, so it cannot run this guide.
6. Set an **Expiry** if the key should stop working on a date.
7. Choose **Create Key**. The key is shown once. Copy it into your secret store, tick **I have stored this key** and close the dialog.

> If you leave every capability unticked, the key has full access. Always tick at least one.

The key cannot be shown again. If it is lost, create a new one, then use **Deactivate** or **Delete** on the old one. The full list of capabilities is in [integration credentials](integration-api.md#integration-credentials).

## 2. Make the first call

Send the key in the `X-API-Key` header on every request. Keep it in an environment variable so it does not end up in scripts.

```bash
export WMS=https://wms.example.com
export WMS_KEY=YOUR_API_KEY

curl -sS -G "$WMS/api/products" \
  -H "X-API-Key: $WMS_KEY" \
  --data-urlencode "filter[code]=SKU-1"
```

A successful list has the rows in `data` and the page details in `meta.page`. This example shows some of the product fields:

```json
{
  "data": [
    {"id": "SKU-1", "client_id": "CLIENT-1", "description": "Blue widget", "base_uom_code": "EA", "active": true}
  ],
  "meta": {"page": {"number": 1, "size": 50, "total": 1, "total_pages": 1}}
}
```

| Result | Meaning |
| --- | --- |
| `200` | The key works. An empty `data` list means no product matched. |
| `401` | The key is missing, wrong, inactive or expired. |
| `403` with "API key requires products:read" | The key works but does not have that capability. |

## 3. Read stock

```bash
curl -sS -G "$WMS/api/inventory" \
  -H "X-API-Key: $WMS_KEY" \
  --data-urlencode "filter[product_id]=SKU-1" \
  --data-urlencode "filter[owner_id]=OWNER-1" \
  --data-urlencode "page[size]=100"
```

Each row is one layer of stock: one product, owner, location, container, lot, expiry date, condition and receipt. One product can have many rows, so add them up. The quantity fields are:

| Field | Meaning |
| --- | --- |
| `quantity` | Units physically recorded in the layer |
| `allocated_quantity` | Units reserved for orders or other work |
| `held_quantity` | Units held after a short pick until they are counted |
| `unallocated_quantity` | Units left after reservations and holds |

`unallocated_quantity` is not a promise that the units can be sold. Blocked conditions, expiry dates and location locks can still stop them being used.

Read every page. Increase `page[number]` until it reaches `meta.page.total_pages`. The largest `page[size]` is 500. Stock can move between two page reads, so use an [inventory snapshot](integration-api.md#reconciliation-snapshots) when the totals must agree at one moment.

## 4. Send a purchase order

A purchase order tells the warehouse what you expect to receive. You supply the order ID and the line IDs, so you can match them later.

```bash
curl -sS -X POST "$WMS/api/inbound-orders" \
  -H "X-API-Key: $WMS_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "id": "PO-1001",
    "type": "PURCHASE_ORDER",
    "owner_id": "OWNER-1",
    "supplier": "SUPPLIER-1",
    "expected_arrival_date": "2030-03-04",
    "lines": [
      {"id": "PO-1001-1", "product_id": "SKU-1", "expected_quantity": 120}
    ]
  }'
```

| Field | Rule |
| --- | --- |
| `id` | Required and unique |
| `owner_id` | Required. The client comes from the owner. |
| `supplier` | Optional. If you send it, it must be the ID of an active supplier of that client. |
| `lines[].id` | Required and unique across all inbound orders |
| `lines[].product_id` | Required. The product must belong to the same client. |
| `lines[].expected_quantity` | Required, a whole number of 1 or more |

A `201` status means the order and its lines were saved together. Read the document back to see all of it:

```bash
curl -sS "$WMS/api/inbound-orders/PO-1001" -H "X-API-Key: $WMS_KEY"
```

Each line in that answer has a `received_quantity`, which is `0` until the warehouse books something in.

This route does not use `Idempotency-Key`. If you lose the answer, read `/api/inbound-orders/PO-1001` before you send it again. Sending an ID that already exists returns `422` with "Inbound order or line conflicts with an existing record".

## 5. Send an ASN

An ASN describes a delivery that is on its way: which lines, and which containers they are in. The API calls it an inbound shipment. Set `type` to `ASN` so it appears in the ASN screens.

```bash
curl -sS -X POST "$WMS/api/inbound-shipments" \
  -H "X-API-Key: $WMS_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: asn-ASN-5001" \
  -d '{
    "id": "ASN-5001",
    "reference": "ASN-5001",
    "type": "ASN",
    "client_id": "CLIENT-1",
    "planned_start_at": "2030-03-04T08:00:00+00:00",
    "planned_end_at": "2030-03-04T09:00:00+00:00",
    "lines": [
      {
        "id": "ASN-5001-1",
        "inbound_order_line_id": "PO-1001-1",
        "product_id": "SKU-1",
        "owner_id": "OWNER-1",
        "expected_quantity": 80,
        "container_number": "PALLET-0001"
      },
      {
        "id": "ASN-5001-2",
        "inbound_order_line_id": "PO-1001-1",
        "product_id": "SKU-1",
        "owner_id": "OWNER-1",
        "expected_quantity": 40,
        "container_number": "PALLET-0002"
      }
    ]
  }'
```

The two pallets add up to the 120 on the purchase order line. If the total is more than is left on the line, the whole request fails with `409` and "Quantity exceeds remaining inbound order line quantity".

- A new shipment always has status `OPEN`. Leave `status` out.
- A shipment can hold up to 500 lines when you create it.
- `container_number` is saved in capitals.
- A line can carry `expected_attributes`: `expiry_date`, `lot_code`, `attributes` (lot attributes, which need a `lot_code`) and `serial_numbers` (a list).

Read progress at `/api/inbound-shipments/ASN-5001`. Each line shows `expected_quantity`, `received_quantity` and `remaining_quantity`.

## 6. Send a sales order

```bash
curl -sS -X POST "$WMS/api/orders" \
  -H "X-API-Key: $WMS_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: order-SO-9001" \
  -d '{
    "id": "SO-9001",
    "client_id": "CLIENT-1",
    "customer": "Example Shop",
    "customer_reference": "WEB-77",
    "ship_by_date": "2030-03-06",
    "delivery_name": "Example Shop",
    "delivery_address_1": "1 Example Street",
    "delivery_city": "Exampletown",
    "delivery_postcode": "EX1 1EX",
    "delivery_country": "GB",
    "lines": [
      {"id": "SO-9001-1", "product_id": "SKU-1", "owner_id": "OWNER-1", "ordered_quantity": 10}
    ]
  }'
```

The answer is `201` with the whole order in `data`. Its `status` is `NEW` and its lines are in `orderlines`. The order now waits for allocation. Sending it does not reserve stock by itself.

- `client_id` can be left out only when there is exactly one active client. `owner_id` on a line follows the same rule for owners.
- `delivery_country` is a two-letter country code.
- Line `id` is optional, but send it so that you can match shipped lines.
- An order can hold up to 500 lines when you create it.

To change or cancel an order later, see [documents and master data](integration-api.md#documents-and-master-data).

## 7. Read what happened

### Poll the event feed

```bash
curl -sS -G "$WMS/api/events" \
  -H "X-API-Key: $WMS_KEY" \
  --data-urlencode "limit=100"
```

```json
{
  "data": [
    {
      "id": "48211",
      "cursor": "OTEwMDQ6NDgyMTE",
      "type": "orders.insert",
      "resource": "orders",
      "resource_id": "SO-9001",
      "schema_version": 1,
      "occurred_at": "2030-03-01T09:15:22+00:00",
      "client_id": "CLIENT-1",
      "owner_id": null,
      "payload": {
        "operation": "insert",
        "data": {
          "id": "SO-9001",
          "alias": null,
          "client_id": "CLIENT-1",
          "status": "NEW",
          "customer": "Example Shop",
          "ship_by_date": "2030-03-06T00:00:00+00:00"
        }
      }
    }
  ],
  "meta": {"next_cursor": "OTEwMDQ6NDgyMTE", "has_more": false, "schema_version": 1}
}
```

1. Start without a cursor.
2. Process every row in `data`. Skip an `id` you have already handled.
3. Save `meta.next_cursor`, but only after the page is processed.
4. Send it as `cursor` on the next call. Call again at once while `meta.has_more` is `true`. Otherwise wait and poll again.

Treat the cursor as an opaque value. Add `filter[resource]=receipts`, for example, to read one kind of event. If you change a filter, start again without a cursor. The [event list](integration-api.md#warehouse-events) shows every resource.

### Confirm the results

| Question | Call |
| --- | --- |
| How much of the purchase order arrived? | `GET /api/inbound-orders/PO-1001`, then `received_quantity` on each line |
| How much of the ASN arrived? | `GET /api/inbound-shipments/ASN-5001`, then `received_quantity` on each line |
| What was shipped for the order? | `GET /api/outbound-shipments` with `filter[order_id]=SO-9001` |

An order was shipped only when its outbound shipment has a `shipped_at` time. Add up the `quantity` on the shipment lines for your `orderline_id`. Do not report allocated, picked or packed quantities as shipped. In this example the numbers agree when 80 + 40 = 120 units were received and 10 were shipped, which leaves 110 in stock.

## Handle errors

Errors share one shape:

```json
{
  "code": 409,
  "status": "Conflict",
  "message": "Order ID already exists; use Idempotency-Key to retry creation"
}
```

Validation errors also have an `errors` object that names the fields.

| Status | What to do |
| --- | --- |
| `400`, `422` | Correct the data. The same request will fail again. |
| `401` | Check the key, and whether it is active and in date. |
| `403` | Ask an administrator for the missing capability. |
| `404` | Check the ID. |
| `409` | Read the current record, then decide. Someone else may have changed it. |
| `500`, timeout or lost connection | The outcome is unknown. Follow the retry rules below. |

## Retry safely

Send an `Idempotency-Key` header on sales orders and ASNs, as shown above. Use one key for each piece of work, up to 128 letters, digits, dots, colons, underscores or hyphens.

- **Same key, same content:** you get the original answer again. The `Idempotency-Replayed` header is `true`, and no second order is created.
- **Same key, different content:** you get `409`. Nothing changes.
- **A request that failed:** the key is not used up. Correct the data and send it again with the same key.

Wait longer between each attempt, and stop after a set number. Put the message aside for a person when it still fails. Purchase orders do not support the key, so read the order back first. Receipts always need the key: see [receipt submissions and retries](receipt-retries.md).

## Problems and what to do

| Problem | Likely cause |
| --- | --- |
| `403` "This operation is not available to client/owner-restricted keys" | The key has client or owner IDs. Use a key without them for writes. |
| "owner_id is required" | The purchase order has no `owner_id`. |
| "Supplier … not found for client …" | The supplier ID does not exist for the client of that owner. |
| The ASN saved but is missing from the ASN page | `type` is not `ASN`. |
| A filter seems to be ignored | The brackets were not encoded. Use `--data-urlencode` as shown. |
| No events yet | The feed waits for older transactions to finish. Poll again. |

## Next steps

- Browse every route in **Admin → Integration → API Schema (WMS)**. The page needs a signed-in browser session.
- Read [API conventions](api-conventions.md) for paging, sorting and dates.
- Read the [integration API](integration-api.md) for the other documents and commands.
- Agree who owns each message with [integration handoffs](../user-guide/integrations.md).
