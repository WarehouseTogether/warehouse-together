# Counts, adjustments, and reconciliation

The inventory controller investigates discrepancies and owns their final resolution. Operators count physical stock; the supervisor agrees when a discrepancy should change stock or remain under investigation.

## Inspect stock first

Use **Inventory → Inventory By Product** or **Inventory By Location** to compare product, owner, container, lot/expiry, quantity, and allocations. Use **Inventory Transactions** to investigate recent receipts, moves, and adjustments. A reservation is part of on-hand stock, not an additional quantity.

Do not combine different owners or traceability layers when resolving a difference. Coordinate counting with receiving, picking, and movement at the location so the physical count describes a stable position.

## Choose the count mode

| Installed mode | Result |
| --- | --- |
| `COUNT_CHECK` | Records expected/count/variance results without changing inventory. This is the default in the Location Count source. |
| `COUNT` | Posts variances using suspense reconciliation. Requires a configured reason code and valid suspense setup. |

A check count is not a pending approval that automatically becomes a committing count. If the supervisor requires correction after investigation, perform an authorised committing count against the current physical stock. The task can be selected from a queue or started ad hoc, depending on `work_mode`.

## Request a count

On **Counts → Count Task Queue** press **Request Count** and choose a range of locations or one item. Locations that already have an open count are left out. The counts appear on the handset, highest priority first. **Cancel Count** removes one nobody has started.

## Count a complete location

1. Open handset **Inventory → Location Count**. Confirm with the supervisor which count mode is installed.
2. Scan the requested queued location, or scan the location for an ad hoc count.
3. Choose **Add loose stock** or **Add container stock**. Scan the container where applicable, then product, owner where prompted, and required traceability details.
4. Enter the counted quantity. Capture every physical stock layer in the location, avoiding duplicate scans of quantities already counted.
5. Review that the entire location has been counted, then choose **Finish → Submit**.
6. Record the result/submission reference and review **Counts → Count History**, **Count Variances**, and **View Submission**.

This is a whole-location count: expected stock omitted from the submission is treated as counted zero. Do not submit a partial shelf/SKU sample as a complete location count. An empty submission must only represent a location verified empty.

## Resolve suspense

A committing count corrects the physical location through suspense reconciliation; it does not by itself finish the investigation of the balancing suspense quantity.

1. Open **Inventory → Suspense Workbench** and inspect the exact stock layer and related count/transaction history.
2. Investigate whether stock is actually elsewhere, missing, or previously counted incorrectly. If physical stock needs correction, use a committing count at the affected location under the site's procedure.
3. For a confirmed residual gain or loss, open **Resolve Suspense Balance**.
4. Verify product, owner, container, receipt/lot/expiry, current suspense quantity, and the displayed adjustment. Select the approved adjustment reason.
5. Select **Post Inventory Adjustment** only when that exact balance is approved for clearing.
6. Confirm the suspense layer is cleared and the corresponding transaction is present. Retain investigation/approval references in the site's records.

The resolution form posts the opposite of the selected suspense balance. It is not a way to move found stock to its real location. Refresh changed balances rather than posting from an old investigation snapshot.

## Make an inventory adjustment

Use handset **Inventory → Inventory Adjustment** for an authorised correction. Scan/select the location, loose/container scope, product, owner, and traceability prompts. Confirm whether the installed entry mode expects a **quantity change** or a **stock count** before entering a number: a change of `-2` means remove two; a count of `8` means eight were found in the selected scope.

Review the selected stock layers, reason, and reconciliation choice. `DIRECT` posts a gain/loss; `SUSPEND` uses suspense for investigation. Available choices depend on process configuration. Confirm once, then inspect inventory and transactions. Do not use a general adjustment to bypass allocated-stock protections or fix an unexplained receipt/shipment discrepancy.

## Completion checks

Compare physical stock, on-hand stock, active allocations, count variances, and suspense. Assign an owner and follow-up date to unresolved differences. The stock controller hands corrected availability back to the supervisor, who can retry affected order allocation. Use [exception handling](../exceptions.md) for interrupted submissions and repeated shortages.
