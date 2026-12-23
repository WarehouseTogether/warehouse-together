# Inspection and QC data model

Implemented in source, 6 September 2026. The [functionality guide](inspection-functionality-plan.md) describes operation, configuration, deployment and current limits. The September condition-code extension adds an explicit stock-condition action through the shared inventory service; see [condition codes](condition-codes.md).

| Table | Purpose |
| --- | --- |
| `inspection_profiles` | Reusable configuration: code, name, description, active flag and audit fields. |
| `inspection_profile_steps` | Ordered QUESTION, INFORMATION and ACTION steps with stable codes, labels, typed configuration and optional conditions. |
| `inspection_types` | Configurable reason/context for inspection, with an optional default profile. |
| `product_inspection_profiles` | Product/type overrides, unique per product and type. |
| `inspections` | One attempt on a particular stock row and quantity, with progress, outcome, execution revision, request key and snapshots. `context` references the inspection type. |
| `inspection_results` | Saved step answers, acknowledgement/action results, request retry metadata, actor/channel and completion facts. |

Profile selection is product/type override → type default → no inspection. An explicitly assigned inactive profile raises an error. Adding types does not require new product columns. The earlier inbound/return product columns are migrated into the mapping table and removed by revision `20260906_130001`.

Profiles are shared configuration. Operators select the type; products select the profile through overrides/defaults. The same profile may serve multiple products/types. There is no separate policy, outcome, action-template or profile-version table. Copying the profile into an attempt preserves its steps after configuration changes. Step result codes reference that snapshot, not editable step rows.

Each inspection covers a positive whole quantity in the product's base unit. The subject snapshot records product, owner, quantity, receipt, lot, expiry, location, container and condition. The live inventory FK is nullable on deletion, so historical results survive removed stock. Inspection-controlled movements update the current subject and preserve the original subject inside the snapshot. Ordinary stock changes are detected when continuing; starting an inspection does not itself hold inventory or change allocation eligibility.

A partial unique index prevents two pending/in-progress inspections of the same stock row/type. The integer execution revision protects against stale commands; it is not a profile version. Request keys are unique per owner for starts, and step result JSON stores command keys/fingerprints for retries.

The database validates positive quantities/sequences, known statuses/types, JSON object shape, unique step codes/order and completion facts. The engine validates profile configuration, subject identity, product/owner alignment, answer types, step applicability and exactly one final outcome on completion.

Profiles support `SET_OUTCOME`, confirmed `MOVE_STOCK`, and `SET_CONDITION` actions. `SET_CONDITION` invokes the shared inventory condition service with a target code and reason; the inventory change and inspection result commit together. The action updates the subject snapshot and preserves its original identity. Condition master data belongs to inventory, not a separate QC schema. Equipment/vehicle subjects and maintenance actions can later reuse the profile/evaluator/result machinery.

See [models](../../Web/models.py), the [original inspection migration](../../Web/alembic/versions/20260906_120001_add_inspection_data_model.py), and the [type/default migration](../../Web/alembic/versions/20260906_130001_add_inspection_types.py). The latter is a follow-on migration, preserving the already-created schema/history rather than rewriting the first revision.
