# Packing

Packing transfers picked stock from totes into outbound cartons. The packer uses **Pack → Packing Bench** on the platform. This is a browser workflow; a separate handset packing process is not required by this guide.

## Before packing

Confirm picking and required staging are complete. Review unresolved shorts with the supervisor before packing the affected order. The source tote must contain stock, and its order/allocation context must be usable by the bench. Check **Pack → Pack In Containers** and its **View Contents** action when the tote is unexpected.

The administrator must configure carton type, carton numbering, destination, and any weight or printing requirements. The source page allows mixed-tote packing, prevents overpacking, and uses `PACK_OUT` as its destination. Local settings can change the prompts.

## Pack a tote with manual carton completion

1. Open **Packing Bench** and scan the source tote.
2. Review the required, packed, and remaining quantities. Confirm the displayed order before placing goods into a carton.
3. Scan the product and enter quantity when prompted. Place that quantity in the physical carton. Follow the configured scan/quantity confirmation rules.
4. Review the current carton contents and correct staged quantities before saving.
5. Select **Complete Carton**. Supply weight or scan a destination if configured.
6. Confirm the carton was created and its stock moved successfully. Apply the correct label and place the carton at the recorded destination.
7. Continue with further cartons when required. After **Packing Complete!**, use **Pack Next Tote**.

Items in the current carton are shown as **Not committed yet - complete carton to save**. In this manual-completion flow, scanning alone does not save the stock movement. Mixed-tote automatic completion differs as described below. Changing totes abandons uncommitted staging; restore the physical contents to match the recorded tote before restarting.

## Separate a bulk or mixed tote

Where mixed-tote packing is enabled, scan a SKU from the tote. If the screen offers several orders for that product, select the intended order and pack against its requirements. Repeat for the remaining order work, keeping the final cartons identifiable by order.

Mixed-tote configuration defaults to prompting for quantity and enables automatic completion for known single-line orders. When that order's quantity is complete, the bench can create the carton and move stock to the configured destination immediately, without a separate **Complete Carton** click or the manual weight/destination prompts. Treat the quantity confirmation as a committing action in this flow. If `quantity_mode` is configured as `auto_full_for_order_line`, selecting the order can also supply the full remaining quantity automatically. Verify the physical quantity before selection and check the created carton afterwards.

An interim bulk tote can contain demand for several destinations. Verify the contents and shipment assignment of the final cartons instead of assigning the whole mixed tote to one delivery. The full bulk-pick-to-pack variant must be accepted for the site's configuration before routine use.

## Completion and shipment handoff

Review **Pack → Pack Out Containers**, container contents, and inventory at the destination. Confirm quantities by order, product, owner, and carton; the page's completion message alone is not dispatch confirmation. Packing moves stock within the warehouse and does not issue it out.

Give the shipper the completed carton IDs, order references, and any unresolved discrepancies. Continue to [loading and dispatch](loading-and-dispatch.md). Verify shipment planning on newly created cartons; do not assume a source tote's plan automatically follows every repacking operation.

## Exceptions and printing

| Problem | Action and completion check |
| --- | --- |
| Wrong product or excessive quantity | Check tote and order, correct the scan/quantity, and confirm remaining requirements. Do not substitute an unrelated SKU. |
| Carton completion reports an error | Stop and inspect both source and destination inventory. The updated bench saves the closed carton and all contents together. Use Retry Carton after an uncertain response; it retains the original ID. No partial contents are committed by the new close operation. |
| Browser closes or response is lost | Reopen the same bench to recover Retry Carton. Alternatively, scan the source tote to find its closed carton IDs, including when it is empty. Do not start another physical carton until the saved state is established. |
| Label is missing | Inspect the configured print queue and printer. Use Retry Carton for an unfinished print confirmation or Print label in Closed cartons. Both use the existing carton; neither repeats its stock movement. |
| Order remains incomplete | Review remaining tote stock, pick tasks, and **Problem Orders** with the supervisor. Resolve or explicitly accept the shortage under the configured policy. |

Automatic printing requires configured templates and printers; the source bench disables printer context. After closing a carton, **Print delivery note** opens the browser's print window with one note for each order in it. To print it automatically after every carton, turn on the delivery note in the bench's settings. Automatic printing is off until you do. A note can also be printed from **Orders → Delivery Note**.

The atomic close/recovery behaviour requires migration `20260927_120001` and the matching Web/GUI build. See [packing recovery](../../features/packing-recovery.md) for restart, printing and legacy-carton limits.
