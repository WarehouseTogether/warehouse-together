# Receipt submissions and retries

This reference is for integration and support staff. Operators should follow [receipt confirmation and errors](../warehouse-processes/inbound/receiving/traceability-and-quantity.md#receipt-confirmation-and-errors).

A receipt adds stock. If the answer to a receipt is lost, sending it again as new work would add the stock twice. The `Idempotency-Key` header prevents that.

## Submit a receipt

`POST /api/receipts` needs `receiving:write` and always needs an `Idempotency-Key`. The host and IDs below are examples. `WMS_KEY` holds your API key, as in the [API quick start](api-quick-start.md).

```bash
curl -sS -X POST "https://wms.example.com/api/receipts" \
  -H "X-API-Key: $WMS_KEY" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: receipt-PO-1001-1-drop-1" \
  -d '{
    "receipt_type": "PO",
    "inbound_order_line_id": "PO-1001-1",
    "product_id": "SKU-1",
    "owner_id": "OWNER-1",
    "quantity": 80,
    "location": "GOODS-IN",
    "container": "PALLET-0001"
  }'
```

| Field | Use |
| --- | --- |
| `location` | Required. Where the stock is put. |
| `product_id`, `quantity` | Required, except for an ASN container |
| `receipt_type` | `PO`, `SHIPMENT`, `ASN` or `BLIND` |
| `inbound_order_line_id`, `shipment_line_id` | The expected line that this receipt answers |
| `container` | The container that holds the stock. Required for `ASN`. |
| `lot`, `expiry_date`, `serial_numbers` | Traceability that the product asks for |
| `condition_code` | The stock condition |

For an `ASN` receipt, send `container` and `location`, and put any changes for each line in `lines` with its `shipment_line_id`. Serial numbers also go on each line.

A success is `201`, with the saved receipts in the `data` list. The receipt and the stock are saved together, so you never get one without the other.

## Choose the key

- Create one key for each receipt you intend to make, and save it before you send the request.
- Use 1 to 128 letters, digits, dots, underscores, colons or hyphens.
- A second delivery against the same line is new work and needs a new key.
- Keys belong to the user or API key that sent them. The same text sent with another API key is a different request.
- Keys do not expire.

## What each answer means

| Answer | Meaning | What to do |
| --- | --- | --- |
| `201` | The receipt is saved. A repeat with the same key and data returns the same `data`. | Mark the message as done. |
| Timeout, lost connection, `500` or an unreadable answer | The outcome is unknown | Send the same request again with the same key. |
| `409` "Receipt request conflict" | The key was already used for different data | Find the first receipt. Do not simply change the key. |
| `409` "Receipt conflict" | A record conflicts, or the stock is being changed by someone else | Read the detail in `errors.receipt`. If it says to retry, use the same key. |
| `422` | The key is missing or invalid, or the data was refused | Correct it. A refused request does not use up the key. |

If two requests with the same key arrive together, the second waits for the first and then returns the same result.

### Worked example

A connector sends 80 units with key `receipt-PO-1001-1-drop-1` and loses the answer.

1. It sends the same request with the same key and gets `201`. The line shows 80 received, not 160.
2. The next day 40 more units arrive. The connector uses the new key `receipt-PO-1001-1-drop-2`. The line shows 120 received.

## What the handset does

The handset receiving processes create a key for each submission. If the connection fails, the request times out, the server returns an error or the answer cannot be read, the handset sends the same request again, up to three attempts in total. Each attempt can take ten seconds. A clear refusal is not retried.

The handset does not keep a pending receipt after the attempts end. Closing and reopening the process, or restarting the handset server, does not send it again. A new receipt gets a new key, so check the saved receipts before you start again after an uncertain result.

## Check an uncertain receipt

1. Read `GET /api/receipts` filtered by product or owner, or `GET /api/inbound-orders/{id}` and compare `received_quantity`.
2. Compare the total with what is physically in the location.
3. If the receipt is there, do not submit it again. If it is missing, submit it once with the original key.

If the stock is wrong after an uncertain receipt, correct it with a [stock adjustment](../warehouse-processes/inventory/adjustments.md) and a reason, not with a second receipt.

## Related guides

- [API quick start](api-quick-start.md)
- [Safe command retries](integration-api.md#safe-command-retries)
- [Integration handoffs and reconciliation](../user-guide/integrations.md)
