# Handset session control and diagnostic replay

Original design investigation, 12 September 2026. Implementation status updated 22 September 2026. Scope is handset sessions. Ending all of a user's desktop/web sessions is a separate authentication action.

The [25 September persistence consolidation plan](handset-persistence-consolidation.md) has implemented receipt-journal removal: receiving retries briefly with an in-memory idempotency key, then shows success or an error. It no longer saves pending receipts or replays them after restart. Moving diagnostic history to PostgreSQL and removing the local token blacklist are deferred.

## Implemented foundation (22 September 2026)

The frontend now includes **Administration → Handheld Sessions** (`#/admin/handset-sessions`). An administrator can search recent sessions, observe the current prompt without opening an operator socket, select timeline events to reconstruct earlier screens and submissions, inspect code errors/stack traces and HTTP activity, enable detailed logging for 15 minutes, reset to the menu, or end a handset session.

Recording includes independent session/run/action IDs, ordered events, script content hashes and settings fingerprints, prompt source locations, accepted inputs, rejected stale responses, reconnects, process boundaries, caught exceptions, and Python logging. Browser render acknowledgements are intentionally omitted to keep the timeline focused on useful events. Selected historical screens are read-only; they have no socket or business-action handlers. This is a reconstruction, not a video or a record of unsubmitted typing. HTTP successes are labelled acknowledgements, not independent proof of a warehouse commit; each HTTP attempt carries a distinct `X-Request-Id` for correlation with existing inventory auditing. Detailed mode records bounded, sanitized JSON request/response data and DEBUG messages. Process authors can use `client.debug(message, task_id=..., ...)` for selected values; arbitrary local variables are never scraped.

The shipped handset scripts and helpers use `Handset_Server.diagnostic_http.handset_session` for HTTP calls. It records requests and checks the recovery gate before starting another operation. Custom processes should use this factory too. Reset closes the input/launch gate, stops at the next prompt or HTTP boundary, waits for a request already underway, and then releases operator ownership through a shared service. Cancellation cleanup cannot start new HTTP mutations after this gate closes. Equipment/container links and committed inventory/details remain. Unfinished tasks with equipment/container associations become ASSIGNED so existing claim paths can reclaim them; other unfinished tasks return to RELEASED. The service verifies that the exact command is still waiting safely before changing assignments, checks current admin authority and the operator's current sign-in, locks affected records, and commits detachment together. Completed task attribution is retained.

Unknown mutating-request outcomes stop automatic recovery. The inspector shows request IDs and requires an explicit recorded review of the actual transaction outcomes before retrying recovery. This acknowledgement does not itself reconcile inventory or retry an operation. The receipt API retains its central committed-result records for idempotency; handset pending-receipt journals have been removed. End-session atomically replaces the old API bearer with an unusable revoked marker, records its fingerprint at the handset service, and sends the operator to sign-in. WhoAmI and logout preserve the requirement for a fresh sign-in instead of silently minting another bearer; a fresh login already rotates the handset token. This does not disable the user account or invalidate every desktop session.

Storage remains a bounded SQLite diagnostic journal. `WT_HANDSET_TRACE_JOURNAL` overrides its path; otherwise the persistent runtime volume is used when `WT_MAINTENANCE_FILE` is configured, or `output/handset-traces.sqlite3` during local development. Defaults are 14 days and 100,000 events (`WT_HANDSET_TRACE_DAYS`, `WT_HANDSET_TRACE_MAX_EVENTS`); pruning runs periodically, so a small write-batch overage is possible. Event payloads and the writer queue are bounded. Disk failures and dropped events are surfaced in the inspector, and sequence gaps are visible. History survives service restarts; former live sessions become interrupted, not resumable Python executions. The list searches the latest 1,000 session summaries and returns at most 100; event pages contain 250 records, with up to 2,500 held in the frontend.

The existing `/handset` API family supplies the admin interface. Browser access requires an active administrator and session-control writes require CSRF. Web/handset service messages use short-lived, purpose-bound signatures with the existing shared `SECRET_KEY`; the frontend never receives operator bearer tokens. `HANDSET_INTERNAL_URL` selects the trusted server address (Compose configures `http://handset:8081`; local default is loopback). Trace access is audited in web logs; live-session access and control actions also appear in the timeline. Credentials and sensitive input values are masked before journaling. Both handset layouts indicate that session activity is recorded.

Deployment requires updating/restarting the web and handset services and rebuilding the frontend. No warehouse database migration is required. Restart the handset service during a suitable operational window because existing Python workflows live in that process.

Not implemented in this foundation: interactive pause/step/breakpoint execution, unrestricted variable inspection, frontend draft history/offline buffers, captured screenshots, incident pinning/export, or the shared two-stage movement and full physical-load recovery proposed below. In particular, resetting a process does not infer an unrecorded physical pickup or supply a missing staging workflow for an already-completed picking task. Those remain warehouse-flow improvements rather than capabilities of the diagnostic recorder. The remaining sections preserve the broader design and acceptance scenarios for subsequent work.

## Agreed reset behaviour

Updated following the user's clarification: reset ends the handset process and discards unsubmitted local input. It preserves committed warehouse work and removes the old operator association so another operator can scan the equipment/tote and continue. Preserving an arbitrary Python coroutine or an unsubmitted count draft is not a requirement.

- Location counts: discard unsubmitted count lines on reset; clear/release the old operator's unfinished count assignment as appropriate.
- Picking and bulk picking: preserve completed quantities, inventory, tote/container links, equipment/work associations, and remaining work. Remove the operator association. Recovery should be driven by database state through shared warehouse operations, rather than per-process saved Python state.
- Receiving: retry the current submission briefly with the same in-memory idempotency key, then show an error if confirmation is unavailable. Do not persist or automatically resume pending receipts after restart. Central receipt-result records continue to prevent duplicates for the same key.
- Loading: preserve each committed container load. Reset must not close loading, unload stock, or dispatch the journey.

This supersedes the earlier proposal to make “keep the live session paused” the default reset action. Temporary access suspension could still be a separate feature, but it is not necessary to implement the requested reset semantics.

## Stock on equipment: findings and missing pieces

The code contains a partial equipment-as-container convention:

- [Inventory](../../Web/models.py#L731) stores a location and optional container ID. There is no direct task ID or intended final destination on an inventory row.
- [Equipment.is_empty](../../Web/models.py#L1029) checks inventory rows whose `container_id` equals the equipment ID. This is evidence of the intended convention, not proof every movement workflow populates it. The equipment must also be represented by a valid container to satisfy the inventory foreign key.
- [Containers](../../Web/models.py#L898) support nesting, but an equipment contents check must deliberately include relevant child containers. The current `is_empty` check covers direct rows only.
- [Equipment logoff](../../Web/api/equipment.py#L294) clears the current user and login timestamps. It does not itself unload stock.
- [Drop Equipment](../../Handset_Server/Handset/Processes/Utilities/drop_equipment.py#L62) calls the equipment metadata PATCH to change its location. The [PATCH implementation](../../Web/api/equipment.py#L211) does not explicitly move inventory or complete a movement. No claim is made here about additional triggers in a running database.

The standard [Move Loose Stock](../../Handset_Server/Handset/Processes/Move/Move_Loose_Stock.py#L511) and [Move LP](../../Handset_Server/Handset/Processes/Move/move_lp.py#L660) scripts inspected perform their warehouse move after destination confirmation. They do not implement a separate committed pickup onto equipment. If an operator physically lifts stock before confirming the destination, the process can still leave the database showing the source location until that final submission.

Therefore there are two different recovery cases:

1. **Pickup was committed onto equipment.** The load should remain attached to that equipment after reset. A replacement operator scans it, sees its contents, and completes drop-off using current database state, even with no task.
2. **Stock was physically lifted but pickup was never recorded.** Reset cannot infer the physical move. The admin/replacement operator must confirm where the stock actually is. Generic recovery requires an explicit pickup transaction to remove this ambiguity going forward.

## Proposed shared movement behaviour

A shared two-stage movement operation would commit pickup and drop-off separately:

| Stage | Persisted warehouse fact |
|---|---|
| Before pickup | Stock/container is at source location A. |
| Pickup confirmed | Stock/container is associated with equipment E; quantity, identity, and traceability are preserved. |
| User reset | E has no current operator; its load remains associated and discoverable. |
| Replacement scans E | The system reads its actual load and any outstanding movement context. |
| Drop-off confirmed | Stock/container is placed at destination B and removed from E's load. |

A task should be optional. Physical load state must be discoverable without joining through a task. If the original intended destination needs to survive reset, persist it in shared movement/work metadata linked to the load; inventory's current location cannot also represent a future intended location. If no destination was fixed, the replacement operator can select and scan a valid destination under the normal rules.

Centralize pickup/drop-off, load discovery, operator reassignment, and operation idempotency in the existing warehouse engine structure. Handset processes call those operations and reconstruct their prompts from the database. The shared operations must preserve inventory identity, allocations, nested containers, quantities, and confirmed movement history. They should not serialize arbitrary process locals.

This is a proposed extension. No new tables, movement operations, or APIs have been implemented in this investigation.

## Picking durability and handover

[Bulk picking](../../Handset_Server/Handset/Processes/Picking/bulk_picking.py#L394) already submits each confirmed pick group through `task-details/complete-batch`, then reloads the work. It also [searches for existing work by equipment](../../Handset_Server/Handset/Processes/Picking/bulk_picking.py#L323). The foundation is persisted business progress, so this is primarily a shared recovery/lifecycle improvement rather than durable Python execution.

Current cancellation cleanup can clear `equipment_id`, and container picking/trolley release paths can clear `container_id` too. Those links are precisely what scanning the equipment or tote needs for continuation. Reset should not reuse those broad “release back to pool” paths unchanged.

Handover must clear stale operator ownership consistently on equipment and relevant work records while retaining equipment/container associations and completed details. The existing task release operation changes status to RELEASED; simply calling it with fewer clear fields is not automatically sufficient because resume queries and claim rules depend on status too. Implement the operator-detach/reclaim policy centrally and validate those rules together.

Recovery must also find a loaded trolley awaiting staging after all pick lines have completed. “No open pick lines” must not be interpreted as “equipment is empty” or “all physical work is finished.” Discover loads independently of open task queries and expose any remaining drop-off step.

## Admin reset interaction

The normal confirmation can be short: “Reset this handset process and log the user off equipment E? Unsubmitted input will be lost. Committed stock and picking/loading progress will remain.” Display the actual affected equipment and work references.

Ask an additional question only when physical disposition is unresolved, for example: “Equipment E carries a load. Leave it on E for another operator, or confirm a completed drop-off at a scanned location?” Updating a location must invoke a validated warehouse movement, not just change an equipment metadata field. Do not suggest that clicking reset physically moves any stock.

Before executing reset, close the input/launch gate, let an already-started business operation reach a known outcome or record it as uncertain, and revalidate the affected records. Avoid starting subsequent mutations after the gate closes. The command should be idempotent and show partial failures explicitly. Existing `finally` cleanup is not a reliable generic reset policy; bulk picking in particular needs to respect the new shared detach-and-preserve behaviour rather than clearing recovery links.

Authentication remains a separate scope decision: resetting a handset, requiring fresh sign-in, and disabling the account are different actions. A socket disconnect alone does not prevent reconnect, and [WhoAmI](../../Web/api/session.py#L76) can return the current handset token to an authenticated browser. Admin recovery must retain explicit admin authority if the operator's credentials are revoked, and preserve original transaction attribution.

## Diagnostic recording and visual replay

Use an append-only event timeline as the foundation, with a visual player for recorded handset states. Reuse the handset presentation components in a read-only renderer that has no live socket, API submissions, or active workflow controls. Replaying an incident must never execute its warehouse actions.

Record complementary evidence from both sides:

| Source | Events and context |
|---|---|
| Engine | Logical session/run ID; connection generation; process installation and script/settings version; titles and full prompt metadata; issued prompt IDs; accepted/rejected response values; alerts; exceptions with stack traces; process start/end; reconnect, expiry, suspension, and recovery actions. |
| Frontend | Displayed prompt ID; button/keyboard submission; draft input changes; layout mode; viewport/zoom/scroll/focus; build version; JavaScript errors and unhandled promise rejections. |
| Business operation | Unique operation/request ID; linked run and prompt/action; endpoint/method; sanitized business payload; duration; response status and relevant result IDs; outcome classified as started, confirmed, rejected, or unknown. |

Server recording alone cannot show text typed but never submitted, a client crash, or prove that an emitted screen was actually rendered. For the user's requested typing history, capture changes inside the handset's own controls, including paste/scanner edits and corrections. Batch/coalesce drafts for ordinary recording and label its fidelity; a more detailed support mode can retain each field-change event. Do not implement a system-wide keylogger.

Use sequence numbers plus timestamps to order events and detect gaps. The browser should keep a bounded local buffer, upload in batches, and retry with deduplication after a temporary disconnection. Identify when evidence was not uploaded or was dropped. Neither a browser crash nor a server crash can guarantee delivery of the final buffered event.

Reconstruct each screen from its recorded header, prompt/options/labels, layout, field values and recorded UI version. This makes step-by-step playback and searching practical. It is a reconstruction, not pixel-perfect evidence of what the user saw. Preserve frontend build/render-schema versions and script hashes so later code changes do not silently alter the interpretation.

For layout bugs, add optional handset-only visual snapshots or a targeted diagnostic recording mode. Screenshots complement the event timeline; they do not establish whether an API transaction committed, and ordinary app snapshots cannot promise to capture the physical scanner, OS keyboard, or other applications. Show whether a frame is reconstructed or captured.

## Link replay to existing auditing

[Web/audit.py](../../Web/audit.py#L90) already reads `X-Request-Id` and places it in inventory audit context. Propagate a unique ID per HTTP operation and record its relationship to the run and prompt/action. Keep the idempotency key concept separate: it identifies a business submission across safe retries, whereas attempt/request IDs identify individual calls. Do not reuse one HTTP request ID for the entire session.

Existing structured service logs can hold correlated diagnostics, but they currently do not provide this complete event stream. Prompt recording belongs in `ClientManager`, process boundaries in `ProcessManager`, frontend evidence in the socket/UI layer, and operation correlation in shared API helpers plus direct-call sites as they migrate. Exception capture must include errors that the process manager converts to user alerts, not just unhandled task crashes.

Persist the timeline in bounded, indexed storage. Use configurable age/size retention, preserve marked incidents longer, and expose trace-writer failures and dropped-event counts without freezing ordinary handset input. Exact durability rules for business submissions continue to belong to transaction/idempotency handling rather than a best-effort screen recorder.

Record operational scan values needed for diagnosis. Mask credentials, auth headers, cookies, password fields, and explicitly sensitive fields before either local buffering or upload. Limit trace viewing/export to authorized support/admin roles and audit that access. Operators should have a clear recording indicator. Default to recording only the handset workspace.

## Suggested delivery order

1. **Trace foundation and session inspector:** stable run IDs, prompt/response/error recording, basic visual playback, and incident marking.
2. **Shared operator detach and work recovery:** retain equipment/container links and committed progress; find loads independently of tasks; make bulk and container picking resume from persisted state.
3. **Admin reset:** discard unsubmitted input, finish/reconcile in-flight operations, remove operator associations, and expose only relevant physical-load questions.
4. **Shared two-stage movement:** where required, record pickup onto equipment and later drop-off with optional task linkage and persisted destination context.
5. **Richer diagnostics:** client draft history, UI versioning, optional captured frames, and incident export.

Reuse existing warehouse engine operations and HTTP endpoints where they can express the required semantics. This design discussion does not add or edit APIs.

## Acceptance scenarios

Reset with an unsubmitted count, a partly picked tote, a fully picked but unstaged trolley, loose stock on equipment without a task, and a nested loaded container. A different operator must be able to scan the same equipment and continue from persisted facts with no duplicate picking or movement. Confirm that reset removes the old operator from all relevant ownership checks while retaining recovery links. Include task-free movement and unknown intended destination cases.

Test reset during a committed-but-unacknowledged receipt or movement, failed cleanup, repeated/concurrent admin commands, and immediate reconnect. Verify that an unrecorded physical pickup is presented as unresolved rather than silently inferred.

For traces, test frontend/backend crashes, offline buffering, duplicate uploads, missing events, masking, historical UI versions, both handset layouts, and replay without live mutations. Distinguish “typed”, “submitted”, “accepted”, and “committed”.
