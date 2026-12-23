# Receipt submissions and retries

This reference is for integration and support staff. Operators should follow [receipt confirmation and errors](../warehouse-processes/inbound/receiving/traceability-and-quantity.md#receipt-confirmation-and-errors).

The current handset retries connection failures, timeouts, server errors and unreadable confirmations up to three attempts in total, using the same `Idempotency-Key` and payload. Each attempt has a ten-second timeout with short pauses. A definite API rejection is not retried.

Integration clients must generate and retain one key per intended submission and reuse it after an uncertain response. Keys accept 1–128 letters, digits, dots, underscores, colons or hyphens. A missing or invalid key returns 422; reusing a key with different parsed request data returns 409. Keys are scoped to the authenticated user or API key identity. Successful replies retain status 201 and the original `data` list.

Receipt results and stock changes commit together. Concurrent requests with the same key are serialized by PostgreSQL. Retain result records for as long as clients may retry; there is no automatic expiry.

The handset does not check status in the background or keep a pending receipt after attempts end. Restarting the handset server or reopening a process does not replay submissions. The former SQLite receipt journal and `WT_RECEIPT_JOURNAL` setting are no longer used. A new receipt receives a new key, so inspect saved receipts before starting again after an uncertain result.
