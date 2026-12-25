# Configure directed putaway

Directed putaway suggests a destination after the operator scans the stock. It uses a **directed move rule**, which is a short SQL query that returns a location. The rule does not create a task or move stock. The operator still scans the destination, and the normal movement checks still apply.

This guide is for administrators who can write SQL. Operators should read [Putaway](README.md).

## Configure the search rule

Open **Admin → Selection Rules → Directed Move Rules**. Only administrators can see it. Use **New Rule**, **Edit** and **Deactivate**.

| Field | What to enter |
| --- | --- |
| **Code** | A unique code. This is the value you put in the handset process. |
| **Description** | What the rule does |
| **Subject Type** | **Either (container or inventory)**, **Container only**, or **Inventory only** |
| **Timeout (ms)** | From 100 to 10000. The default is 1500. |
| **Active** | Only active rules are used |
| **SQL Query** | The search |

The query must:

- be a single `SELECT`, or `WITH ... SELECT`, with no semicolon and no statement that changes data;
- return a column called `location_id`, with the best location first;
- use `:container_id`, `:inventory_id`, or both, to find out what is being moved. The one that does not apply is null.

What each process sends:

| Process | Sends | Choose a subject type of |
| --- | --- | --- |
| Put Away LP and other container moves | `container_id` | **Container only** or **Either** |
| Move Loose | `inventory_id` | **Inventory only** or **Either** |

A rule with the wrong subject type fails when the handset uses it. Both processes suggest the first location returned.

### Test it

Save the rule, then use **Test Rule** on the same page. Choose whether to test with a container or inventory, enter the ID, and run it. The result shows the proposed location and up to four others. The test uses the **saved** rule, so save your changes first. It does not move anything.

Test at least a normal container, one with no suitable location, and one for each special case in your query.

## Enable the rule on a handset process

1. Open **Admin → Handset Apps** and open the settings of the process.
2. Set `directed_search_rule` to the exact rule code. Leave it blank for no suggestion.
3. Set `directed_override_behavior`:

| Value | When the operator scans a different valid location |
| --- | --- |
| `force_suggested_location` | It is refused. The suggested location is required. |
| `allow_override_with_warning` | The operator must confirm it. This is the default. |
| `allow_override_without_warning` | It is accepted |

4. Save, then try one move on a handset.

### When there is no suggestion

| Situation | Put Away LP | Move Loose |
| --- | --- | --- |
| The rule finds no location | The operator enters a location | The operator enters a location |
| The rule fails or times out | The operator enters a location | The operator enters a location, unless the setting is `force_suggested_location`. Then the move is refused. |

So `force_suggested_location` is not a guarantee. It cannot require a location that was never suggested. If a wrong location would be serious, also use [location locks](../inventory/holds-and-traceability.md).

## Installed example: `findEmptyPutaway`

The base installation includes this rule and uses it on **Put Away LP**. It works for either subject type. It finds locations in the area `BULK` that hold no stock, then chooses the first by zone, location sort sequence and location ID.

To use it, your site needs an area called `BULK` with zones and locations in it. Set these up in **Configuration → Locations**. Without them, the rule finds nothing and the operator enters a location.

What it does not do:

- It does not reserve the location. Two operators can be given the same one until the first finishes.
- It does not look at product, owner, size, weight or capacity.
- It does not check location locks. A locked location can be suggested and then refused.

## Worked example: put the same product together

This example prefers a location in `BULK` that already holds the same product and owner, then falls back to an empty one. It assumes one product per container. Check it on a test system first.

```sql
WITH subject AS (
  SELECT i.product_id, i.owner_id
  FROM inventory i
  WHERE i.container_id = :container_id OR i.id = :inventory_id
  LIMIT 1
)
SELECT l.id AS location_id
FROM locations l
JOIN area_zones az ON az.zone_id = l.zone_id
LEFT JOIN inventory i ON i.location_id = l.id
CROSS JOIN subject s
WHERE az.area_id = 'BULK'
GROUP BY l.id, l.sort_sequence, s.product_id, s.owner_id
HAVING COUNT(i.id) = 0
    OR bool_and(i.product_id = s.product_id AND i.owner_id = s.owner_id)
ORDER BY COUNT(i.id) = 0, l.sort_sequence NULLS LAST, l.id
LIMIT 5
```

With these example locations, a container of `MUG-WHITE` is sent to `B-01-02`:

| Location | Holds | Result |
| --- | --- | --- |
| `B-01-01` | `BOWL-WHITE` | Not suitable |
| `B-01-02` | `MUG-WHITE`, same owner | First choice |
| `B-01-03` | Empty | Second choice |

## Problems

| Problem | Cause to check |
| --- | --- |
| **No directed destination match** | No location meets the conditions. Use **Test Rule** with the same container. |
| **Directed move lookup failed** | The code is wrong, the rule is inactive, the subject type does not match, or the SQL has an error or timed out |
| The suggestion is always the same | Nothing has been put there yet, or the query does not exclude occupied locations |
| The suggested location is refused | It is locked, or it holds the same product for another owner |
| No suggestion at all | `directed_search_rule` is blank on that process |

## Related guides

- [Putaway](README.md)
- [Move Container](../inventory/movement/move-container.md) and [Move Loose](../inventory/movement/move-loose.md)
- [Handset processes](../../user-guide/admin/handset-processes.md)
