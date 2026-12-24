# API conventions

Warehouse Together's application API starts at `/api`. This page describes the rules that apply across it. For a first working example, start with the [API quick start](api-quick-start.md). For documents, stock commands and events, see the [integration API](integration-api.md).

## Find the routes

An administrator can browse the API in two pages:

| Page | Contents |
| --- | --- |
| **Admin → Integration → API Schema (WMS)** | Warehouse resources and commands. Use these for integrations. |
| **Admin → Integration → API Schema (Engine)** | Contracts used by the application's own screens and administration. |

The same descriptions are available as OpenAPI JSON at `/api/openapi.json` and `/api/openapi-engine.json`. Both need a signed-in browser session. An API key does not open them.

## Authentication

| Method | Used by | How it is sent |
| --- | --- | --- |
| API key | Connected systems and the print worker | `X-API-Key` header |
| Browser session | The web application | Session cookie. Requests that change data also need the `X-CSRFToken` header. |
| Handset token | Handset scripts | `X-Handset-Token` header |

Connected systems should use an API key. See [integration credentials](integration-api.md#integration-credentials) for capabilities and limits.

## Resources

- Resource names are plural and use hyphens, such as `inbound-orders`.
- Collection routes have no trailing slash.
- `GET` reads a collection or one record. `POST` creates a record or runs a command.
- `PATCH` changes only the fields you send. `DELETE` is available only where a record can be removed.
- Business steps such as claiming, shipping, allocating and moving are `POST` commands with their own route.

A single record is returned in `data`. Some wave commands use an older shape, described in the [wave and allocation API](../features/wave-allocation.md).

## Collection queries

| Purpose | Form | Example |
| --- | --- | --- |
| Filter | `filter[field]=value` | `filter[product_id]=SKU-1` |
| Page | `page[number]`, `page[size]` | `page[number]=2&page[size]=100` |
| Sort | `sort=field,-other_field` | `sort=-creation_date` |
| Related data | `include=name,name` | `include=product,lot` |

Encode the square brackets in a URL. `page[number]` starts at 1. `page[size]` is 50 unless you set it, with a maximum of 500. A minus sign sorts from highest to lowest.

```text
GET /api/inventory?filter[product_id]=SKU-1&filter[location_id]=A-01-01
```

Collections return `data` and `meta.page`:

```json
{
  "data": [],
  "meta": {"page": {"number": 1, "size": 50, "total": 0, "total_pages": 0}}
}
```

Each route has its own list of filters and sort fields. Look them up in the API schema. Some collections ignore a sort field they do not know, and others return an error, so check the order of the rows rather than assuming it.

### Feeds that use a cursor

Lists that only grow use a cursor instead of page numbers.

| Route | Continue with | More to read |
| --- | --- | --- |
| `GET /api/events` | `meta.next_cursor`, sent as `cursor` | `meta.has_more` |
| `GET /api/allocations` and `/api/allocations/queue` | `meta.next_after_id`, sent as `after_id` | `meta.has_more` |

Keep the same filters and the same key for a cursor. If you change either, start again from the beginning.

Page numbers over live stock are not a picture of one moment, because stock moves between reads. Use an [inventory snapshot](integration-api.md#reconciliation-snapshots) to compare totals.

## Quantities, dates and identifiers

- Quantities are whole numbers of the product's base unit. Convert cases and pallets before you call.
- Send dates as `YYYY-MM-DD` and times in ISO 8601 with an offset, such as `2030-03-04T08:00:00+00:00`.
- Document dates such as `ship_by_date` and `expected_arrival_date` accept a date on its own. It is saved as midnight UTC.
- Document IDs are text and come from you. Encode an ID that contains a slash or a space when you put it in a URL.

## Errors and status codes

Errors use one shape:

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

`message` is for a person to read. `errors` is present when the server can name the fields. Some entries hold a list of messages, and schema errors can be nested under `json` or `query`, so do not depend on one depth. Make decisions on the status code.

| Status | Meaning |
| --- | --- |
| `200` | The request succeeded |
| `201` | A record was created |
| `202` | The request was accepted for processing |
| `204` | The record was deleted. There is no body. |
| `207` | Some items in a best-effort batch failed. Read each result. |
| `400` | The request was refused. Production routes also use it for validation errors. |
| `401` | No valid credential was sent |
| `403` | The credential is valid but not allowed to do this |
| `404` | The record was not found |
| `409` | The request conflicts with an existing record or its current state |
| `422` | The data failed validation |
| `500` | The server failed. For a write, treat the outcome as unknown. |

The older `/api/printing` routes, used by the print worker, return `{"error": "..."}` instead.

## Repeat and guard a request

Two mechanisms protect you from doing work twice:

- **`Idempotency-Key`** on supported commands returns the original answer when you repeat a request. See [safe command retries](integration-api.md#safe-command-retries).
- **Expected state** fields, such as `expected_status`, `expected_version` and `expected_priority`, refuse a change when the record is no longer what you last read. A mismatch returns `409`. Read the record again before you decide what to do.

## For developers adding routes

Before you add a specialised read route, extend the filters or `include` values of the collection. Keep internal exception and database details out of error messages. Every registered API blueprint must be classified as public or internal, or the application refuses to start.
