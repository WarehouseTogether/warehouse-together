# Split orders across waves

An order does not have to be worked in one go. Each wave holds its own quantity of each order line, called an assignment. One line can have a quantity in several waves, and the order keeps track of the total. This guide is for shift managers.

Use it when:

- some of the stock is missing and the rest should ship today
- part of an order is needed before the rest
- a wave is running late and the unpicked work should move to the next shift
- a large order is too big for one wave.

## How the quantities work

| Quantity | Meaning |
| --- | --- |
| To fulfil | What the order line still intends to supply in total. |
| Assigned | What a wave has taken on for that line. |
| Available | What is left for another wave to take. |
| Shipped | What has already left. |

The same units cannot be assigned to two waves. If a wave finds that another wave has used the quantity, you see "Wave quantity exceeds the available balance for order line …; refresh and retry".

Deferring and finishing change the wave, not the customer order. The deferred quantity stays outstanding on the order. No new wave is created for it.

## Ways to split

| Method | When | What it does |
| --- | --- | --- |
| A **Selection SQL** quantity on the wave profile | When adding orders | Takes only the quantity your rule returns. |
| **Defer Balance** | Before release | Keeps the quantity that has stock. Hands back the rest. |
| **Defer Balance** | After release | Keeps the quantity that has been picked. Hands back the rest. |
| **Finish Wave** | When all picked stock has shipped | Hands back everything left and closes the wave. |

The buttons are in **Manage Wave**. Open it by selecting the wave's name in **Pick → Waves → Waves**.

## Split when stock is short

1. Open **Manage Wave** and check **Covered %** for each order on the **Orders** tab.
2. Use **Pick → Orders → Problem Orders** to see which lines are short and why.
3. If the stock will arrive in time, select **Retry Allocation** on that page and wait.
4. If it will not, select **Defer Balance** in **Manage Wave**.
5. Read the confirmation. It lists each order line and the quantity to be deferred. Confirm it.
6. Check that the wave is now `ALLOCATED`, then request clustering and release as usual. A wave with [automatic steps](waves-and-allocation.md#automatic-steps) carries on by itself.
7. When stock arrives, create another wave and add the same order. **Units To Wave** shows only the balance.

## Split after release

Pickers may find less than the system expected, or time may run out.

1. Check **Move Tasks → Open Work** to see who is still picking.
2. Let them finish, or return their work to the queue.
3. In **Manage Wave**, select **Defer Balance**, check the list and confirm.
4. Pack and ship what was picked.
5. Add the order to another wave for the balance.

Deferring after release cancels tasks that nobody has started and frees their stock. Picked stock is kept. It is not sent back to a location.

To keep trying in the same wave, select **Queue Allocation**. When every order in the wave is fully allocated, **Request Clustering** creates the extra tasks. They are released straight away because the wave is already released.

## Finish a wave

**Finish Wave** applies to the whole wave. Ship all picked stock first. The wave then closes and cannot be opened again. Anything left goes back to its orders.

If deferring leaves nothing in the wave at all, the wave closes by itself.

## Example: one line in two waves

These figures are examples. An order line needs 10 units and only 4 are in stock.

| Step | Wave A | Wave B | Left for another wave | Shipped |
| --- | --- | --- | --- | --- |
| Add the order to wave A | 10 assigned, 4 allocated | | 0 | 0 |
| Select **Defer Balance** | 4 assigned, 4 allocated | | 6 | 0 |
| Release, pick, pack and ship wave A | 4 shipped | | 6 | 4 |
| Six units arrive. Add the order to wave B | 4 shipped | 6 assigned, 6 allocated | 0 | 4 |
| Release, pick, pack and ship wave B | 4 shipped | 6 shipped | 0 | 10 |

The two waves add up to the order: 4 + 6 = 10. The customer gets two shipments and the order ends as `SHIPPED`.

Deferred units stay on the order as outstanding work, even if the customer no longer wants them. No screen reduces the quantity to fulfil on its own. It goes down only when a pick is accepted as short, or when picked stock is unpicked with **Cancel quantity**.

## Example: split by rule

A wave profile can limit how much of each line a wave takes. This rule takes up to 4 units of each line:

```sql
SELECT orderline_id, LEAST(available_quantity, 4) AS quantity
FROM wave_candidates
WHERE available_quantity > 0
```

For a line of 10, the first wave takes 4 and leaves 6. A second wave with the same profile takes 4 and leaves 2. A third takes the last 2. That is 4 + 4 + 2 = 10.

An administrator maintains this rule in [Wave Profiles](waves-and-allocation.md#configure-wave-profiles).

## Check the result

- The **Orders** tab of **Manage Wave** shows covered and unallocated quantities. Select an order and **See Line Level Status** to see each line.
- The **Lines** tab shows what this wave supplies of each line.
- **Pick → Allocation → Unallocated Orders** lists the balance that still needs stock, whether or not it is in a wave.
- The order lines page shows that **To Fulfil** did not change.

## Problems and what to do

| Message or problem | What to do |
| --- | --- |
| "A picker is working on this quantity; finish or leave that task before deferring" | Ask the picker to finish or exit the task, then try again. |
| "Assignment changed; refresh and retry" | Someone changed the wave while you were looking at it. Reload and check the new figures. |
| "Picking changed the available quantity; refresh and retry" | More was picked since you opened the list. Reload and try again. |
| "Picked stock or open shipments still need shipping before this wave can finish" | Pack and ship the picked stock, then finish the wave. |
| "Cannot remove assignments with picking or shipment history; defer their unpicked balance instead" | Use **Defer Balance**. |
| The order is not offered to the new wave | Check that it is not on hold, has a balance left, and has no unwaved pick work. Check the profile's rule too. |

## Limits

- You cannot type a quantity for a single line in **Manage Wave**.
- Each shipment is separate. The system does not wait to send the two parts together.
- Deferring does not tell the customer. Follow your own process for part deliveries.

## Related guides

- [Waves and allocation](waves-and-allocation.md)
- [Short picks](picking.md#short-picks)
- [Loading and dispatch](loading-and-dispatch.md)
