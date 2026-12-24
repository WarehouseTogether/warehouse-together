# Source allocation and task creation

Generation reserves source stock before it creates a task. Other work cannot take that stock while the task is waiting. This guide explains where the stock comes from, how tasks are split and what happens when there is not enough. It is for administrators and shift managers.

## Source locations

With no allocation template, the system searches locations whose type is marked **Replenish From**. It prefers the earliest expiry date, then the oldest stock.

It leaves out:

- stock already reserved for other work or held pending a count;
- locations with an OUT lock;
- stock in a blocked condition;
- stock that belongs to another owner; and
- the destination itself.

To make a storage area available as a source, open **Configuration → Locations → Location Types** and mark its type **Replenish From**.

## Allocation templates

A template replaces the default search with your own ordered steps. Use one when, for example, you want to empty part pallets first or use one area before another.

1. An administrator prepares the search rules in **Admin → Selection Rules → Allocation Search Rules**.
2. They put the rules in order in **Admin → Selection Rules → Allocation Templates**.
3. They enter the template's ID in `allocation_template_id` on the generation job in **Admin → Scheduler**.

Each rule returns stock in the order it should be used. If one source is not enough, the system goes on to the next. Every step must point to an active rule. If a rule fails, no task is created without a source.

## Resulting tasks

The system creates one task header for each separate source location and container. Lines from the same source and container for the same request stay together under one header.

| Demand is met from | Task headers |
| --- | --- |
| One location, loose stock | 1 |
| One location, two lots | 1, with two lines |
| One location, two containers | 2 |
| Two locations | 2 |

Each line records the source location, source container if there is one, destination, planned quantity and the reserved stock. Headers for the same request share a reference. It begins `REPLEN_MIN_MAX_` or `REPLEN_DYNAMIC_`.

Different workers can take different headers at the same time. Finishing, shorting or releasing one does not change the others.

### Worked example

A pick location needs 50 units. Reserve holds:

| Source | Free | Expiry |
| --- | --- | --- |
| `R01`, loose | 20 | March |
| `R02`, container `LPN-7` | 25 | April |
| `R03`, loose | 40 | May |

The default search takes 20 from `R01`, 25 from `R02` and 5 from `R03`. That makes three headers with one reference. 20 + 25 + 5 = 50, and `R03` still has 35 free.

Tasks are released by default, so workers can take them at once. An administrator can create them as `PLANNED` instead if someone should check them first.

## When there is not enough stock

| Situation | What happens |
| --- | --- |
| Some of the stock is available | A task is created for that part. The rest is not covered yet. |
| None is available | The request is marked `FAILED` and waits. It is tried again when stock changes. |
| The rule or template is wrong | The request is marked `ERROR` until an administrator fixes the setup or retries it. |

The system never reserves stock that is already reserved for something else. Check waiting requests on **Pick → Allocation → Allocation Queue**.

## Operational implication

Reserving stock does not move it. The destination quantity changes only when a worker completes the [task](../execution/single-step-replenishment.md).

Because the stock is reserved, moving it by hand in the meantime can be refused or can leave the task pointing at the wrong place. Ask the supervisor to deal with the task first.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| Reserve stock is visible but not used | Check the location type, lock, condition, owner and reservations. |
| Newer stock is used first | Check the expiry dates. Expiry comes before age. If you use a template, check the rule's order. |
| Too many small tasks | Combine part containers in reserve, or use a template that prefers full containers. |
| The request is in `ERROR` | An administrator checks the template and its rules. |

## Related guides

- [Min/max replenishment](min-max-replenishment.md)
- [Dynamic demand replenishment](dynamic-replenishment.md)
- [Replenishment overview](../README.md)
