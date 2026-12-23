# API conventions

Warehouse Together's public application API is rooted at `/api`.

See [integration contracts and compatibility](integration-api.md) for document ingestion, stock commands, scoped credentials, durable event replay and migration.

## Resources

- Resource names are plural and use kebab-case.
- Collection routes do not have a trailing slash.
- Collections use `GET` and `POST`.
- Detail routes use `GET`, `PATCH`, and, where deletion is supported, `DELETE`.
- `PUT` is reserved for complete replacement. Partial updates use `PATCH`.
- Business transitions such as claiming, shipping, allocating, and moving remain explicit `POST` commands.

## Collection queries

- Filters: `filter[field]=value`
- Pagination: `page[number]=1&page[size]=50`
- Sorting: `sort=field,-other_field`
- Related data: `include=lines,product`

Collection responses use `data` and `meta.page`, including `number`, `size`, `total`, and `total_pages`.

Append-oriented integration feeds use explicit cursor pagination instead. Events return `meta.next_cursor` and `meta.has_more`; allocation queue/result reads return `meta.next_after_id` and `meta.has_more`. A cursor is bound to the original filter and authorization scope; restart when either changes. Offset pagination of live stock is not a point-in-time reconciliation snapshot.

Before adding a specialised read route, extend the relevant collection filters or detail `include` values. For example, inventory by product and location is requested through:

```text
GET /api/inventory?filter[product_id]=SKU-1&filter[location_id]=A-01-01
```

## Errors and status codes

Errors use a stable envelope:

```json
{
  "code": 422,
  "status": "Unprocessable Entity",
  "message": "Validation failed",
  "errors": {
    "quantity": "Must be greater than zero"
  }
}
```

- `400`: malformed request
- `401`/`403`: authentication or authorisation failure
- `404`: resource not found
- `409`: uniqueness or resource-state conflict
- `422`: request validation failure
- `201`: resource created
- `204`: successful deletion with no response body

Internal exception and database details must not be returned to callers.
