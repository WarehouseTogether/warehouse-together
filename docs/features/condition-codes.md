# Condition-code implementation

Implemented in source, 26 September 2026. The database migrations were deployed to the configured local `wms` database on 26 September 2026 after a verified backup. See the [operator guide](../warehouse-processes/inventory/stock-conditions.md) for setup and use, and the [schema design](condition-code-schema-proposal.md) for the rationale.

The condition pages were subsequently published to the same database. **Stock → Inventory → Stock Conditions** summarizes each code and links to its filtered inventory; **Configuration → Condition Codes** provides creation and editing. The inventory drilldown opens the existing condition-change operation in a modal and retains the selected condition when the modal closes. Inventory by Product, Inventory by Location and Inventory Transactions also expose conditions. Publication used the existing versioned page operations and lookup endpoint, with previous versions backed up; no new APIs were introduced.

The schema adds `wms.condition_codes` with four fields (`code`, `description`, `allocatable`, `active`) and a required `inventory.condition_code` reference, defaulting to `GOOD`. Seeds are `GOOD` and `DAMAGED`. Count results and shipment lines also receive nullable condition snapshots; historical snapshots remain unknown. Receipt and inspection JSON snapshots carry condition without separate tables.

The shared inventory service changes a whole line or splits an unallocated portion atomically, preserving traceability, stock age and movement timestamps. Existing transaction-log snapshots record both sides of a split, the actor, reason and request. A stable request key serializes retries and replays the original result, even after the stock row has been removed. Reusing it with changed input is rejected. Different conditions cannot merge.

The existing database triggers and stored functions are the only audit writers. `inventory_update_log` compares the old and new condition itself and records `CONDITION_CHANGE` whenever they differ, including for direct SQL updates without application metadata. It writes one entry per updated row. A partial application change produces two linked entries (one update and one insert); retrying the request produces no further entries. Direct SQL still records the database account and full snapshots, but a human identity or business reason must be supplied by the caller to appear in the log. Applications provide this context and group quantity splits; they do not insert duplicate audit rows.

Allocation and replenishment supply exclude blocked stock; stock operations recheck eligibility under lock for existing pick/pack work and shipping. Whole-line blocking retains reservations; partial changes cannot overlap reservations or open allocation-backed work. Internal moves remain possible. Inactive codes prevent new assignments without changing eligibility of existing stock. Database guards protect code identity, fulfilment behaviour and the active default on both migrations and fresh installations.

## Existing interfaces

No new endpoint is introduced. The existing inventory PATCH accepts a mutually exclusive `condition_change` object:

```json
{
  "condition_change": {
    "condition_code": "DAMAGED",
    "quantity": 3,
    "expected_condition_code": "GOOD",
    "reason_code": "DAMAGE",
    "request_id": "damage-check-123"
  }
}
```

The reason must be configured and active. The response includes the destination stock row (or null if a later retry finds it removed) and the original `condition_change` result, including source/destination identifiers and quantity. Browser/handset users require supervisor or inventory-controller access for this stock operation; existing administrator/integration-key authorization is retained.

Receiving and count interfaces carry optional `condition_code`. Receipts default to `GOOD`; counts containing conditions other than `GOOD` must identify their conditions explicitly so older clients cannot silently reclassify them. Inspection profiles support `SET_CONDITION` with a target condition and reason code. Its stock change and inspection result commit together. Starting an inspection or setting an outcome does not automatically block or release goods.

## Upgrade

Use the normal [upgrade workflow](../operations/deployment.md) to apply migrations through `20260926_120001`, synchronize the page and engine-setup catalogues, and build/restart the application and handset services. Revision `20260925_120001` adds the condition schema; `20260926_120001` replaces the existing update-audit function in place and updates its saved automation definition, without adding another trigger or rewriting stock/history. Catalogue sync supplies the condition setup pages, stock-change pages, updated inspection setup and `condition_codes_active` lookup, and preserves the revised audit function on fresh installs and later syncs. Review any local catalogue conflicts through the usual workflow.

Existing inventory is backfilled as `GOOD` for compatibility. This is not a quality assessment: identify stock already known to be damaged or held and assign its intended condition before resuming warehouse operations. Existing location locks remain effective. A downgrade refuses to erase non-default stock, custom codes, condition-change history or populated count/shipment snapshots; use the verified backup procedure when necessary.

The targeted PostgreSQL suite exercises actual audit triggers, migration/bootstrap guards, quantity splits, concurrent retries, reserved-stock blocking, receiving, counts, inspection actions and page queries in disposable schemas. Other checks cover existing stock operations, APIs, handset flows, catalogue validation and the inspection UI. These checks do not certify independent multiple-hold management, full tier-1 readiness, or a live-site rollout.

Validation on 26 September 2026: all 24 condition PostgreSQL tests passed, including direct SQL, exact audit-entry counts, retries, rollback and stored-function migration/catalogue consistency. Earlier verification also passed the 27 receiving/replenishment PostgreSQL tests, 92 existing stock/allocation PostgreSQL regressions, targeted backend and handset/catalogue suites, 22 inspection/packing frontend tests and TypeScript checking. A wider task-integration run passed 28 cases but found four unrelated handset test-fixture failures: their mocked HTTP-session constructor does not accept the existing diagnostic `trace_configs` argument. The configured local `wms` database is now at revision `20260926_120001`; 928 stock lines and 32,149 units were preserved, and the audit-trigger count remained three. This database deployment did not include a browser/application or page-catalogue rollout.

The subsequent targeted page rollout passed the 24 condition PostgreSQL tests (extended with overview totals, empty conditions and exact drilldown filtering) and 26 page-catalogue tests. Live endpoint and browser checks verified summary-to-inventory navigation, GOOD and empty DAMAGED results, configuration forms, condition/reason lookups, menu placement and role assignments. The operational summary includes positive-quantity lines; it excludes zero balances and negative suspense balances. No live stock changes were made during page verification. The local backup report is `backups/condition-pages-deployment-20260926.json`.

Implementation: [audit migration](../../Web/alembic/versions/20260926_120001_classify_condition_changes_in_inventory_audit.py), [schema migration](../../Web/alembic/versions/20260925_120001_add_stock_conditions.py), [condition service](../../Web/engine/inventory/conditions.py), [PostgreSQL regression tests](../../tests/web/engine/inventory/test_conditions_postgres.py).
