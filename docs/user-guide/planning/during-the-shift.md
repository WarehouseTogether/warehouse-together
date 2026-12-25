# Follow the plan during the shift

The shift manager uses these pages to see whether the work will be finished in time, and to move people when it will not. They work alongside the [daily routine](../daily-checks.md).

## At the start of the shift

1. Open **Planning → Planning overview**. Check **Collections at risk** and **Who is off**.
2. Open **Planning → Productivity → Working now**. Check that everyone expected has started an activity.
3. Record anyone who is absent, and arrange cover.

## Check the collections

Open **Planning → Demand & cover → Dispatch coverage**. It works through each collection in time order. Earlier collections get people's time first. Packing can start only as picking is done.

| Column | Meaning |
| --- | --- |
| **Work that will be late (minutes)** | Picking and packing still undone when the collection leaves. |
| **Extra people needed** | The fewest extra pickers and packers who would finish it. |
| **Orders** | Orders already received. |
| **Still expected** | Forecast orders that have not arrived. |
| **Waiting for stock** | Orders with a line that could not be allocated. |
| **Picking to do**, **Packing to do** | Standard minutes of work left. |

| Status | What to do |
| --- | --- |
| **On track** | Nothing. |
| **Late** | Move or add people, or agree a change with the carrier. |
| **Overdue** | Finish it first. The page says when it should clear. |
| **No dispatch date** | Find out when it is due. Set the order's ship-by date, or the order type's collection time. |
| **More than a week overdue, not planned** | Decide whether to send or cancel it. It is listed but takes no one's time. |

Lines waiting for stock are not counted as work, because nobody can pick them yet. If the stock arrives, the work goes up.

### Example

It is 13:00 and 60 orders are due at 17:00. They have 120 lines and make 60 cartons. The standards are 72 seconds a line and 90 seconds a carton.

- Picking to do is 120 × 72 ÷ 60 = 144 minutes.
- Packing to do is 60 × 90 ÷ 60 = 90 minutes.
- One picker is assigned from 13:00 to 15:00 at the full standard rate, which covers 120 minutes.
- One packer is assigned from 13:00 to 17:00, which is more than enough.

24 minutes of picking will be late. That is one sixth of the picking, so one sixth of the packing, 15 minutes, cannot start either. The page shows 39 minutes late and *1 picker now*. The packer does not need help, because the only problem is the picking.

Keeping the picker on picking until 15:30 would also solve it.

The number of extra people assumes they work at the standard rate for the eight hours before the collection, or from now if that is sooner. *Too late to finish, whoever is added* means more people will not help, so agree another collection or tell the customer.

### See the orders

Select a collection and press **Show orders**. **Open orders** lists what is left on each order. *Collection is after the promised date* means the journey is booked to leave later than the order's ship-by time.

## Handle an absence

1. Open **Planning → Rota → Absences** and press **Add absence**.
2. Enter the person, times and reason, leave the status as **Approved**, then press **Save**. The message says how many of their shifts it affects.
3. Open **Rota checks**, select the **Rostered while off** row and press **Find cover**.
4. Choose someone and press **Assign**, **Change shift** or **Add shift**.
5. Return to **Dispatch coverage** and check that the collection is on track.

The absent person's cover is removed as soon as you save. Their shift stays on the rota until you cancel it or give it to someone else.

## Move someone to other work

1. Open **Planning → Rota → Assignments and breaks**.
2. Press **Assign work or break**. Choose one or more people, the times and the activity.
3. Press **Save**, then tell the people. The page does not send them a message.
4. Ask them to change activity on the handset, so their time is recorded against the new work.

The new activity replaces what was there and goes round their breaks. Each person must have a shift covering the times and hold any skill needed. If one person cannot be assigned, nothing is saved for the group.

This changes the plan only. To give someone a particular pick, count or move, see [move work between people](../daily-checks.md#move-work-between-people).

## Check who is working on what

**Working now** compares recorded time with the rota and refreshes every 60 seconds.

| Status | Meaning | What to do |
| --- | --- | --- |
| **No time recorded** | On shift, but no activity started. | Check they are here, then ask them to start it. |
| **Doing something else** | Recorded on work other than the plan. | Correct the plan or the activity. |
| **Not on shift** | Time is running with no current shift. | Check for overtime or a missing shift. |
| **Stop forgotten** | Time was left running long after it should have ended. | Stop it and check the time. |
| **Starts soon** | Their shift starts within the hour. | Nothing. |
| **On a break** | The rota has them on a break now. | Nothing. |
| **Working, nothing planned** | Time is running and the rota is blank. | Assign the work. |
| **Matching** | The activity agrees with the rota. | Nothing. |

The status does not show where someone is or prove they are absent. Speak to them first.

To record for several people, select them and press **Start activity**. Choose the activity and, if needed, the time it began. Whatever they were doing ends at that time. The message names anyone who was already on it, has later time recorded or is not qualified. Unlike the handset, this page does not stop you starting an unqualified person, so read the message.

**Stop** ends time for the people selected. Anyone past the end of their shift is stopped at their shift end. To count overtime, use **Stop** on **Time records** and enter the real time.

## Before you hand over

- Check **Dispatch coverage** for the next shift's first collections.
- Clear any **Stop forgotten** rows.
- Tell the next manager about absences, borrowed people and collections at risk.
- Follow the [handover steps](../daily-checks.md#hand-over-the-shift).
