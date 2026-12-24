# Customer returns

A return, or RMA, records the goods a customer is expected to send back and what really arrived. The receiver handles arrival. The supervisor owns the return, the inspection and any message about a credit or refund.

## Before you start

- The products and the owner exist.
- The returns location exists. The installed value is `RETURNS-IN`.
- Stock in the returns location cannot be picked until it has been checked. Ask an administrator to confirm the location type and allocation rules.
- If you want an inspection to be created on arrival, set a default profile for type RETURN first. See [Inspection setup](../inspection-setup.md).

| Task | Where |
| --- | --- |
| See the whole process | **Returns → Returns Overview** |
| Create and manage returns | **Returns → Open Returns** |
| Receive | Handset **Inbound → Returns → Receive Return** |
| See what arrived | **Returns → Return Receipts** |
| See finished returns | **Returns → Return Authorisation History** |

## Authorise and receive

### Authorise the return

1. Open **Returns → Open Returns** and select **Create Return**.
2. Choose the **Owner**. Check the **RMA Number**, which is generated for you. Enter the **Expected Arrival** and save.
3. Select the return and open **Manage Return Lines**.
4. Choose a **Product**, enter the **Expected Quantity**, and select **Add Line**.
5. Give the RMA number to the customer. Ask them to mark it on the parcel.

The form has no field for the original order or the customer's own reference. Keep that link in your own records. After creation, **Edit Return** changes only the expected arrival.

### Receive the goods

1. Compare the parcel with the RMA number. Find the return before you open a receipt.
2. On the handset, open **Receive Return** and scan or enter the RMA number.
3. Choose the product or scan it.
4. Enter any lot, expiry or serial details asked for.
5. Enter the quantity that really arrived. The installed process shows what is still outstanding.
6. Scan the container when asked, then confirm.
7. Fix the label to the container.
8. Repeat for each product.

Each confirmed receipt adds stock at `RETURNS-IN`, unless your site uses another location.

| Message | What to do |
| --- | --- |
| "SKU not on return" | Set the goods aside. A supervisor can add a line if the return is still open. |
| "Quantity exceeds the outstanding quantity of …" | Count again. A supervisor must agree the extra goods. |
| "This return is received and cannot be received." | The return is closed. Use a new return for goods that arrive later. |

Do not receive unexpected goods as a blind receipt to get past a message. That loses the link to the customer.

## Close or cancel the return

| Button | Allowed when | Result |
| --- | --- | --- |
| **Close Return** | Every line has been received in full, with nothing over | The return becomes `RECEIVED` and moves to history. |
| **Cancel Return** | Nothing has been received | The return is cancelled. |

If part of a return never arrives, it cannot be closed or cancelled. You will see "… still has … unit(s) awaiting receipt." It stays in **Open Returns**. To avoid this, authorise only what the customer confirms they are sending. Use **View Receipt Progress** to check what is still due.

Closing a return ends receiving. It does not inspect the goods or release them for sale.

## Inspect and decide the stock outcome

Open **Inbound → QC → Inspections in progress** to carry on with an inspection that was created on arrival. **Inspect Returns** in **Returns Overview** goes to the same page. If none was created, start one from **QC stock queue** with type RETURN. Follow the questions, make the moves, and finish it. See [Inspect stock](../inspections.md).

| Decision | What to do |
| --- | --- |
| Restock | Move the accepted quantity to a storage location. Check the stock and its condition there. |
| Hold or review again | Keep it apart in a location or condition that cannot be allocated. Name a person and a review date. |
| Scrap or loss | Make an [inventory adjustment](../inventory/adjustments.md) with a reason, and dispose of the goods. |
| Send elsewhere | Use an outbound order or your agreed process. Closing the return does not ship anything. |

**Return Receipts** has a **Disposition Status** column:

| Value | Meaning |
| --- | --- |
| Awaiting Inspection | All the received stock is still in `RETURNS-IN`. |
| Partially Moved | Some has moved out. |
| Moved | All of it has moved out. |
| No Current Stock | None of it remains in stock. |

These values come from where the stock is now. They are not an inspection decision.

## Example

A customer returns 5 units. The figures are examples.

| Step | Result |
| --- | --- |
| Authorise 5 | Expected 5, received 0 |
| Receive 5 | Received 5, `RETURNS-IN` holds 5, stock on hand goes up by 5 |
| **Close Return** | The return is `RECEIVED` |
| Inspect | 3 good, 1 to review, 1 broken |
| Move 3 to storage | `RETURNS-IN` holds 2 |
| Move 1 to the hold area | `RETURNS-IN` holds 1 |
| Adjust off 1 | `RETURNS-IN` holds 0 |

The outcomes add up to what arrived: 3 + 1 + 1 = 5. Stock on hand is 4 higher than before the return, and 3 of those can be sold.

## Completion and external handoff

1. Check that every received unit has an outcome.
2. Check that nothing is left in the returns location without an owner.
3. Tell whoever deals with credits what was received and its condition.

The system does not issue credits or refunds, print a returns label for the customer, or tell the customer that goods arrived. See [integration handoffs](../../user-guide/integrations.md).

## Related guides

- [Location locks and traceability](../inventory/holds-and-traceability.md)
- [Stock conditions](../inventory/stock-conditions.md)
- [Exceptions](../exceptions.md)
