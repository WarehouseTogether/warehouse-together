# Monitoring

Administrators use three pages to check the system and find out what happened.

| Page | Use it for |
| --- | --- |
| **Admin → Operations** | Is anything unavailable, late or wrong? What happened to this stock? |
| **Admin → Handheld Sessions** | Who is on a handset, and is anyone stuck? |
| **Admin → Logs** | The technical detail behind an error. |

Supervisors follow the warehouse work itself with the [daily checks](../daily-checks.md) and [dashboards](../dashboards-and-reports.md).

## A daily check

This takes a few minutes before the shift starts.

1. Open **Operations**. Look for a red or amber message at the top.
2. Read the exceptions on **Overview** and pass each one to someone.
3. Clear anything under print delivery.
4. Open the **Scheduler** tab and check that recent runs succeeded.
5. Once a day, run the checks on **Integrity**.

## Operations

The page refreshes every minute while it is open on your screen.

| Message | Meaning |
| --- | --- |
| Red, **Unavailable** | The warehouse data, scheduler, handset server or history storage cannot be reached. |
| Amber, **Check scheduled work** | A job is overdue, failing, has run for more than 10 minutes, or found a problem. |

This page does not send an alert. Someone has to look at it, or your own monitoring must watch the server.

### Overview

The figures at the top count open orders, active waves, open tasks, orders awaiting allocation, orders short of stock and open inspections. The exceptions below them show up to 10 references each:

- orders past their ship-by time;
- tasks in progress that were created over an hour ago;
- inspections open for over an hour;
- allocation waiting for over an hour, processing for over 30 minutes, or in error.

An exception is a reason to look, not proof of a fault. A large pick can take more than an hour. Links lead to **Problem orders**, **Diagnose and recalculate statuses** and **Handset recovery**. [Exception handling](../../warehouse-processes/exceptions.md) explains what to do with each one.

Print delivery lists failed and slow print jobs. See [labels and printers](labels-and-printers.md#when-it-is-not-clear-whether-a-label-printed).

### Integrity

Press **Run checks**. The checks read the database and change nothing. Each rule shows a count and up to 25 examples.

| Rule | What it finds |
| --- | --- |
| Stock reserved above on-hand | More is reserved than exists. |
| Order line shipped and reserved above demand | An order may be sent too much. |
| Container in multiple locations | One licence plate is recorded in two places. |
| Serial stock with invalid quantity | A serial number is recorded with a quantity other than one. |
| Open task quantity above allocation | A task asks for more than was reserved. |
| Open pick linked to a released allocation | A pick has lost its reservation. |
| Open inspection on allocatable stock | Stock being inspected could still be picked. |

Zero is the normal result. If a rule finds something, note the references, stop work on that stock and check it on the floor. Correct it with a count, move or adjustment, never by editing the database. The last rule may be how your site works: starting an inspection does not hold stock by itself.

### Scheduler and Integrations

**Scheduler** shows the last 20 runs of each job; see [scheduled jobs](scheduled-jobs.md). **Integrations** shows the last 24 hours of requests from other systems when you press **Load activity**, along with the latest 25 API key failures. Repeated failures usually mean an old or mistyped key.

### Stock trace

Use this to answer "where did it go?".

1. Choose the kind of reference: inventory, serial, lot, receipt, container, product, transaction, request, order or shipment.
2. Enter the exact reference. Part of a reference finds nothing.
3. Press **Find movements**.

You see up to 100 movements with the time, type, item, location, container, receipt, units and operator, and up to 100 shipment lines. The search covers every stock owner.

For example, a customer reports a fault in lot `L-204`. Trace the lot. The movements might show 40 units received, 24 moved to a pick face, 24 picked and 16 still in reserve. The shipment lines name the orders that took the 24. Put the 16 on hold using [stock conditions](../../warehouse-processes/inventory/stock-conditions.md) before you do anything else.

If there are more than 100 movements, use a narrower reference or open the inventory transaction log from the link.

## Handheld sessions

**Handheld Sessions** lists each operator on a handset and the process they are in. It refreshes every 3 seconds. Search by operator or process, then select a session.

- **Current screen** shows what the operator sees.
- **Activity timeline** shows each earlier step. Use **Previous event** and **Next event** to go through them.
- **Technical details** shows the requests behind a step.

The view is read-only. It shows what was submitted, not what someone typed and did not send. History is kept for 14 days as installed, up to 100,000 events.

**Detailed logging · 15 min** records more about one session while you repeat a fault. It turns itself off.

### Help with a stuck handset

1. Ask the operator what they were doing and where the goods are.
2. Ask them to reconnect first. A dropped connection normally [resumes where it stopped](../handset-operations.md#reconnecting-and-resuming).
3. Look at the last steps to see what was saved.
4. Press **Reset to menu** to end the process and return the handset to its menu. Use **End session** only if they must sign in again.
5. Check the stock and the task before the operator starts again.

A reset loses anything not yet submitted and releases tasks assigned to the operator. Work already saved stays saved. Stock on their equipment or in a container stays there, so someone must finish moving it. If the system cannot tell whether the last request was saved, it asks you to check and write down what you found, in at least 10 characters.

## Logs

1. Open **Admin → Logs** and choose the **Service**.
2. Choose a level, such as errors only, and search for a word from the message.
3. Choose 50 to 500 entries and press **Apply**.
4. Open an entry for its time, source and full error.

Each log starts a new file at 10 MB and keeps five old ones, so old entries disappear. Copy what you need while you investigate. Logs may contain order and user details, so take care where you send them.

## Which page answers your question

| Question | Start here |
| --- | --- |
| Why is this order not picking? | [Exception handling](../../warehouse-processes/exceptions.md) |
| Who moved this pallet? | **Operations → Stock trace**, by container |
| Did last night's jobs run? | **Operations → Scheduler** |
| Did the other system's request arrive? | **Operations → Integrations**, then **Logs** |
| What did the operator see? | **Handheld Sessions** |
| A page shows an error | **Logs**, for the web service at that time |

## Related guides

- [Troubleshooting](../../operations/troubleshooting.md), for services that will not start
- [Backup and rollback](../../operations/backup-and-rollback.md)
