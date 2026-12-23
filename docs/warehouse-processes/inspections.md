# Inspect stock

Inspectors use configured checks to record the condition of particular goods and perform any required movements. Supervisors/configurators own profile setup and recovery when the recorded goods or configuration do not match.

## Before starting

The administrator must install the QC pages and configure inspection types/profiles in **Configuration → Inspections**. A product override takes precedence over the type default. With neither configured, no inspection is created. The QC stock queue's default location is `QC01`; change it to the site's bench location. Starting an inspection does not automatically block stock. Use a blocking [stock condition](inventory/stock-conditions.md) when goods must be held pending a decision.

## Desktop steps

1. Open **Inbound → QC → QC stock queue**, filter by location/product/container, and select the exact stock row. Inspect the whole displayed quantity; isolate individual units first if they need separate outcomes.
2. Choose **Open inspection**, confirm the inspection type, then **Start / resume inspection**. For a receipt-created attempt, use **Inbound → QC → Inspections in progress** instead.
3. Verify product, owner, quantity, container and location. Answer the current question and choose **Save and continue**. Information steps also require acknowledgement.
4. If a movement is requested, move only the selected quantity as instructed and enter/scan the destination. **Confirm move** records the move through the normal inventory process. Selected goods are placed as loose stock; other contents of a mixed container remain in place.
5. If a condition change is requested, verify the displayed quantity and target condition before confirming. Blocking conditions stop normal fulfilment; a later release still respects location locks.
6. Confirm the configured outcome and choose **Finish inspection**. Review saved results, then return to the queue. History is available in **Inbound → QC → Inspection history**.

Leaving the page preserves saved progress. Resume through **Inspections in progress**, even if an earlier step already moved the goods out of QC. Outcome labels do not automatically apply condition codes, dispose of stock or trigger refunds.

## Handset and receiving

Install **Inspection → Inspect Stock** through the existing handset process catalogue. Its `inspection_type` defaults to `QC` and `qc_location` to `QC01`; existing installation settings are preserved, so check the configured bench when upgrading. Access defaults to stock control, superuser and admin roles.

1. Scan a product SKU/barcode or container, or choose **QC stock queue** to browse the bench. Use **Change location** or **Change inspection type** when needed; these choices apply to the current handset run. A blank location searches all locations.
2. Select the exact stock row, verify owner, quantity, location, container and receipt, then choose **Start / resume inspection**. Stock lists have **Next** and **Previous** controls.
3. Follow the same configured questions, instructions, movements, condition changes and outcomes as desktop. Numeric questions show their unit and optional questions offer **Skip question**. Confirm the destination for a movement and choose **Finish** after the outcome.
4. Use **Inspection options** during a check to view saved progress, reload, leave the inspection or cancel it with a reason. Leaving preserves saved work. Cancellation requires confirmation and retains completed movements and condition changes.
5. Resume from **Inspections in progress**, which includes all inspection types and locations, even after goods have moved out of QC. **Inspection history** opens completed/cancelled attempts and their saved results. Entering `I:<inspection ID>` also opens an existing attempt directly.

After a submission error, **Retry** resends the same command safely. **Reload** reads the saved state and lets you correct an unsaved answer. Desktop and handset can resume the same inspection; stale submissions require reloading progress.

Configured inbound/return profiles create deferred inspections with the receipt. The receiving process setting `inline_inspection` optionally continues into QC after receipt confirmation. If that continuation fails, resume the existing inspection; do not receive the same goods again.

## Exceptions

- **No inspection configured:** ask the configurator to confirm the type default/product override if checks are expected. The system creates no attempt.
- **Profile missing/inactive or invalid branch:** the configurator must correct the profile. Existing attempts retain their old snapshot; cancel and restart where necessary.
- **Stock changed:** stop and verify the physical goods. The system detects changed quantity/identity/location rather than recording a result against different stock. Review, cancel and restart as appropriate.
- **Connection or movement error:** retry the same command or reload progress. Confirm the recorded state before another physical action.
- **Incorrect saved answer:** saved answers are read-only. Use **Cancel this inspection** with a reason and start a new attempt. Cancellation preserves movements and condition changes already made and does not reverse them.

See [configuration and implementation limits](../features/inspection-functionality-plan.md) and [inventory exception handling](exceptions.md) for handoff details.
