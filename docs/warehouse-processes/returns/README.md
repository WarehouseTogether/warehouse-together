# Customer returns

Returns record expected customer goods and their receipt back into the warehouse. The receiver handles arrival; the supervisor owns inspection, disposition, and any handoff for credit/refund processing.

The source flow supports authorisation, expected lines, receipt, and configured [inspection](../inspections.md). Assign a RETURN profile/default before receiving if an inspection should be created automatically. Stock eligibility and condition-code controls remain separate site configuration.

## Authorise and receive

1. Open **Returns → Open Returns** and create a return. Select the active owner, RMA number, and expected arrival.
2. Open the return lines and add the expected products and authorised quantities. Confirm the owner/client and the customer's reference in the site's return records.
3. At arrival, compare the delivery with the authorisation. Use handset **Inbound → Returns → Receive Return**.
4. Scan the return reference, select/scan its product, complete traceability prompts, enter quantity, and scan the container when prompted. This installation reuses the purchase-order receiving process configured for customer returns.
5. Confirm the receipt before continuing. Unexpected goods or excess quantities require supervisor review of the authorisation; do not silently receive them as an unrelated blind receipt.
6. Review **Returns → Return Receipts**, stock location, and received quantities. The source return installation receives into `RETURNS-IN`; confirm the local setting.
7. When no more goods are expected, review expected versus received quantities and use **Close Return**. Use **Cancel Return** only for an unused authorisation. Review closed/cancelled documents in **Return Authorisation History**.

Closing the authorisation ends receiving; it does not certify inspection or release the stock for sale.

## Inspect and decide the stock outcome

Open **QC → Inspections in progress** (also linked by **Inspect Returns** in Returns Overview) to resume the recorded RETURN inspection. Follow the configured questions and movement confirmations, then finish the inspection. If no profile/default was configured, follow the agreed manual site procedure or start a new inspection from **QC stock queue** with type RETURN. Keep the receipt, quantity, decision and movement references together.

| Decision                                  | Required handoff                                                                                                                   |
| ----------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| Restock                                   | Supervisor approves reuse; operator moves the accepted quantity to an eligible storage location and verifies inventory there.      |
| Quarantine or further review              | Keep stock segregated with effective allocation/movement controls; assign an investigator and review date.                         |
| Scrap or confirmed loss                   | Use the approved inventory adjustment/disposal procedure with reason and transaction reference; coordinate physical disposal.      |
| Return to supplier or another destination | Agree the appropriate outbound procedure with the implementer and retain its reference. Do not assume closing the RMA ships stock. |

Configure returns locations and allocation rules so uninspected stock is not inadvertently picked. The source history's disposition display can classify stock moved out of the returns location as **Moved**; that is not an auditable inspection decision.

## Completion and external handoff

Reconcile authorised, received, accepted, held, and disposed quantities, retaining reasons for partial arrivals. Verify each physical outcome against inventory and transactions. Notify the external system owner through the agreed integration/manual process for credits or refunds; receiving alone does not establish financial settlement.

Use [inventory controls](../inventory/holds-and-traceability.md) and [exception handling](../exceptions.md) when goods or references do not agree.
