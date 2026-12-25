# Plan the forecast and rota

The planner does this each week, usually at least a week ahead. You need the [planning setup](set-up.md) in place first.

## 1. Forecast the orders

1. Open **Planning → Demand & cover → Order forecast** and press **Generate forecast**.
2. Choose the **First day** and **Number of weeks**, from 1 to 13.
3. For a peak or a quiet week, enter **Increase by %**. Use a minus figure for a decrease.
4. Tick **Replace existing figures** only if you want to lose figures already entered.
5. Press **Generate** and read the message. It says how many daily forecasts were created, how many were kept, and which order types have no recent orders.

The forecast averages the last eight matching weekdays. If an order type is newer than that, it averages the weeks since its first order. Cancelled orders are left out.

For example, the last eight Mondays had 190, 200, 195, 205, 210, 185, 200 and 215 orders. That is 1,600 orders, an average of 200. With a 10% increase, the forecast is 220.

### Change the figures

Type over any figure and press **Save**. Enter whole numbers. You can also paste a block of figures from a spreadsheet. **Discard** puts back the saved figures.

- **Seven days** shows a total for each day. **Hours** shows one day hour by hour.
- A day is spread over the hours using recent orders. If there are none, it is spread evenly.
- If you change a day that already has hourly figures, the new total keeps the same hourly shape.

For a day you are closed, enter `0` for **every** order type. Orders with no ship-by date of their own then move to the next day you are open. A blank figure does not mean closed.

### Check the forecast

**Forecast accuracy** compares forecast and actual orders for days that have finished. A difference of +20 means 20 more orders arrived than forecast. If one order type is always out in the same direction, adjust the next forecast. Orders shown as **No order type**, or against a code that is not in your list, are missing from the forecast.

## 2. Add the shifts

Use **Planning → Rota → Employee rota**. Choose the week and, if needed, a **Team**.

| Button | Use it for |
| --- | --- |
| **Generate shifts** | People who have a repeating shift pattern. |
| **Build rota** | A team, or one person, on chosen weekdays. |
| **Copy week** | Repeating a week that worked well. |
| **Add shift** | A single extra shift. It has no breaks; for a normal shift with breaks, use **Build rota** for one employee. |
| **Remove shifts** | Clearing a mistake or a closed day. |
| **Confirm week** | Marking planned shifts as confirmed. |

Shifts added in bulk are **Planned**. Planned shifts count towards cover in the same way as confirmed ones. The rota does not send anyone a message when you confirm.

### Add shifts from repeating patterns

1. Press **Generate shifts**. Choose a **Team** or **Employee**, or leave both blank for everyone.
2. Check the first and last day. You can choose up to 93 days.
3. Press **Generate shifts** and read the result.

You can run it again safely. It adds only what is missing, and leaves a shift you moved or cancelled yourself as it is. Shifts are added for people on leave too, so you can see the gap. Their leave gives no cover.

### Build or copy

**Build rota** needs a shift pattern and a team or employee. Monday to Friday are ticked to start with. It covers up to three months at a time.

**Copy week** fills 1 to 13 following weeks with the same shifts, assignments and breaks. Copying a week with holidays copies its gaps as well.

Both skip people who are off or already rostered and name them in the message. If someone is not qualified for the activity, their shift is added with nothing assigned.

### Change a shift

Select a shift to edit its person, times, status or activity. In the **Day** view you can also drag it to another time or person, or drag either end. Dragging works in steps of 15 minutes.

- Moving a shift moves its assignments and breaks. Shortening it trims them.
- A shift can be up to 16 hours, and one person's shifts cannot overlap.
- To cancel one shift, set its **Status** to **Cancelled**. **Generate shifts** will not add it back.
- **Remove shifts** takes off every shift in the dates and team chosen that has not started. **Generate shifts** can add those again.

If the page says *Someone else has changed this shift*, refresh it and make your change again.

Press **Print** to print the week or day.

### Say who does what

Open **Assignments and breaks**. Press **Assign work or break**, choose the people, times and **Type**, then **Save**. An activity replaces what was there and goes round existing breaks. **Clear (nothing assigned)** leaves the time free. Red blocks marked **Not assigned** give no cover.

## 3. Record leave

1. Open **Absences** and press **Add absence**.
2. Choose the person, times and **Reason**. For whole days, end at 00:00 on the day they are back. Leave on 4 and 5 January starts at 00:00 on the 4th and ends at 00:00 on the 6th.
3. Choose **Approved**, or **Requested** if it still needs a decision. Select a request and press **Approve** when it is agreed.

Only approved time reduces cover. It does not cancel the person's shifts. **Rostered hours during absence** and **Additional hours from pattern** show how much work needs covering.

The installed reasons are Holiday, Sickness and Other absence. Everyone with access to Planning can see them, so keep other details out of the system.

## 4. Check the cover

Open **Staffing plan**. Choose the first day, one or two weeks, and the working hours for each person. Seven hours is the starting value.

| Column | Meaning |
| --- | --- |
| **Hours needed** | Standard hours of work due to leave that day: open orders and orders still expected. |
| **Hours assigned** | Assigned time without breaks or approved leave, adjusted for each person's skill level. |
| **Hours short** | Needed minus assigned, or zero. |
| **People needed** | Hours needed ÷ hours a person, rounded up. |
| **People assigned** | People with some cover for that activity on the day. |
| **Extra people needed** | Hours short ÷ hours a person, rounded up. |

| Status | Meaning |
| --- | --- |
| **Covered** | There are enough hours, and nothing is projected late for that day's collections. |
| **Short** | There are not enough hours. |
| **Enough hours, but late for a collection** | The hours fall at the wrong time. Open **Dispatch coverage**. |
| **Set up standards** | A standard or factor is missing, so the figures are too low. |
| **Nothing left to do** | No work is planned. |

Today's row shows only the work left and the time left. It is not the total for the day.

### Worked example: from orders to people

This uses the factors in [set up planning](set-up.md#5-workload-factors), 72 seconds a line and 90 seconds a carton. All the orders are due out tomorrow.

| Order type | Orders | Lines | Picking | Cartons | Packing |
| --- | --- | --- | --- | --- | --- |
| Next day | 200 | 200 × 2 = 400 | 400 × 72 ÷ 3,600 = 8.0 hours | 200 × 1 = 200 | 200 × 90 ÷ 3,600 = 5.0 hours |
| Wholesale | 20 | 20 × 6 = 120 | 120 × 72 ÷ 3,600 = 2.4 hours | 20 × 3 = 60 | 60 × 90 ÷ 3,600 = 1.5 hours |
| **Total** | 220 | 520 | **10.4 hours** | 260 | **6.5 hours** |

At seven hours a person, picking needs 10.4 ÷ 7 = 1.5, so 2 people. Packing needs 6.5 ÷ 7 = 0.9, so 1 person.

Three people work 08:00 to 16:30 with a 30-minute unpaid break and a 15-minute paid break. Each has 7.75 working hours.

| Person | Work | Level | Hours assigned |
| --- | --- | --- | --- |
| First picker | Picking | Experienced, 0.90 | 7.75 × 0.90 = 6.975 |
| Second picker | Picking | Competent, 0.80 | 7.75 × 0.80 = 6.2 |
| Packer | Packing | Trainee, 0.60 | 7.75 × 0.60 = 4.65 |

Picking has 13.175 hours for 10.4 hours of work, so the hours are covered. Packing has 4.65 hours for 6.5 hours of work. It is 1.85 hours short and shows 1 extra person, even though 1 is needed and 1 is assigned. The assigned person is still learning.

You could move the experienced picker to packing for part of the day if they hold the packing skill. Check first that the remaining picking hours are still enough.

### Find someone

Select a short row and press **Find cover**. Set the times and the page lists everyone qualified, most available first.

| Availability | Button |
| --- | --- |
| **On shift, nothing assigned** or on shift doing other work | **Assign** |
| **On shift for part of this time** | **Change shift** |
| **Not rostered** | **Add shift**. Take care if it also says **under 11 hours rest**. |
| **Already assigned** or **Off** | None |

Ask the person before you add a shift. The page knows the rota, not whether they are free.

## 5. Check the rota

Open **Rota checks**. Start with **Must fix**.

| Priority | Issue |
| --- | --- |
| **Must fix** | Rostered while off, no longer active, or not qualified for the assigned work |
| **Check** | Less than 11 hours rest, more than 13 hours in a day over two shifts, more than 48 hours in a week, no break in a shift over six hours, or leave to approve |
| **For information** | Over contracted hours, or nothing assigned |

Select a row and use **Open shift or absence**, **Find cover** or **Show on rota**. These checks point out things to look at. They do not prove that a rota meets employment law. For example, hours are totalled for a single calendar week.

**Weekly hours** compares the rota with contracts. A Monday to Friday week of 08:00 to 16:30 shifts, with the breaks above, is 42.5 **Rostered hours**, 40 **Paid hours** and 38.75 **Working hours after breaks and leave**. With a 40-hour contract, **Difference to contract** is 0.

## 6. Check the collections

Open **Dispatch coverage** and set **Up to** a few days ahead. This finds collections the finished rota would miss while there is still time to change it. See [follow the plan during the shift](during-the-shift.md#check-the-collections).

When everything is covered, press **Confirm week** on the rota. Shifts for people who are off stay planned.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| No forecast was created for an order type | It has had no orders in the last nine weeks. Type the figures in. |
| Hours assigned are zero but people are on shift | Assign an activity and check each person's skill and expiry date. |
| *… is off from … to …* | Change the absence, or choose someone else. |
| *… has no shift covering … to …* | The times must fall inside one shift. Change the shift first. |
| Someone is missing from the rota | Give them a team in **Employees**. |
