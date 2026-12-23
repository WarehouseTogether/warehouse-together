# Configure directed putaway

Directed putaway uses a configured **directed move rule** to suggest a destination after the operator identifies the stock to move. It does not create a task or move stock by itself. The operator still scans or enters the destination, and the normal movement validation and transaction perform the move.

## Configure the search rule

Directed move rules are configured in the **Directed Move Rules** administration area. Create an active rule with:

- A unique rule code. This is the value entered in the handset process’s `directed_search_rule` setting.
- A subject type: `container`, `inventory`, or `either`.
- A SQL query that returns a `location_id` column and ranks the preferred destination first.
- Bind parameters matching the subject type: `:container_id` and/or `:inventory_id`.
- A suitable timeout. The rule is intended to be a short destination lookup, not a broad reporting query.

The rule editor describes the expected contract as a single `SELECT` (or `WITH ... SELECT`) statement. It must return `location_id`; the resolver may return no match when the query finds no location.

For the installed putaway processes:

| Process          | Subject sent to the rule | Result handling                                                         |
| ---------------- | ------------------------ | ----------------------------------------------------------------------- |
| Move LP          | `container_id`           | Requests one result and displays the first suggested location.          |
| Move Loose Stock | `inventory_id`           | Requests candidate locations and displays the first suggested location. |

Use a rule with subject type `either` when the same rule is intended for both processes. A rule that only supports `container_id` cannot be used by Move Loose Stock, and a rule that only supports `inventory_id` cannot be used by Move LP.

## Enable the rule on a handset process

Set the process’s `directed_search_rule` to the exact rule code. Leave it blank to disable directed suggestions for that process.

Set `directed_override_behavior` to one of:

| Value                            | Behaviour when the operator enters a different valid location                                      |
| -------------------------------- | -------------------------------------------------------------------------------------------------- |
| `force_suggested_location`       | Reject the alternative and require the suggested location.                                         |
| `allow_override_with_warning`    | Ask the operator to confirm the alternative. This is the default when the setting is not supplied. |
| `allow_override_without_warning` | Accept the alternative without an extra warning.                                                   |

If the rule fails, times out, or returns no match, the handset alerts the operator and falls back to manual destination entry. The force setting cannot require a location that was never successfully suggested.

## Installed example: `findEmptyPutaway`

The base install includes an active rule named `findEmptyPutaway`. Its query searches for a location in the `BULK` area with no inventory, then ranks by zone ID, configured location sort sequence, and location ID before returning one location.

This rule is a destination suggestion, not a general capacity or compatibility check. The destination is still validated by the movement operation, including location permissions and ownership rules. If the warehouse needs product-specific, owner-specific, capacity-aware, or zone-specific selection, create a rule whose SQL expresses those conditions and returns the preferred `location_id` first.