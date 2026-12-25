# Kits and work orders

For step-by-step instructions, see the [kits and work orders guide](../warehouse-processes/kitting.md).

Kitting turns component stock into finished stock. A **bill of materials (BOM)** is the recipe. A **work order** says how many to make, for which owner and at which location. Recording a **completion** removes the components and adds the finished stock in one step.

This page covers the rules and the API. For the screens step by step, see [kitting](../warehouse-processes/kitting.md) in the warehouse guides.

## Who does what

| Work | Page | Built-in groups that see the page |
| --- | --- | --- |
| Create, release and retire recipes | **Manufacturing → Bills of Materials** | Superuser |
| Create work orders and record completions | **Manufacturing → Work Orders** | Shift Manager, Stock Control, Superuser |

Administrators see every page. The API checks permission separately from the page: recipes need the configurator or supervisor permission, and work orders need the inventory controller or supervisor permission. An API key needs `production:read` and `production:write`.

## Operator workflow

1. In **Manufacturing → Bills of Materials**, choose **Create BOM**. Enter the code, finished product and output quantity. Add the components in base units, then choose **Release BOM** in **BOM Details**.
2. In **Manufacturing → Work Orders**, choose **Create Work Order**. Select the released BOM, stock owner, kitting location and quantity. Choose **Release Work Order** in **Details**.
3. Move the components to the kitting location with the normal move processes. **Component Requirements** shows what is required, consumed, remaining, staged and short.
4. Choose **Record Completion** and enter the quantity that was really made. Add a finished lot, an expiry date or an output container when needed. You can record several part completions.
5. Check **Completion History → Stock Transactions**. Then move the finished stock away with the normal move processes.

## Worked example

A `REPAIR-KIT` is made from 2 `LEVER` and 1 `PATCH`. A work order asks for 10 kits. These numbers are examples.

| Step | `LEVER` at the kitting location | `PATCH` at the kitting location | `REPAIR-KIT` made | Work order |
| --- | --- | --- | --- | --- |
| Components staged | 20 | 10 | 0 | `RELEASED` |
| 6 kits recorded | 8 | 4 | 6 | `IN_PROGRESS` |
| 4 kits recorded | 0 | 0 | 10 | `COMPLETED` |

If only 6 can be made, close the order short with a reason. The 8 levers and 4 patches stay at the kitting location until someone moves them.

## Statuses

| BOM status | Meaning |
| --- | --- |
| `DRAFT` | Can be edited. Cannot be used on a work order. |
| `RELEASED` | Fixed, and can be used. To change it, choose **Create New Revision**. |
| `RETIRED` | Cannot be used for new work. Released orders that already use it can finish. |

| Work order status | Meaning | Can change to |
| --- | --- | --- |
| `DRAFT` | Being prepared | `RELEASED`, `CANCELLED` |
| `RELEASED` | Ready to make. Recipe, owner, location and quantity are fixed. | `IN_PROGRESS`, `COMPLETED`, `CANCELLED` |
| `IN_PROGRESS` | Some made | `COMPLETED`, `CLOSED_SHORT` |
| `COMPLETED` | The full quantity is made | None |
| `CANCELLED` | Stopped before anything was made | None |
| `CLOSED_SHORT` | Stopped with less than the full quantity | None |

Cancelling and closing short both need a reason.

## Stock rules

- **Whole units.** Every quantity is a positive whole number of base units. The component quantity must work out exactly. If a recipe makes 10 from 5 of a component, you can record 2 or 4, but not 3.
- **No overproduction.** You cannot record more than the work order has left. There is no scrap quantity.
- **Which components can be used.** They must belong to the work order's owner and be at its location. Reserved stock, blocked conditions, expired stock, packed containers and stock without its required lot details are left out.
- **Which are used first.** The earliest expiry date goes first, then the oldest stock.
- **Finished stock** has condition `GOOD` and an internal receipt of type `PRODUCTION`. It is not a supplier receipt and does not start a goods-in inspection.
- **Expiry.** The finished expiry date is the earliest date among the components used, unless you enter an earlier one. If a component expires, the finished product must track expiry too. The product's minimum-life rule still applies.
- **All or nothing.** The component stock, finished stock, history and order progress are saved together. If one part fails, nothing changes.
- **Not reserved.** Components at the kitting location are a shared pool. A work order does not reserve them. Set up your allocation rules so that customer orders do not take stock from there.
- **One client.** All products in a recipe belong to the same client. A product cannot contain itself, directly or through another recipe.
- **Location locks.** A lock on the kitting location stops the completion.

## Integration examples

The pages use the same API. One record is returned in `data`, and lists return `data` and `meta.page`. IDs and quantities below are examples. Send `X-API-Key` as described in the [API quick start](../components/api-quick-start.md).

Create a recipe:

```http
POST /api/boms
Content-Type: application/json

{
  "code": "REPAIR-KIT",
  "product_id": "REPAIR-KIT",
  "output_quantity": 1,
  "instructions": "Pack two levers with one patch pack.",
  "lines": [
    {"product_id": "LEVER", "quantity": 2},
    {"product_id": "PATCH", "quantity": 1}
  ]
}
```

Release it with the `id` and `version` from the answer:

```http
PATCH /api/boms/1
Content-Type: application/json

{"expected_version": 1, "status": "RELEASED"}
```

Create and release a work order in one request. Leave out `release` to create a draft:

```http
POST /api/work-orders
Content-Type: application/json

{
  "id": "WO-1001",
  "bom_id": 1,
  "owner_id": "OWNER-1",
  "location_id": "KIT-01",
  "quantity": 10,
  "external_source": "ERP",
  "external_reference": "1001",
  "release": true
}
```

Read `GET /api/work-orders/WO-1001` for its version, progress and component needs. Stage the components, then record a completion:

```http
POST /api/work-orders/WO-1001/completions
Content-Type: application/json

{"request_id": "WO-1001-run-1", "expected_version": 1, "quantity": 6}
```

This uses 12 `LEVER` and 6 `PATCH` and makes 6 `REPAIR-KIT`. The answer has the completion, the finished receipt and stock, the remaining quantity, the status and the new version. Use the new version and a new `request_id` for the next completion.

### Optional completion fields

| Field | Use |
| --- | --- |
| `expiry_date` | Finished expiry date, as `YYYY-MM-DD` |
| `output_container_id` | An existing container at the kitting location |
| `lot` | `{"lot_code": "BATCH-1001", "attributes": {}}` |
| `lot_code`, `lot_attributes` | The same details as separate fields. Do not mix them with `lot`. |
| `serial_numbers` | One serial number for each finished unit, when the product records serials on receipt |
| `component_serials` | Serial numbers used, by component, such as `{"LEVER": ["S1", "S2"]}` |

The screen has fields for the finished lot code and expiry date only. If a product needs serial numbers or extra lot attributes, record the completion through the API. A lot that already has the required attributes can be chosen on the screen.

### Edit, copy and list

- Send `expected_version` with each edit. An old version returns `409`.
- To delete a component line, put the version in the address: `DELETE /api/boms/1/lines/LEVER?expected_version=2`.
- To make a new revision, send `POST /api/boms` with `{"copy_from_id": 1}`. A BOM code always makes the same product.
- Send `external_source` and `external_reference` together, or leave both out.
- To cancel or close an order, send `status` as `CANCELLED` or `CLOSED_SHORT` with a `reason`. You cannot set progress. It comes from the completions.

| List | Filters |
| --- | --- |
| `GET /api/boms` | `filter[status]`, `filter[product_id]`, `filter[client_id]`, `filter[code]` |
| `GET /api/work-orders` | `filter[status]`, `filter[owner_id]`, `filter[product_id]`, `filter[external_reference]` |
| `GET /api/work-orders/{id}/completions` | None. Add `/{completion_id}` to read one with its stock transactions. |

### Errors and retries

| Status | Meaning |
| --- | --- |
| `400` | The data is not valid. Production routes use `400` where most others use `422`. |
| `404` | The record does not exist |
| `409` | Out of date version, not enough components, or an ID used again with different data |

After a timeout, send the same request again with the same data:

- **Work order:** the same `id` and details return the existing order.
- **Completion:** the same `request_id` and the same content, including the original `expected_version`, return the saved result. No more stock is made.

A repeat returns `201`, like the first request. The screen creates a new submission reference each time it opens. After an uncertain result, look at **Completion History** before you enter the completion again.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| "Quantity requires fractional base units" | Choose a quantity that uses whole components |
| "This record changed; refresh and try again" | Reload the work order, check its progress, then record what is left |
| "Release the work order before recording production" | Release the draft, or check whether the order is closed |
| Component Requirements shows a shortage, but stock is there | Check the owner, condition, expiry date, reservations and whether the stock is in a packed container |
| "Base unit changed" | The product's base unit no longer matches the recipe. Create a new revision. |

## Limits

- A completion cannot be edited, deleted or reversed. Correct a mistake with stock adjustments and a reason.
- Work orders do not create tasks to pick the components.
- A kit that is only a sales bundle is not expanded into its components on a customer order.
- Making a component through its own work order is a separate step. One work order does not start another.
- By-products and production cost are not recorded.
- The link between a component serial number and a finished serial number is not recorded.

## Related guides

- [Kitting](../warehouse-processes/kitting.md)
- [Stock adjustments](../warehouse-processes/inventory/adjustments.md)
- [Serial numbers](../warehouse-processes/inventory/serial-numbers.md)
- [Integration API](../components/integration-api.md)
