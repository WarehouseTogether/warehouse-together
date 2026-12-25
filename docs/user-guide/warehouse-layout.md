# Find a location in the 3D warehouse

The 3D view shows where storage addresses are and how large they are. Use it to recognise an address, plan a walk or check that measurements make sense. It does not show what is stored there; use **Inventory By Location** for that.

As installed, the page is open to the Superuser role and administrators. An administrator can [give it to other groups](admin/pages.md#decide-who-can-open-a-page). The locations list and measurement form behind it need the same groups.

## Find an address

1. Open **Configuration → Locations → Warehouse 3D**, or choose **3D Warehouse** from the locations list. To focus on one address, select its row and choose **See in 3D warehouse**.
2. Search the location list or use the zone filter. Select a location in the list or a box in the scene to see its measurements.
3. Drag to rotate, scroll to zoom, and right-drag to pan. On a touch screen, use one finger to rotate and two fingers to zoom or pan.
4. Use **Top view** or **Reset view** if you lose your position.

Each zone has its own colour, with a key below the scene. Choose an area or a zone to highlight its locations. The search box matches any part of a location's name, so `A04` finds every address that contains it.

A location with missing measurements stays in the list, marked **Needs geometry**, but does not appear as a box. A message above the scene gives the number missing. Check it before you assume that an address does not exist. If the browser cannot display the 3D scene, use the list.

## Record or correct measurements

You need a tape measure or a rack drawing, and one agreed starting point for the whole building. A corner of the floor works well. Write down which corner it is and which wall X runs along.

1. Select the location and choose **Edit geometry** if you have access.
2. Enter all six measurements in metres.
3. Leave unknown values blank. Zero is a valid position; dimensions must be positive.
4. Press **Save Geometry** and check that the box appears in the right place beside its neighbours.

| Field | Meaning |
| --- | --- |
| **X** and **Y** | Where the location's nearest corner is on the floor. |
| **Z** | The height of its base above the floor. |
| **Length** | Its size along X. |
| **Width** | Its size along Y. |
| **Height** | Its size upwards. |

### Worked example

These are example measurements for a rack that runs along X. Each pallet space is 1.2 m long, 1 m deep and 1.5 m high. The rack starts at X = 4 and Y = 8, and each level is 2 m above the last.

| Location | X | Y | Z | Length | Width | Height |
| --- | --- | --- | --- | --- | --- | --- |
| First space, floor level | 4 | 8 | 0 | 1.2 | 1 | 1.5 |
| Second space, floor level | 5.2 | 8 | 0 | 1.2 | 1 | 1.5 |
| First space, second level | 4 | 8 | 2 | 1.2 | 1 | 1.5 |

The second space starts where the first one ends: 4 + 1.2 = 5.2. Boxes that overlap in the scene usually mean that X or Y has the wrong value.

Measure one bay, check it in the scene, then do the rest. There is no import for measurements, on the [import pages](import-and-export.md) or through the API, so allow time for a large site.

## What measurements do not do

Saving geometry changes the drawing only. It does not move stock, change whether a location can be picked from, set the walk order or limit how much it can hold. Use the [movement process](../warehouse-processes/inventory/movement/README.md) for stock moves.

## Problems and what to do

| Message or problem | What to do |
| --- | --- |
| "No mapped locations yet" | None of the locations shown has a full set of measurements. Add one to check. |
| "No matching locations" | Clear the search, zone and area. |
| "Location … is not included in this 3D layout" | The page may show only part of the warehouse. Ask your administrator. |
| "Showing the first 10,000…" | The view stops at 10,000 locations. Ask your administrator for a page for each area. |
| A box is floating or in an aisle | Check **Z**, and that X and Y were not swapped. |

Racks at an angle, walls and doors cannot be drawn. Administrators can read the [3D configuration reference](../features/warehouse-3d.md) to make a page for one area.
