# Inspect stock

Use an inspection to check goods against a set list of questions, record the result, and carry out any move or condition change that follows from the answers.

Inspectors do the checks. In the base installation the **Inbound → QC** pages are open to Stock Control, Shift Manager, Superuser and Admin, but not to the Operative group. Setting up the questions is a separate job. See [Set up inspections](inspection-setup.md).

## How inspections start

| Start | How | Is the stock held? |
| --- | --- | --- |
| Automatically, on receipt | The product or the `INBOUND` type has a profile. Customer returns use `RETURN`. | Yes. The stock is set to `INSPECTION_HOLD` until you finish. |
| By hand | Someone selects stock in the QC queue or scans it on the handset | No. Use a blocking [stock condition](inventory/stock-conditions.md) first if it must not be picked. |

One inspection covers the whole quantity of one stock row. A delivery received into three containers creates three inspections. For a product that tracks every serial number in stock, there is one for each unit.

## Before starting

- An inspection must be configured for the product and type. If not, you see **No inspection is configured for this product and type.**
- Find the actual goods. Check the product, owner, quantity, container and location.
- If part of the quantity may need a different result, separate it first. The outcome applies to the whole row.
- Leave the goods where they are until the inspection tells you to move them, or until it is finished. A move made outside the inspection stops it.

## Desktop steps

1. Find the work:
   - For goods just received, open **Inbound → QC → Inspections in progress**. They are still in the receiving location, so they do not appear in the QC queue.
   - For goods already at the QC bench, open **Inbound → QC → QC stock queue**. It shows stock in `QC01` by default. Select the row, choose **Open inspection**, check the inspection type, then choose **Start / resume inspection**.
2. Compare the product, owner, quantity, container and location on screen with the goods.
3. Answer the question and choose **Save and continue**. Information steps need the same button to confirm you have read them. Saved answers cannot be edited.
4. If the inspection asks for a move, take the goods to the destination shown. Enter or scan it at **Confirm destination**, then choose **Confirm move**. The goods become loose stock at the destination. Anything else in the same container stays where it is.
5. If it asks for a condition change, check the condition and quantity before you confirm.
6. When the outcome appears, choose **Finish inspection**. The button shows the outcome, for example `PASS`.

You can leave at any time. Saved answers stay, and you or a colleague can continue from **Inspections in progress**, on the desktop or a handset. **Saved progress and results** shows what has been recorded.

Completed and cancelled inspections are in **Inbound → QC → Inspection history**.

### See a QC location other than `QC01`

The page has no control for changing location. Column filters only narrow the rows already shown. Use one of these:

- Add the location to the page address, for example `#/pages/qc_queue?location_id=QC02`, and bookmark it.
- Ask an administrator to change the default on the page.
- Use the handset, which has **Change location**.

## Handset and receiving

The handset process is **Inspect Stock**. It is not in the base handset menu. An administrator installs it from [Handset Apps](../user-guide/admin/handset-processes.md).

| Setting | Default | Effect |
| --- | --- | --- |
| `inspection_type` | `QC` | The type used when you start an inspection |
| `qc_location` | `QC01` | Where to look for stock. Blank searches every location. |

1. Scan a product or container, or choose **QC stock queue**. **Change location** and **Change inspection type** apply until you leave the process.
2. Select the stock. Check the details, then choose **Start / resume inspection**.
3. Answer each step. Optional questions offer **Skip question**.
4. Confirm the destination if you are asked to move goods.
5. Choose **Finish** when the outcome appears.

Use **Inspection options** during a check to view saved progress, reload, leave or cancel. To open an inspection directly, enter `I:` and its number, for example `I:42`. The number is shown in the lists.

### Inspect during receiving

Each receiving process has an `inline_inspection` setting. When it is on, the handset goes straight from the receipt to the inspection.

The user also needs inspection access. A person in the Operative group alone sees a message that the receipt is confirmed and the inspection must be resumed from QC. This setting therefore suits sites where Stock Control or a custom group with the **Inspect Stock** process does the receiving.

If the inspection cannot open, the receipt is still saved. Do not receive the goods again.

## Worked example

240 mugs are received into two containers of 120. The profile asks two questions. The names are examples from [Set up inspections](inspection-setup.md#worked-example).

| Container | Packaging undamaged? | Faulty in a sample of 10 | Outcome | Result |
| --- | --- | --- | --- | --- |
| `LP00000301` | Yes | 0 | `PASS` | 120 become `GOOD`, still in the container |
| `LP00000302` | No | 2 | `FAIL` | 120 move to `QUARANTINE` as loose stock and become `DAMAGED` |

After both are finished, 120 are ready for putaway and 120 are held: 120 + 120 = 240. The receipts are unchanged.

## After finishing

- **Condition:** for goods held on receipt, the condition chosen by the inspection is applied when you finish, not before.
- **No condition set:** if the steps you followed did not set one, the goods stay on `INSPECTION_HOLD`. Stock control must release them in **Stock → Inventory → Stock Conditions**.
- **Outcome:** `PASS` or `FAIL` is a label. On its own it does not hold, move, dispose of or refund anything.
- **Next step:** continue with [putaway](putaway/README.md) for goods that passed.

To check, open the inspection in **Inspection history**, then look at the stock's condition and location.

## Cancel an inspection

Use **Cancel this inspection** when an answer was saved wrongly or the goods have changed. Enter a reason and confirm.

- Moves already made are **not** reversed. Condition changes already applied to stock are not reversed either.
- Goods held on receipt stay on `INSPECTION_HOLD`.
- To check again, start a new inspection by hand.

## Exceptions

| Problem | What to do |
| --- | --- |
| **No inspection is configured for this product and type.** | If a check is expected, ask the configurator to check the product override and type default |
| **The assigned inspection profile is missing or inactive** | The configurator must activate the profile. Receipts of that product also fail until this is done. |
| **Stock changed since inspection started** | Stop. Find out who moved or changed the goods. If they are correct, cancel and start again. |
| **Finish the inspection before changing the stock condition** | The goods are held for an open inspection. Finish or cancel it first. |
| The inspection asks for a move but the stock is allocated | Allocated stock cannot be moved. Ask the supervisor to deal with the order first. |
| **This branch has no outcome** | The profile has a gap. Tell the configurator, then cancel. An open inspection keeps the version it started with. |
| The connection failed | Choose **Retry** on the handset, or reload progress. Check what was saved before you move goods again. |
| Someone else continued the same inspection | Reload progress and carry on from there |

There is no way to attach photographs. Record a photo reference in a text answer if you need one.

## Related guides

- [Set up inspections](inspection-setup.md)
- [Stock conditions](inventory/stock-conditions.md)
- [Customer returns](returns/README.md)
- [Exceptions](exceptions.md)
