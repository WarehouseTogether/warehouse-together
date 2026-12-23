# Inspection functionality

Implemented in source, 6 September 2026. This replaces the earlier rollout proposal. The September condition-code extension adds the explicit `SET_CONDITION` action using the shared inventory controls; starting an inspection alone does not place a hold.

## Delivered flow

The **QC stock queue** is a configurable dynamic Table page. Its location filter defaults to `QC01`; change the page parameter default for the site's inspection bench. Product and container filters narrow the stock rows. Selecting a row opens the new `inspection` page type.

The operator chooses an inspection type. The engine resolves the product/type override, otherwise the type's default profile. If neither exists, the screen reports that no inspection is configured and creates no inspection. An explicitly assigned inactive profile is an error. Types are data, not product columns; add production/damage types without changing the product schema.

Starting creates one attempt for the selected stock row and its whole quantity. The page presents one applicable question, instruction or action at a time. Results are saved after each confirmation. Reloading or opening the attempt on another device resumes the same snapshot. **Inspections in progress** lists unfinished attempts across locations; **Inspection history** links to completed/cancelled results.

`QUESTION` supports boolean, choice, numeric measurement and text answers. Required settings and numeric input limits are validated on the server. `INFORMATION` requires acknowledgement. Supported actions are `SET_OUTCOME`, `MOVE_STOCK` and `SET_CONDITION`. Movement requires the operator to scan/type the configured destination; it moves only the inspected quantity, unpacking it as loose stock at that location. It uses the existing inventory service and its normal movement/allocation checks. `SET_CONDITION` requires a configured target condition and active reason code, and changes the inspected quantity through the shared inventory service. Blocking and release follow that condition's fulfilment behaviour.

An inspection is complete only after the operator confirms **Finish inspection** and all applicable steps have completed with exactly one outcome. The outcome records a label; it does not imply disposal, financial settlement or stock eligibility.

## Configuration

**Configuration → Inspections** uses standard dynamic Table and Form pages, editable through Page Manager:

- **Inspection profiles:** create a draft, edit its name/description, and validate and activate the complete profile.
- **Inspection questions and steps:** add, edit, order and delete individual draft steps. Standard form fields configure question types, choices, numeric bounds, outcomes, destinations, condition codes and reasons. Simple conditions reference earlier questions; an optional JSON field supports nested AND/OR groups.
- **Inspection types and defaults:** configure codes/names, active state and optional default profiles. Baseline types are `QC`, `INBOUND`, `RETURN` and `AD_HOC`, with no default profiles.
- **Product inspection overrides:** choose a product, inspection type and profile. Clear the profile to restore the type default; with no default, no inspection is required.

Steps can be changed only while the profile is inactive. **Save as inactive draft** deactivates an existing profile, so assigned products cannot start new inspections until it is activated again. **Validate and activate** uses the existing inspection service to check step codes, answer types/options, earlier-question references, supported actions and existing destinations. It does not exhaustively prove every possible branch; the runtime still requires exactly one applicable outcome. The existing preview API remains available for integrations, but setup has no custom React editor.

Profile edits affect new attempts. Existing attempts retain their profile snapshot. Saved answers are read-only; use cancellation and a new attempt for corrections. Cancellation records a reason and retains prior actions; it does not reverse movements or condition changes. There are no profile-version tables.

## Receiving and handset

Receiving resolves `INBOUND`, or `RETURN` for customer-return inbound orders, and creates any configured inspection in the same transaction as the receipt. Retrying the receipt reuses the original result and inspection. Unconfigured types with no profiles create no work. A required but inactive/invalid profile prevents the receipt from committing.

Receiving defaults to deferred inspection. Purchase-order/return, blind, delivery and ASN handset processes expose `inline_inspection` (default false). When enabled, the already-confirmed receipt continues into the shared inspection flow. An inspection error does not resubmit that receipt. An interrupted flow can be found in the desktop in-progress queue.

The discoverable handset **Inspect Stock** process has `inspection_type` and `qc_location` settings (defaults `QC` and `QC01`). Operators can scan a product SKU/barcode or container, browse stock at a chosen location, switch inspection type, and confirm the exact stock quantity before starting. In-progress and history queues span types and locations; `I:<inspection ID>` also opens an attempt directly. The same server-driven steps include question help, numeric units, optional answers, movement instructions, condition changes and explicit outcomes. Inspection options expose saved results, reload, leave and reasoned cancellation. Start and step retries retain their request keys; uncertain cancellations reload the server state. API authentication accepts existing browser sessions, handset tokens and integration keys; configuration writes require an admin/configurator user. Handset catalogue defaults grant inspection access to admin, superuser and stock control roles.

## Limits and recovery

This module does not freeze stock. Before each step the engine verifies the current row against its saved product/owner/quantity/traceability/location/container/condition identity. If another operation changes that identity, the inspection stops with a conflict. Review the physical goods, cancel the attempt and start again as appropriate. Inspection-controlled movements and condition changes update the subject snapshot and retain its original identity. Partial condition changes use the shared stock-splitting service. General merge and lifetime serial tracking are not implemented by inspection.

One open attempt per stock row/type is enforced by an index. Different inspection types can have separate attempts; if one moves the goods, another attempt detects the identity change. Execution revision checks reject stale submissions. Retrying a saved step request replays its result rather than repeating a movement. Results and inventory effects commit together.

A container can contain multiple stock rows/products/owners. The queue selects a row, not the entire container. To inspect one unit out of a larger row, first isolate it using the site's existing stock workflow. Do not treat a bulk answer as statistical sampling. Evidence uploads, offline synchronisation, equipment subjects, automatic disposal and general workflow scripting remain outside this release.

## Deployment and verification

The original inspection rollout applies Alembic through `20260906_130001`. For stock conditions, apply `20260925_120001` and synchronize the engine-setup catalogue as well. Build the GUI, sync the page catalogue and discover/sync handset processes using the existing deployment workflow; see the [condition-code upgrade guide](condition-codes.md). The new revision migrates existing inbound/return product assignments into `product_inspection_profiles`, preserves historical context values as type rows, adds default/type configuration and execution revisions, then removes the old product columns. No default profile is assigned automatically. Fresh-schema bootstrap also seeds the baseline types.

The active-attempt index fails on pre-existing duplicate open row/type pairs rather than silently removing history. Reconcile those before upgrade. Follow the repository migration/backup policy; PostgreSQL transactional DDL rolls back an interrupted revision. Downgrade restores inbound/return assignments (including resolved defaults) but cannot represent arbitrary newer contexts; use a verified backup for production rollback.

Tests cover evaluator branches, default/override resolution, preserved snapshots, retries, stock identity conflicts, real movement, receipt creation/rollback, API permissions, UI progression and migrations. The desktop queue-to-question-to-movement-to-completion flow and profile preview/save were exercised against an isolated PostgreSQL demo database. The source build does not migrate the running warehouse database or configure a site's real profiles.

Relevant implementation: [engine](../../Web/engine/inspection/service.py), [shared API](../../Web/api/inspections.py), [screen](../../gui/src/modules/InspectionPage.tsx), [dynamic setup pages](../../Web/page_system/catalog/pages/inspection-setup), [handset flow](../../Handset_Server/Handset/Common/Flows/inspection.py).

The final focused suite passed 71 backend/migration/handset/catalogue tests and 3 frontend tests; TypeScript checking, frontend lint/build and the isolated browser walkthrough also passed. Broader repository runs still fail in existing DynamicTable expectations and unrelated catalogue entries (including location forms and request-action validation). A clean historical Alembic upgrade previously failed in the initial revision's reference to `owners`. These are outside the QC changes and prevent claiming a clean full-repository or clean-install validation; the two QC revisions were tested separately on PostgreSQL.
