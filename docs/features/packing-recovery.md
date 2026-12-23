# Atomic carton close and recovery

Implemented in source, 27 September 2026.

Packing remains staged until the operator closes the carton (or the configured mixed-tote automatic close runs). The existing container creation API accepts an optional `close_carton` payload containing source tote, destination, allocation quantities, and measured weight/UOM. It creates the container, moves every requested allocation through the existing stock service, and records the close result in one PostgreSQL transaction. A later movement failure rolls back the entire close, including the container. Open picking tasks, blocked stock, invalid destinations and stock that has already left the source cannot be packed through this operation.

The container ID is the replay identity. Identical concurrent/repeated closes return the original closed carton. Changed contents under the same ID are rejected. Closed cartons retain their source tote, immutable close request, movement results, order references and close timestamp. The existing container listing supports `filter[packed_from_container_id]`, allowing another workstation to find closed cartons even when the source tote is empty. This is not a new API route.

Before sending the close, the bench retains its request in browser local storage. Refreshing the same bench restores the pending carton and Retry Carton. A response lost after commit is resolved by repeating the same request; no second stock operation occurs. A definite validation rejection unlocks staging. Uncommitted scans before close are still browser staging, not a durable shared packing session. After browser storage is cleared, rescan the source tote to find committed carton IDs; physically reconcile uncommitted staged goods before starting again.

Carton IDs remain visible in the bench's Closed cartons list and completion screen. Label rendering/queueing is separate from stock commitment: failure shows the closed carton ID and keeps retry available. Retry uses that carton and does not move stock again. Previously closed cartons can have their label queued again from the list. A lost print-queue response may have queued a job: check the queue before reprinting. This does not guarantee physical printer delivery or add a carrier-booking integration. The existing unsupported packing-slip auto-print path is not completed by this change.

## Deployment

Apply revision `20260927_120001` before restarting Web and serving the rebuilt GUI. It adds nullable `packed_from_container_id` and `packing_close` columns and a source-tote index to containers. Existing containers are unchanged and are not backfilled with inferred packing history. Table alteration/index creation takes database locks; use the normal backup/maintenance procedure and a bounded lock timeout. The migration is transactional and can be retried after interruption. Downgrade is permitted only before close history exists; otherwise use the verified backup rollback procedure.

The new behaviour applies to cartons closed through the updated bench. It does not automatically reconcile cartons partially created by the earlier multi-request implementation.

## Verification

Targeted PostgreSQL tests use disposable schemas and cover atomic rollback on a later movement failure, replay after session loss, conflicting requests, stock already packed elsewhere, concurrent identical closes, existing-ID rejection and upgrade/downgrade history protection. API tests cover authentication, packer/supervisor/admin access and rejection of invalid quantities. Packing interface tests cover browser remount recovery, lost responses, source-tote history, printing failure/retry, split remainders, multiple inventory pages, scanned carton IDs and mixed-tote packing.
