# Planning and labour

Design and implementation · 21 December 2026

The planner should answer three questions. How many orders will arrive? How much picking and packing must finish before each collection? Can the employees on the rota do it in time?

The starting assumptions are one warehouse timezone, one current forecast and one WMS user per employee. Forecasts cover outbound order intake. Employees can be scheduled for other work, such as receiving, even before the warehouse forecasts demand for those activities.

## Using Planning

Open **Planning → Planning overview**. Every Planning page is a normal page in the WMS page catalogue, so grants and layouts are managed with the usual controls. The default role is Superuser. Employees record their own time on the handset.

### Set up once

1. **Teams and employees.** Give each person a team; people with a team appear on the rota. Add agency workers from **Employees**. They can be rostered but have no sign-in until an administrator gives them one.
2. **Skills matrix and qualifications.** Set each person's level, and an expiry date where the skill needs renewing. The starting level factors of 0.60, 0.80, 0.90 and 1.00 are assumptions to adjust.
3. **Activities and standards.** Enter seconds per unit: 50 lines an hour is 72 seconds a line. Picking is measured in lines and packing in cartons.
4. **Workload factors.** Enter how many pick lines and cartons one order of each type needs.
5. **Order types.** Enter the normal collection time and order cut-off. Orders with no promised date, and orders still to arrive, are planned against this collection. Set the time by which work must be finished and on the dock. An order promised for a date with no time also uses it. A cut-off later in the day than the collection is for the next day's collection.
6. **Shift patterns.** Enter the times, breaks and usual activity of each shift you run. For a rota that repeats, also enter its cycle: four on, four off is 8 days in the cycle with working days 1,2,3,4, and Monday to Friday is 7 days starting on a Monday with 1,2,3,4,5. Teams on opposite shifts need a pattern each, with a different cycle start date.
7. **Employee shift patterns.** Give people a repeating pattern and the date it starts; several people can be given one at once. To move someone to another pattern, end the current one first.

### Each week

1. **Order forecast → Generate forecast** averages the last eight matching weekdays, or as many as the order type has been trading. Add an increase for a peak. Existing figures are kept unless you choose to replace them. Type over any day or hour. For a day you are closed, enter zero for every order type: orders then wait for the next day you are open.
2. **Staffing plan** turns forecast and open orders into hours and people needed each day, against the people assigned. It assumes everyone needed works at standard speed. **Late for a collection** means there are enough hours in the day but not before a collection.
3. **Employee rota → Generate shifts** adds the shifts for everyone with a repeating pattern. Running it again adds only what is missing: a shift you moved or cancelled yourself stays as you left it. It adds shifts for people on leave too, so their absence shows on the rota and in Rota checks. **Build rota** creates shifts for a whole team from a pattern. **Copy week** repeats a good week. Both skip people who are off or already rostered and say who they were. Copied and built shifts are Planned until you confirm the week. Planned shifts count as cover. **Remove shifts** undoes a mistake, or clears a closed day, for a person, a team or everyone; Generate shifts can then add them again. Copying a holiday week copies its gaps, so check the staffing plan afterwards.
4. **Rota checks** lists people rostered while off, expired qualifications, less than 11 hours between shifts, more than 48 hours in a week, long shifts with no break and leave waiting for a decision.
5. **Dispatch coverage**, looking a few days ahead, shows which collections the finished rota would miss while there is still time to change it.

### During the shift

1. **Dispatch coverage** works through each collection in time order. It counts open orders, recently overdue orders and orders still expected, and shows the picking and packing that will be late and how many extra people would fix it. The number assumes they work at standard speed for the eight hours before the collection, or from now if that is sooner. Orders more than seven days overdue, and lines waiting for stock, are listed but do not take anyone's time.
2. **Absences.** Record a sick call as approved and the cover changes at once. **Find cover** lists everyone qualified, most available first.
3. **Assignments and breaks.** Give one or more people a different activity for part of their shift. It replaces what was there and goes round their breaks. Moving a shift moves its assignments, and shortening it trims them.
4. **Working now** shows who is recorded on what, against the rota. Employees start and switch activities on the handset; supervisors can do it for a group.

### Productivity

**Employee productivity** compares completed output with recorded working time, by person, team or activity.

- A pick earns the picker their share of the order line, so two people who share a line are each credited for what they picked. A closed carton earns the person who closed it, once: moving the goods into another carton earns nothing more.
- Rostered breaks are taken out of recorded time, so nobody should stop their time for a break. **Time records** shows the hours before breaks are taken out.
- A forgotten stop is counted to the end of the shift, or for twelve hours when there was no shift. The next start closes it. Time still running up to four hours after a shift ends is treated as overtime once it is stopped on the handset. **Working now** marks forgotten stops, and its Stop button uses the shift end.
- **Time records** adds a missed period, stops one that was left open, or removes a wrong record so it can be added again correctly. **Activity log** reverses a wrong credit. Unpicking stock does not take the picker's credit away, so reverse it if the pick was a mistake.
- The original entries are always kept. **Activity log → Corrections only** lists what was corrected, when and by whom, including changes to shifts that had already finished.
- Rates are left blank until someone has 15 recorded minutes, and when most of the time was on work without a standard. Output from people with no time recorded is counted in units but left out of rates, and noted.
- The figures go by calendar day, so choose both dates to see a whole night shift.
- Receiving, putaway and other work is measured as time only. Every pick line counts the same, whatever its size or distance. Before discussing figures with someone, check their Time records. Use the figures to manage the operation and to ask questions, and do not use them alone to judge a person.

### Limits

There is one warehouse timezone and one current forecast. Loading time, holiday entitlement, pay, and public holidays are not modelled. Migration `20261221_120001` created the tables and `20261222_120001` added patterns, collections and time recording.

## Schema review

The proposed first version adds twelve tables in `wms` and two nullable fields to the existing WMS user. The seven employee and rota tables and four demand and activity tables are joined by one activity log. The coverage report is calculated from those records.

| Design choice | Reason |
|---|---|
| Store the current standard on `labour_activities` | Each activity already defines its work unit. A single positive `seconds_per_unit` value beside it is sufficient for the current plan. Editing it recalculates the plan immediately. If a site needs to enter next month's rate in advance or reproduce an earlier rate, retain a separate effective-dated `labour_standards` table from the outset. |
| Keep `labour_workload_factors` | This is a many-to-many relationship. A type generates several activities and an activity serves several types. Keeping the factor here means a change in pick speed is entered once, while changes to wholesale basket size affect wholesale alone. |
| Keep shifts, shift blocks and absences separate | A shift supplies the time. Blocks divide it between activities and breaks. Approved leave can span several shifts or exist before any shift is entered. Combining all three would need conditional parent, status and overlap rules. Paid and unpaid breaks already fit inside the block table. |
| Keep teams, skill definitions and user qualifications | A team can be renamed or retired centrally. A qualification can be shared across activities and can expire for one employee. Existing WMS roles govern access and can be checked independently. |

## Entity relationships

The first two views share `labour_activities`. The existing `public."user"` is labelled `user`. `reason_codes` is also an existing WMS table. The remaining entities are proposed tables in `wms`. At a line end, a circle means optional, a bar means one and a crow's foot means many.

### Employees, qualifications and the rota

```mermaid
erDiagram
    labour_teams |o..o{ user : groups
    user ||--o{ user_labour_skills : holds
    labour_skills ||--o{ user_labour_skills : identifies
    labour_skill_levels ||..o{ user_labour_skills : rates
    labour_skills |o..o{ labour_activities : qualifies_for
    user ||..o{ labour_shifts : works
    user ||..o{ labour_absences : takes
    reason_codes ||..o{ labour_absences : categorises
    labour_shifts ||..o{ labour_shift_blocks : contains
    labour_activities |o..o{ labour_shift_blocks : assigned_in

    user {
        int id PK
        int team_id FK "optional"
        decimal contracted_weekly_hours "optional"
    }
    user_labour_skills {
        int user_id PK, FK
        text skill_code PK, FK
        smallint level FK
        date valid_until "optional"
    }
    labour_skill_levels {
        smallint level PK
        text label
        decimal productivity_factor
    }
```

Each user can belong to one team and hold multiple skills. An activity block references one activity. A break block leaves that reference empty. An absence belongs directly to a user so it can be entered before the rota exists.

### Forecast, activities and work standards

```mermaid
erDiagram
    order_types ||..o{ order_forecast : forecasts_arrivals_for
    order_types ||--o{ labour_workload_factors : generates_work_for
    labour_activities ||--o{ labour_workload_factors : measured_by

    order_types {
        text code PK
        text name
        boolean active
    }
    order_forecast {
        text order_type_code FK
        date planning_date
        timestamptz hour_start_at "empty for a daily total"
        decimal expected_orders
    }
    labour_workload_factors {
        text order_type_code PK, FK
        text activity_code PK, FK
        date effective_from PK
        decimal units_per_order
    }
    labour_activities {
        text code PK
        text work_unit
        decimal seconds_per_unit "current standard"
        text required_skill_code FK "optional"
    }
```

### Recorded work

```mermaid
erDiagram
    user ||..o{ user_activity_log : performs
    labour_activities |o..o{ user_activity_log : classifies
    user_activity_log |o..o{ user_activity_log : corrects
```

The diagrams show selected fields. The forecast stores arrivals, the workload factor converts orders into activity units, and the activity supplies the time per unit. Historical intake matches the existing `orders.order_type` text to `order_types.code` for reporting. The proposal adds no foreign key to existing orders.

## Employees and the rota

Use the existing WMS user as the employee identity. Add nullable `team_id` and `contracted_weekly_hours` to `public."user"`. A zero-hours contract can be recorded as zero. A null value means the hours are unknown or inapplicable. Each agency employee who appears on the rota needs their own user. Retain the user when they leave so past shifts and tasks still refer to the same person.

All proposed tables below are in `wms`. Columns ending in `_id` or `_code` reference their named master unless described otherwise.

| Table | Key and main columns | Meaning |
|---|---|---|
| `labour_teams` | `id` PK, `name`, `active` | The employee's usual team. A team provides a default grouping on the rota. Employees can work across teams. |
| `labour_skills` | `code` PK, `name`, `active` | A qualification such as picking or reach-truck operation. |
| `labour_skill_levels` | `level` PK, `label`, `productivity_factor` | Shared level definitions. The positive decimal factor multiplies the activity’s standard output rate. A factor of 1.00 represents the standard. |
| `user_labour_skills` | PK `(user_id, skill_code)`, `level` FK, optional `valid_until` | One current level for this employee in this skill. A dated qualification counts through that local date. |
| `labour_shifts` | `id` PK, `user_id`, `starts_at`, `ends_at`, `status` | A concrete period on the rota. Use planned, confirmed or cancelled. Keep confirmed capacity separately identifiable. |
| `labour_shift_blocks` | `id` PK, `shift_id`, `starts_at`, `ends_at`, `kind`, optional `activity_code` | One activity assignment, paid break or unpaid break. Activity blocks require an activity. Time between blocks is available for assignment. |
| `labour_shift_patterns` | `code` PK, `name`, `start_time`, `end_time`, `activity_code`, break times | A shift the site runs regularly, used to build a rota. Shifts keep no link to the pattern, so changing it affects future builds only. |
| `labour_absences` | `id` PK, `user_id`, `starts_at`, `ends_at`, `reason_code` FK, `status` | Use existing WMS reason codes linked to a LABOUR_ABSENCE context. Start with Holiday, Sickness and Other. On entry validate that the code and its context link are active. Requested, approved and cancelled states allow leave to be recorded before a shift exists. Only approved time reduces capacity. |

Every shift, block and absence has a positive duration, with an inclusive start and exclusive end. Use timezone-aware timestamps. Active shifts cannot overlap for one person. Blocks must sit within their shift and cannot overlap. Approved absence takes precedence over any overlapping block. Subtract the union of unavailable intervals so a break during leave is deducted only once.

The weekly rota can show contracted hours, rostered hours, paid scheduled hours and productive minutes independently. For example, an eight-hour shift with a 30-minute unpaid break and a 15-minute paid break gives 7½ paid scheduled hours and 7¼ hours available for work before absence. Holiday entitlement balances and clocked attendance are separate future requirements.

## Order intake and work content

| Table | Key and main columns | Meaning |
|---|---|---|
| `order_types` | `code` PK, `name`, `active`, `order_cutoff`, `dispatch_time`, `weekend_dispatch` | Shared codes such as ECOM and WHOLESALE, corresponding to `orders.order_type`, and when they normally leave. |
| `order_forecast` | `order_type_code`, `planning_date`, nullable `hour_start_at`, `expected_orders` | One expected arrival count for a type and either a local day or one actual hour within that day. |
| `labour_activities` | `code` PK, `name`, `work_unit`, optional `seconds_per_unit`, optional `required_skill_code`, `active` | A schedulable activity and its current standard, e.g. PICK at 30 seconds per line. Rota-only activities can leave the rate unset. Keep the work unit stable once factors use it. |
| `labour_workload_factors` | PK `(order_type_code, activity_code, effective_from)`, `units_per_order` | The expected quantity of activity generated by one order of this type. Fractional factors are valid. |

The forecast has one grain per order type and day. A daily entry can be split into hourly rows, using historical arrival shares or a planner's distribution. Replace the daily row and its split atomically, preserve the total, and enforce uniqueness for both grains. After splitting, the daily figure is the sum of the hours. A daily-only entry supports day-level staffing estimates and is marked **awaiting hourly split** for cut-off planning. Hourly keys are timezone-aware instants so the repeated local hour in autumn is distinguishable.

A simple first forecast is the mean order intake for the same weekday over recent complete weeks, grouped by order type. Count arrivals from `orders.creation_date`. Include genuine zero-volume periods. Derive the hourly shares from the same history. Flag missing history and unmatched or blank order types so the planner can see how much volume remains unclassified. Introduce the order-type master on the planning side first so existing order integrations can keep writing their current values.

For each arrival bucket, multiply **orders × units per order × seconds per unit ÷ 60** to get required minutes. Use the factor effective on the planning date and the activity's current standard. Keeping the two inputs separate lets a planner explain a change in basket size independently of a change in picking speed. Historical order lines can inform lines per order. An activity without a factor for a type generates no demand for that type. A type without any workload setup, or a factor referencing an activity without a standard, produces an incomplete-plan flag.

## When picking and packing are due

For an actual order, use the existing nullable `orders.ship_by_date` as the latest promised dispatch instant. It is already a timezone-aware datetime. If the assigned shipment has a journey, also consider `journeys.planned_departure`. Use the earlier known instant as the outer bound for dispatch and flag a booked departure later than the promise. Picking, packing and any loading must fit before dispatch. The sequence and remaining work determine when picking must start.

Forecast arrivals have no individual order promise. Count their expected work in labour demand. Attribute it to a deadline only where the outbound plan identifies an applicable departure, and label that attribution as estimated. Otherwise show the minutes as deadline unconfirmed. Apply the same unknown-deadline treatment to an actual order with neither a promise nor a booked departure.

To combine actuals and forecast during the day, count each arrival against its type and intake bucket. For an open bucket, the remaining forecast is the greater of zero and forecast minus arrivals. A closed bucket has zero future arrivals. Add outstanding actual work once, including work carried over from previous days. Completed or cancelled work consumes no future capacity. An order that has finished picking can still contribute packing demand.

## How the coverage calculation works

Work becomes available as orders arrive. For forecasts, assume arrivals are evenly distributed within each hour. An employee contributes the minutes of their assigned activity that overlap the working interval, after leave, breaks and skill checks. Keep qualified but unassigned employees visible in one shared pool. Home team and additional skills do not multiply their capacity.

Each matrix cell holds the employee’s level for that skill. A blank cell means no qualification row. The matrix can read its labels from `labour_skill_levels`. Start with a shared scale across skills and configure the factors explicitly. Skill expiry or a missing required qualification gives zero eligible capacity. An activity with no required skill uses a factor of 1.00.

For each eligible assignment, **standard minutes covered = available assigned minutes × productivity factor**. Compare that with the workload in standard minutes. Apply the factor only to capacity. Rostered and paid hours keep their clock-time values. For example, a picking style with a standard of 50 lines/hour uses 72 seconds/line. At level 3 with a configured factor of 0.90, an employee is planned at 45 lines/hour, or 90 lines over two uninterrupted assigned hours. This is a planning estimate. Actual output can be measured separately.

Carry unfinished work forward, serving the earliest deadline first within each activity. Release packing work progressively as orders or estimated fractions of a forecast batch finish picking. Check at actual cut-offs and shift boundaries as well as on the hour. The first readout should show **work minutes due, qualified assigned minutes, minutes projected late, and employees available to help**. Surplus is assigned time left idle after eligible work is exhausted. Show missing coverage assumptions alongside the result.

### Worked example

Assume 120 ecommerce orders arrive between 10:00 and 11:00. Each generates 2.5 pick lines at 30 seconds per line and one carton at 60 seconds per carton. Before the orders arrive, the forecast gives 150 picking minutes and 120 packing minutes. When they arrive, suppose they all have a 17:00 ship-by time and are booked on a 16:30 departure. The plan uses 16:30 as the latest possible dispatch. A picker at the 1.00 factor assigned from 13:00 to 15:00 covers 120 of the 150 picking minutes. Another 30 standard minutes of picking capacity are needed, early enough for the packer and loader to finish before departure.

## Actual work and productivity

Use one append-only `wms.user_activity_log` for recorded user actions. The activity catalogue, employee identity and work units are shared with planning. A rota block describes an intention. The log records what happened, including work outside the assignment.

| Fields | Meaning |
|---|---|
| `id` PK, `occurred_at`, `user_id` FK | The time and authenticated employee performing the action. Unattributed or automated outcomes can remain in the operational source until attribution is available. |
| `event_type`, nullable `activity_code` FK | The concrete action, such as CARTON_CLOSED, and its labour activity, such as PACK. Scans and exceptions can provide context without earning output. |
| `source_type`, `source_id`, unique `event_key` | Reference to the operational record and stable identity of this occurrence across retries. Several legitimate actions may affect one source record. |
| Nullable `quantity_delta`, `standard_seconds_per_unit`, `productivity_factor` | For credited output, the signed quantity in the activity's unit and the applicable standard and skill factor at execution. Missing standards or factors leave the corresponding comparison unknown. |
| Nullable `session_ref`, `corrects_event_id` | Pair start/end or pause/resume events for measured time. Link corrections to original credit. |

Make the outcome and its credit durable together on commit. Choose one credit point per measured unit across handset, web and batch entry points. For PACK measured in cartons, credit one successful first close. Retrying close, printing a label or generating inventory movements gives no additional carton. For PICK measured in lines, each confirmed pick earns its share of the line, so a complete line totals one however many people picked it. Keep unattributed output visible at team level. Record corrections with the original rate and a reference to the credit being adjusted.

Start with completed quantities and earned standard minutes. For a true hourly productivity measure, capture explicit work intervals, including pauses for breaks, reassignment or indirect work. Time each employee once across overlapping devices and leave incomplete intervals flagged. Task assignment, time between scans and scheduled hours alone cannot establish time spent working. Where only rostered hours are available, label the result output per scheduled hour.

For 90 lines over two measured hours, with a standard of 50 lines/hour and a level factor of 0.90, actual throughput is 45 lines/hour. The employee earns 108 standard minutes, achieving 90% of the activity standard and 100% of their level-adjusted expectation. For changing assignments or levels, calculate expected output per measured interval using the rate and factor applicable then. Snapshot these at interval start or resume. Aggregate standard minutes across unlike activities and compare with the sum of interval minutes weighted by their factors. Show indirect time, missing measurements and exceptions alongside measured work.

Pilot one complete carton close and its replay first. The existing packing close already has a carton replay key, but its actor can identify a serial override approver. Capture the performing employee separately. The existing pick-step service takes a user ID and supports partial quantities. Inventory movements and integration events remain useful for tracing the operational outcome. Review discrepancies before using actuals to revise a standard or a skill level.

## Future agent use

Expose the same derived coverage to a supervisor and an agent. For each shortfall return the deadline, affected order type and activity, rate assumptions, current assignments and eligible unassigned employees. An agent can then explain or simulate moving a shift block and recompute both affected activities. The source records remain the forecast, standards and rota. Forecast versioning, a task-level optimiser and a separate store of AI decisions can wait for a concrete use case.
