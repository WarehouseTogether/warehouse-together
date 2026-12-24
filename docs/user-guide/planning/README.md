# Planning people and work

Planning compares the orders you expect with the people on the rota. It answers three questions:

1. How many orders will arrive, and how much picking and packing do they need?
2. Are enough qualified people assigned each day?
3. Will the work be finished before each collection leaves?

It also records what people work on, so you can compare output with a standard time.

## Who uses it

| Person | What they do |
| --- | --- |
| Shift manager or planner | Keeps the forecast and rota, follows the shift and corrects time records. |
| Operator | Records their own time with **Start or Stop Activity** on the handset. |
| Administrator | Decides who can open the Planning pages and creates sign-ins. |

As installed, the **Planning** pages are open to the Shift Manager and Superuser roles. Operators do not see them, so they cannot look up their rota, request leave or see their own productivity figures here. The handset shows an operator the shift they are on, or one that starts within the hour. An administrator can change page access; see [pages](../admin/pages.md).

Anyone who can open Planning can see people's names, hours, absence reasons and productivity. Give access only to people who need it.

## The pages

| Folder | Page | Use it to |
| --- | --- | --- |
| **Planning** | **Planning overview** | See today, or another day, on one screen. |
| **Demand & cover** | **Order forecast** | Enter or generate expected orders. |
| | **Staffing plan** | Compare hours and people needed with those assigned. |
| | **Dispatch coverage** | See which collections will be late. |
| | **Open orders** | List the orders behind the plan and the work left on each. |
| | **Forecast accuracy** | Compare past forecasts with orders received. |
| **Rota** | **Employee rota** | Add, move and confirm shifts. |
| | **Assignments and breaks** | Say who does what, and when. |
| | **Rota checks** | Find problems in the rota. |
| | **Find cover** | List qualified people, most available first. |
| | **Absences** | Record leave and sickness. |
| | **Weekly hours** | Compare rostered hours with contracts. |
| **Productivity** | **Employee productivity** | Compare output with recorded time. |
| | **Working now** | Compare recorded activity with the rota. |
| | **Time records** | Add, stop or remove periods of time. |
| | **Activity log** | See the entries behind the figures and reverse a wrong credit. |
| **People & skills** | **Employees**, **Teams**, **Skills matrix**, **Qualifications**, **Employee shift patterns** | Keep details of people. |
| **Planning setup** | **Shift patterns**, **Order types**, **Activities and standards**, **Workload factors**, **Skills**, **Skill levels** | Keep the figures the plan is built from. |

## Planning overview

Choose a **Day** at the top. The page refreshes every 60 seconds while it is open.

| Card | What it shows |
| --- | --- |
| **People needed and assigned** | People needed, assigned and extra for each activity, at seven working hours a person. |
| **Collections at risk** | Overdue work, and collections that will leave without some of their work. |
| **Orders still expected** | Forecast orders for the day that have not arrived. |
| **Rota problems, next 7 days** | The number of rota checks to fix or look at. |
| **Who is off** | People with approved absence on the day. |
| **Rota problems to fix** | The first eight of those rota checks. |

Select the arrow on a card to open the full page.

## How the pieces fit together

- A **forecast** gives the orders expected for each order type.
- A **workload factor** turns one order into pick lines and cartons.
- A **standard** turns each line or carton into seconds of work.
- An **order type** says when the work must be finished.
- The **rota** says who is there, and **assignments** say what they are doing.
- A person's **skill level** adjusts how much work their time covers.

A shift with nothing assigned gives no cover. A person with no qualification for an activity gives no cover for it either.

## Where to start

1. [Set up planning](set-up.md) once, and keep the figures up to date.
2. [Plan the forecast and rota](forecast-and-rota.md) each week.
3. [Follow the plan during the shift](during-the-shift.md).
4. [Record time and review productivity](time-and-productivity.md).

## Limits

- Forecasts cover customer orders only. Goods in, putaway and other work can be put on the rota, but the system does not forecast how much there will be.
- Loading is not planned. Allow for it when you set the collection time.
- There is one forecast and one warehouse time zone. You cannot save alternative versions of a plan.
- Pay, holiday allowance and public holidays are not worked out.
- Each person has one team. They can be assigned any activity they are qualified for.
- Planning does not hand out warehouse tasks. Assigning someone to picking does not give them a pick; see [run a shift](../daily-checks.md#move-work-between-people).
