# Find a location in the 3D warehouse

Operators and supervisors can use the warehouse view to recognise a storage address and understand its position. The view shows configured location measurements. Use **Inventory By Location** to check stock contents.

## Find an address

1. Open **Configuration → Locations → Warehouse 3D**, or choose **3D Warehouse** from the locations list. To focus on one address, select its row and choose **See in 3D warehouse**.
2. Search the location list or use the zone filter. Select a location in the list or a box in the scene to inspect its measurements.
3. Drag to rotate, scroll to zoom, and right-drag to pan. On a touch screen, use one finger to rotate and two fingers to zoom or pan.
4. Use **Top view** or **Reset view** if you lose your position.

A location with missing measurements stays in the list but cannot appear as a box. Check the omitted-location or limit message before assuming an address does not exist. If the browser cannot display the 3D scene, use the list.

## Record or correct measurements

The person responsible for the warehouse layout should agree a common starting point for all measurements before editing.

1. Select the location and choose **Edit geometry** if you have access.
2. Enter all six measurements in metres. X and Y locate its minimum corner across the floor; Z gives its height above the floor. Length runs along X, width along Y, and height along Z.
3. Leave unknown values blank. Zero is a valid position; dimensions must be positive.
4. Save and check that the box appears at the intended position relative to nearby locations.

For example, X = 4, Y = 8, Z = 2, length = 1.2, width = 1 and height = 1.5 describes a space starting four metres along X, eight along Y and two above the floor. These are example measurements.

Saving geometry changes the drawing; it does not move stock, change a location's picking eligibility, or establish capacity checks. Use the [movement process](../warehouse-processes/inventory/movement/README.md) for actual stock moves. Administrators can read the [3D configuration reference](../features/warehouse-3d.md) for source limits and installation details.
