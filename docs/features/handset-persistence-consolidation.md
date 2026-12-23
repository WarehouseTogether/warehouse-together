# Consolidating handset persistence into PostgreSQL

Implementation status, 25 September 2026: **receiving simplification implemented;
diagnostic-history migration deferred.** Receiving now keeps its request key only
in memory, retries briefly with that same key, and shows an error if confirmation
cannot be obtained. It does not save or resume pending receipts. The diagnostic
SQLite database and its existing token blacklist remain unchanged. No API or
database schema changes were made for this receiving change.

## Recommendation

Remove pending-receipt persistence entirely. At confirmation, submit the receipt immediately through the existing authenticated API: its stock transaction either commits or rolls back. Do not save a draft for later execution or automatically resume receiving after a restart. This follows the user's explicit scope decision.

Use the existing PostgreSQL database, shared SQLAlchemy models, and Alembic migrations for diagnostic history. Retain in-memory socket connections, running Python processes, and bounded diagnostic queues.

Let a small shared persistence service handle trace records. The handset can call it directly, using the same database configuration as the Web and Scheduler services. This follows the scheduler's existing database-access pattern. Receiving makes up to three attempts with the same idempotency key, followed by success or an error. No receipt API changes, status checks, or replacement pending-receipt table are needed. Direct database access is confined to support-state repositories rather than allowing process scripts to write inventory tables.

## Findings before the receiving change

| Concern | Current implementation | Architectural consequence |
|---|---|---|
| Pending receipt submissions | `Handset_Server/Handset/Common/Flows/receipt_request.py` saves a request key, fingerprint, and payload in SQLite before calling `/api/receipts`. One pending request is allowed per operator and API origin. | Restart-safe recovery depends on a separate file. It is correctness state, not a cache. |
| Committed receipt results | `Web/models.py::ReceiptRequests` and `Web/engine/receiving/requests.py` store a result in `wms.receipt_requests`, in the same PostgreSQL transaction as stock changes. | The essential server-side duplicate prevention already exists and should remain. |
| Session history | `Handset_Server/diagnostics.py::TraceStore` writes session summaries and ordered events to SQLite through a bounded worker queue. | Separate persistence, retention, and recovery mechanisms outside the normal model/migration system. |
| Token revocation | `Web/services/handset_support.py::detach_operator` replaces `User.handset_token` in PostgreSQL. The handset subsequently adds the former token's hash to SQLite. | Authority is duplicated across a business transaction and a later local write. |
| Inspector reads | The Web `/handset/sessions` handlers proxy history queries to the handset service. | Persisted history is unavailable through this UI when the handset service is down. |
| Backup | `warehouse_together/cli.py::create_backup` creates a PostgreSQL dump. SQLite journals live in the Compose runtime volume or local `output/`. | The standard database backup does not capture either SQLite journal. Restoring PostgreSQL can leave the journal files at a different point in time. |

At the earlier local inspection there were zero pending receipts, four recorded sessions, 536 events, and one revoked-token hash. These counts are a snapshot of this checkout, not proof that another installation has no state to migrate.

The main authentication record already rejects an ended bearer: ordinary API authentication compares it with the current user record, normal socket connections validate it through `/handset/user/self`, and `whoami` does not silently issue a replacement after an administrator ends a session. Removing a local revoked hash would therefore not normally restore API access. The socket-validation bypass option and races between connection validation and session termination still need explicit coverage before removing the extra check.

## Proposed storage and ownership

The two diagnostic table names below are proposed and have not been implemented. The other rows describe existing storage or the receiving change.

| Data | Location | Lifetime and owner |
|---|---|---|
| Unsubmitted input and current request key | Handset process memory only | Discarded when the process ends; no durable pending receipt table or queue. |
| Committed receipt response | Existing `wms.receipt_requests` | Preserve existing retry semantics; receiving engine. |
| Session summary | `engine.handset_sessions` | Bounded diagnostic history; shared handset persistence service. |
| Ordered diagnostic events | `engine.handset_session_events` | Bounded diagnostic history; shared handset persistence service. |
| Current handset credential and ended marker | Existing `public.user` | Authentication authority; existing Web authentication and recovery services. |

Use `Web/models.py`, which already defines the shared model metadata. Put persistence operations in a focused shared service module. Move pure credential/signature helpers out of the diagnostic recorder so Web authentication does not depend on a handset trace implementation. Avoid creating a general workflow engine or a replacement session-authentication system for this change.

### Immediate receiving with no pending journal — implemented

On confirmation, call the existing `/api/receipts` with a new idempotency key. Retry
connection failures, timeouts, server errors, or invalid success responses up to
three attempts in total, retaining exactly the same key and payload. Each attempt
has a ten-second timeout, with 0.25-second and 0.5-second pauses before the retries.
Show success on a valid confirmation; show an API rejection immediately, or an
error after retries are exhausted. Cancellation propagates without another attempt.

The existing endpoint commits stock changes and the completed-request result in
one PostgreSQL transaction. That code and its API contract are unchanged. A new
intentional receipt gets a new key; deduplication does not cover a later manual
submission with a different key.

The SQLite journal helpers, startup-resume calls, and special pending-receipt
exception have been removed from blind, purchase-order, delivery, and ASN receiving.
The normal error paths display failures. Follow-on inspection and purchase-order
closure only run after a confirmed success. Nothing is persisted for automatic
replay after a process or service restart.

For missing or unreadable confirmation, the error is “Receipt confirmation was
not received.” It does not assert that the server rolled back. The normal receipt
enquiries remain available; no status-check API or extra recovery screen was added.

### Diagnostic history

Store stable session IDs and an event sequence number unique within each session. Index user/update time for summaries and `(session_id, sequence)` for timeline pagination. Store typed searchable fields alongside bounded, sanitized JSON payloads; preserve the current response shape for the React inspector.

Keep the existing bounded in-memory queue and asynchronous recording semantics. Replace SQLite connections with short, batched PostgreSQL transactions. Deduplicate retried writes by session/sequence, and prevent delayed snapshots from overwriting newer session summaries. Limit connections, retry delays, and queue size so tracing cannot exhaust database capacity needed for warehouse transactions.

Diagnostic failures may lose events, but must surface recording errors, dropped counts, and sequence gaps. They must not turn into successful receipt acknowledgements or failed token revocations. A database outage will still prevent warehouse transactions; this proposal does not add offline stock processing.

Retain configurable age/event limits, initially the existing 14 days and 100,000 events. Prune in bounded batches through shared retention logic; do not touch receipt results or authentication records. Keep diagnostics out of the inventory transaction log because their volume and retention requirements differ.

Change the implementation of the existing inspector read handlers to query PostgreSQL for historical data, supplementing it with live handset state when available. When the handset is down, show persisted history with live state marked unavailable; refuse live commands. Preserve administrator checks, CSRF for controls, access auditing, and read-only replay.

Startup currently marks every nonterminal local session interrupted. With shared storage, scope this to the previous handset service instance. Record service-instance identity and last activity, and never let a Web process or an overlapping service restart mark another live instance's sessions interrupted. Persisted snapshots are evidence, not resumable Python executions or authority to execute a control command.

### Session termination and authentication

Retain the existing PostgreSQL transaction that detaches operator ownership and writes the ended-token marker. Keep the live recovery gate, uncertain-operation review, credential comparison, fresh-login token rotation, and rejection of ended markers.

Remove the persistent SQLite blacklist after verifying all production connection paths require central authentication. Do not replace it with another denylist unless testing demonstrates a requirement that the current-token model cannot satisfy. Any in-memory denial cache must be an optimization rather than an authority.

Test a token validated immediately before an end command, a lost recovery response after the transaction commits, fresh login during recovery, and stale socket reconnection. Preserve the required user-visible distinction between an ended session and a temporary authentication-service outage. The existing development bypass must not allow a production deployment to evade the central check.

## Implementation boundary

Initialize shared database support through a route-free factory following `Scheduler/minimal_app.py`; do not import `Web/app.py` into the handset or reuse a scheduler factory with scheduler-specific settings. Reuse existing configuration and model metadata, set an appropriate connection application name, and make schema creation an Alembic responsibility.

Every database worker operation must acquire and dispose its own session/app context. Do not share a Flask scoped session across asynchronous tasks or worker threads. Run blocking database work outside the handset event loop. Receiving itself continues through HTTP and needs no new direct database operations.

The alternative is an HTTP-only handset: Web would own trace ingestion. That is a reasonable future service boundary, but the necessary ingestion operation does not currently exist. It would require an additional contract, service authentication, and safe batch retries. Reusing an unrelated generic SQL/page endpoint would weaken the boundary. The direct shared-service approach is the smaller fit for today's Compose monolith and its no-API-sprawl convention.

## Remaining migration and rollback work

The receiving code change requires no schema migration. Existing receipt journal files are left in place and no longer read or written. Check any legacy entries before deleting those files. For the deferred diagnostic-history move, follow the existing expand/migrate/contract policy and linear Alembic history.

1. Add the two diagnostic tables and shared persistence code. Keep schema changes additive. No automatic table creation by handset workers and no replacement pending-receipt table.
2. During a maintenance window, stop handset writers and inventory all configured journal locations, including `WT_RECEIPT_JOURNAL`, `WT_HANDSET_TRACE_JOURNAL`, and the runtime-volume defaults. Preserve consistent SQLite backups together with the PostgreSQL pre-upgrade backup. Use SQLite-aware backup/checkpoint procedures rather than copying a live database without its WAL state.
3. Resolve any legacy pending receipts before removing their old journal. Check the original request key against the central completed-result record and reconcile actual warehouse state; do not blindly replay or discard an uncertain submission. The old actor is a hash of API origin plus user ID, so identification may require the source origin and user records. Stop on unmapped or conflicting entries. Nothing is imported into a replacement pending queue. The local journal was empty at inspection, but check again at cutover.
4. Import retained history with stable session IDs and sequence numbers, treating old live sessions as interrupted. Verify counts and payload equivalence. Reconcile legacy revoked hashes against current credential state without printing tokens; any still-valid credential that the old local store denied must be centrally invalidated before cutover.
5. Switch diagnostics to PostgreSQL as the sole runtime writer, verify inspection/end-session behaviour, and take a new central backup. Avoid ongoing dual writes. Detect missing migrations or an incomplete cutover explicitly rather than falling back to new SQLite files.
6. Remove obsolete SQLite path settings and runtime creation code. Update the existing tracing feature document, receiving recovery guide, and deployment documentation. Retain the shared runtime volume: the maintenance flag still uses it.
7. Remove archived SQLite files only after validation and the agreed rollback window. SQLite can remain in isolated tests and the temporary importer; the target is removal from application runtime persistence.

Before resumed receiving, an interrupted cutover can be retried or rolled back using the matching database/file backups. After new work has run on PostgreSQL, old SQLite files are stale: do not simply restart the old code against them. Prefer a forward fix; any rollback must include explicit state reconciliation and the project's coordinated application/database recovery procedure.

## Acceptance evidence required before release

Use isolated PostgreSQL integration tests for concurrency and migration semantics. SQLite unit tests alone cannot establish those properties.

- Cancellation/crash before submission leaves no receipt and no saved pending work. Restart does not send anything automatically.
- A confirmed success advances the receiving flow; API rejection, timeout, connection failure, and malformed response show an error and do not trigger inspection or closure.
- A lost response triggers at most three POST attempts using one key and unchanged payload, no status GET, and no persisted pending payload. An exhausted retry shows an error without asserting that stock was rolled back.
- Restart never resubmits receiving work. Concurrent double confirmation is blocked while the call is active.
- Preserve existing server tests for atomic stock/result commits, same-key deduplication, payload conflicts, and intentional separate submissions.
- History pagination and replay survive restart and remain available when the handset service is offline. Stale history never authorizes a live control.
- Duplicate/out-of-order trace batches, queue overflow, database outage/recovery, redaction, bounded retention, and service-instance restart handling.
- End-session/reconnect races, fresh-login races, repeated commands, lost responses, central rejection after restart, and denied non-admin inspection/control.
- History-import reruns, legacy-receipt reconciliation conflicts, migration interruption, PostgreSQL backup/restore of receipt results and history together, and absence of newly created SQLite files during runtime smoke tests.

Receiving verification covers bounded same-key retries, immediate API rejection, malformed responses, cancellation, no persisted journal, restart behaviour, and inspection/closure only after success. Existing handset control tests also remain relevant. PostgreSQL history migration and its release acceptance checks remain deferred.

## Source references

- [Architecture overview](../getting-started/architecture.md)
- [Current handset diagnostics and recovery design](handset-session-control-and-tracing.md)
- [Receipt submission helper](../../Handset_Server/Handset/Common/Flows/receipt_request.py)
- [Atomic receipt-result persistence](../../Web/engine/receiving/requests.py)
- [Diagnostic store](../../Handset_Server/diagnostics.py)
- [Handset authentication and connections](../../Handset_Server/handset_server.py)
- [Shared operator recovery](../../Web/services/handset_support.py)
- [Existing handset API](../../Web/api/handset.py)
- [Scheduler database initialization](../../Scheduler/minimal_app.py)
- [Migration policy](../operations/migration-policy.md)
- [Backup and rollback](../operations/backup-and-rollback.md)
