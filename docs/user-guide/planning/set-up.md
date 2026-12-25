# Set up planning

A shift manager or planner does this once, then keeps it up to date. Work in the order below, because later steps use earlier ones. All the pages are under **Planning**.

## Before you start

Gather these figures:

- the order types your orders use, and when each normally leaves
- average pick lines and cartons for one order of each type
- how long a line takes to pick and a carton takes to pack at a steady, safe pace
- shift times and breaks
- who can do what, and when any certificates expire

Your own measurements are better than a guess. Until you have them, treat the plan as a rough guide.

## 1. Teams and employees

1. Open **People & skills → Teams** and press **Add**. Enter a **Code** and **Name**.
2. Open **Employees**. Everyone with an active sign-in is already listed.
3. Select a person and press **Edit**. Choose their **Team** and enter their **Contracted weekly hours**.

People with no team are left off the rota unless they have a shift, an absence or a shift pattern. Weekly hours must be between 0 and 168. Leave them blank if there is no contract to compare with.

### Agency workers

Press **Add agency worker** and enter a **Name**, **Team** and optional **Weekly hours**. They can be rostered and have time recorded for them, but they cannot sign in.

Picks and cartons are credited to the person who is signed in. An agency worker needs their own sign-in to use the handset and to have output credited to them. Ask an administrator to arrange it; see [users and roles](../admin/users-and-roles.md).

## 2. Skills and levels

1. Open **Planning setup → Skills** and add each skill, such as picking or reach truck.
2. Open **Skill levels** and check the productivity factors.
3. Open **People & skills → Skills matrix**. Choose a level for each person and skill, then press **Save**.
4. Open **Qualifications** to add a **Valid until** date where a skill must be renewed. The person is qualified up to and including that date.

| Level | Name | Factor as installed |
| --- | --- | --- |
| 1 | Trainee | 0.60 |
| 2 | Competent | 0.80 |
| 3 | Experienced | 0.90 |
| 4 | Trainer | 1.00 |

A factor of 0.80 means an hour of that person's time covers 0.8 hours of standard work. These are starting values, not measurements. Change them to suit your site.

Setting a person to **Untrained** in the matrix removes the qualification and its expiry date. Changing the level keeps the date. **Qualifications** marks a skill as **Expires within 30 days** or **Expired**.

## 3. Activities and standards

Open **Planning setup → Activities and standards**. **Picking** and **Packing** are already there and cannot be deleted, but they have no standard time until you enter one.

| Field | What to enter |
| --- | --- |
| **Work unit** | What is counted. Picking uses `LINES` and packing uses `CARTONS`. |
| **Seconds per unit** | The standard time. Divide 3,600 by the units an hour. |
| **Skill needed** | Only people who hold it can be assigned. Leave blank if anyone can do the work. |
| **Counts as** | **Picking**, **Packing** or **Other work**. |

For example, 50 lines an hour is 3,600 ÷ 50 = 72 seconds a line. 40 cartons an hour is 90 seconds a carton.

Add other work, such as receiving, so it can go on the rota. You can leave its standard blank. If you run two styles of picking, add an activity for each and choose **Picking** under **Counts as**.

Changing a standard changes the plan at once. Output already recorded keeps the standard that applied when it was earned.

## 4. Order types

Open **Planning setup → Order types**. Check the list and press **Add** for any that are missing. A new type arriving on an order is not added for you. The **Code** must match the order type on incoming orders exactly.

| Field | What it does |
| --- | --- |
| **Normal collection time** | When these orders usually leave. Enter the time the work must be finished and on the dock. |
| **Order cut-off** | Orders after this time leave on the next collection. Blank means the collection time. |
| **Collections at weekends** | Untick it if these orders do not leave on Saturday or Sunday. |

The plan chooses a collection for each open order like this:

- An order with a ship-by date and time uses that date and time.
- An order with a date but no time uses that day's normal collection.
- An order with no ship-by date uses the first normal collection after its cut-off.
- If its shipment is on a journey that leaves earlier, the journey's planned departure is used.

A cut-off later than the collection is for the next day. With a 20:00 cut-off and a 17:00 collection, an order received on Monday at 18:00 leaves on Tuesday at 17:00. An order received on Monday at 21:00 leaves on Wednesday.

With no collection time and no ship-by date, the order is listed as **No dispatch date**.

## 5. Workload factors

Open **Planning setup → Workload factors** and press **Add**. Enter one row for each order type and activity.

| Order type | Activity | Units per order | From |
| --- | --- | --- | --- |
| Next day | Picking | 2 | 4 January |
| Next day | Packing | 1 | 4 January |
| Wholesale | Picking | 6 | 4 January |
| Wholesale | Packing | 3 | 4 January |

These are example figures. If orders are about to get bigger, add a new row with a later **From** date. The old row applies until then.

Orders already in the system use their real number of lines for picking. Factors are used for their packing, and for all the work on orders still to arrive.

## 6. Shift patterns

Open **Planning setup → Shift patterns** and press **Add**. Enter the times in 24-hour form. An end time earlier than the start means the next day.

| Field | Notes |
| --- | --- |
| **Activity** | The work people on this shift normally do. |
| **Unpaid break**, **Paid break** | One of each at most, with a start time and 1 to 240 minutes. Both must be inside the shift and must not overlap. |
| **Cycle starts on**, **Days in cycle**, **Working days in cycle** | Fill in all three for a rota that repeats. Leave all three blank for a one-off template. |

A pattern without a cycle can be used with **Build rota** but cannot be given to someone as a repeating pattern. Add any extra breaks afterwards in **Assignments and breaks**.

### Monday to Friday

Enter a Monday in **Cycle starts on**, `7` days in the cycle and working days `1,2,3,4,5`.

### Four on, four off

In this example, two teams share a 06:00 to 18:00 day shift. Each team needs its own pattern because their cycles start on different dates.

| Field | Team A | Team B |
| --- | --- | --- |
| **Starts** / **Ends** | 06:00 / 18:00 | 06:00 / 18:00 |
| **Unpaid break** | 12:00 for 60 minutes | 12:00 for 60 minutes |
| **Cycle starts on** | Monday 4 January 2027 | Friday 8 January 2027 |
| **Days in cycle** | `8` | `8` |
| **Working days in cycle** | `1,2,3,4` | `1,2,3,4` |

| Dates | Team A | Team B |
| --- | --- | --- |
| 4 to 7 January | Working | Off |
| 8 to 11 January | Off | Working |
| 12 to 15 January | Working | Off |
| 16 to 19 January | Off | Working |

Every day has one team. Each shift is 12 hours, or 11 paid hours after the unpaid break. A calendar week contains three or four shifts, so paid hours are 33 or 44. Over eight weeks there are 28 shifts and 308 paid hours, an average of 38.5 a week.

For night cover, add two more patterns starting at 18:00 and ending at 06:00.

## 7. Give people a pattern

1. Open **People & skills → Employee shift patterns** and press **Assign shift pattern**.
2. Choose one or more **Employees**, the **Shift pattern** and the **From** date. Leave **Through (inclusive)** blank to carry on until you end it.
3. Press **Save**. This does not add any shifts yet; do that with [Generate shifts](forecast-and-rota.md#add-shifts-from-repeating-patterns).

A person can have one pattern at a time. To move them, select the current row, press **End or extend**, enter its last day and save. Then assign the new pattern from the next day. Shifts already on the rota are not removed, so take off any that no longer apply.

## Check the setup

1. Enter a small forecast for tomorrow and roster one picker and one packer.
2. Open **Staffing plan**. It should show hours needed and assigned for **Picking** and **Packing**.
3. Work out one row by hand using the [worked example](forecast-and-rota.md#worked-example-from-orders-to-people).

| What you see | What to do |
| --- | --- |
| **Set up standards** | A standard or workload factor is missing. Check every order type in the forecast. |
| **No dispatch date** | Enter a **Normal collection time** for the order type. |
| *… is not qualified for …* | Add the skill, or renew its **Valid until** date. |
| *This employee already has a shift pattern on those dates* | End the previous assignment first. |
| *Breaks must fall inside the shift* | Correct the break start time or length. |
| *This activity is used by …* when deleting | Untick **Active** instead. Its history is kept. |

## Next

[Plan the forecast and rota](forecast-and-rota.md).
