# Warehouse 3D

Open **Configuration → Locations → Warehouse 3D** to explore the warehouse.
Drag to orbit, scroll or use the zoom buttons to zoom, and right-drag to pan.
Touch supports one-finger rotation and two-finger zoom/pan. Top view and Reset
view restore useful camera positions. Select a box or use the searchable,
paginated location list to inspect its measurements. Zones have stable colours.

Select **Edit geometry** to enter a location's position and dimensions. Saving
refreshes the view. Existing locations start with unknown geometry and remain
in the list until measured. From the Locations page, use **3D Warehouse** to
open the full view, or select a row and choose **See in 3D warehouse** to open
with that location highlighted and the camera focused on it. The optional
`location_id` URL parameter controls selection, not source-table filtering.

## Coordinates

All six location fields are nullable `NUMERIC(12,3)`, in metres:

| Field | Meaning |
| --- | --- |
| `x` | Minimum corner along the floor's X axis |
| `y` | Minimum corner along the floor's Y axis |
| `z` | Elevation of the minimum corner |
| `length` | Extent along X; must be positive |
| `width` | Extent along Y; must be positive |
| `height` | Extent along Z; must be positive |

For example, `x=4, y=8, z=2, length=1.2, width=1, height=1.5` describes a
location beginning four metres along X, eight along Y and two above the floor.
Use a consistent origin across the warehouse. Zero is a valid coordinate;
blank coordinates are unknown. Incomplete or invalid geometry is excluded
from the scene, with an explicit count. Locations are axis-aligned cuboids;
rotated racks and building walls are outside this initial version.

## Page configuration

The page manager offers the new `warehouse_3d` type. Its starter configuration:

```json
{
  "type": "warehouse_3d",
  "header": { "title": "Warehouse 3D" },
  "parameters": {},
  "warehouse_3d": {
    "source_page": "warehouse_3d_locations",
    "edit_page": "edit_location_geometry",
    "units": "m"
  }
}
```

`source_page` names an ordinary Table page. The viewer uses its existing,
permission-checked DataTables route and forwards URL parameters. The query
must return one row per unique `id`, optional `zone_id`, and the six numeric
geometry columns. Keep `id` as the first configured column for stable paging.
To show a particular warehouse or area, create a source table with appropriate
SQL and parameters, then point a new 3D page to it. No new API is involved.
`units` is a display label, not a conversion; the supplied source and editor use
metres. Omit `edit_page` for a view without editing controls. Custom editors
receive `location_id`. Viewer roles must also have access to the source and
configured editor; the catalog validates this relationship.

The viewer fetches batches of 500 and caps each view at 10,000 locations with an
explicit truncation message. Narrow the source query for larger sites. Search
and zone controls filter the fetched rows. Rendering uses an instanced Three.js
WebGL mesh and redraws on interaction; it does not run a continuous animation
loop. The 3D bundle loads only when opening this page type. Browsers without
WebGL retain the location list and editor.

## Installation

Normal upgrades apply migration `20260905_140001`, sync the page catalog and
build the frontend. For an existing development checkout:

```sh
(cd Web && ../.venv/bin/python -m alembic upgrade head)
.venv/bin/python -m Web.page_system.catalog sync --apply
(cd gui && npm ci && npm run build)
```

Review catalog conflicts instead of forcing over locally edited pages. The
schema migration adds nullable columns and positive dimension constraints;
no existing location measurements are invented or backfilled.

## Local test warehouse correction

`Web/scripts/apply_test_warehouse_layout.py` implements the one-time test-data
correction requested for the A/B/C racks. It defaults to a read-only plan;
`--apply` saves a restricted-permission backup under `output/warehouse-3d/`
and performs the correction atomically. It refuses to run again if rack
geometry is already populated, since repeating the swap would undo the names.

- Swap bay and position: `A01B04` becomes `A04B01`.
- X follows the rack face: 1.2 m per pallet position, 3.6 m per bay for the
  existing three-position ground-level layout. Missing upper positions stay empty.
- Y crosses the rack rows: A = 0 m, B = 3.7 m, C = 4.9 m. Each row is 1 m deep,
  giving 2.7 m clear aisle width between A/B and 0.2 m clear flue between B/C.
  Further rows continue alternating those gaps.
- Z is `(level - A) × 1.8 m`. Each location is 1.6 m high.
- The local live source page is scoped to six-character rack codes. Other
  receiving, shipping, equipment and test locations are not assigned invented positions.

The script discovers location foreign keys, locks affected tables, uses
collision-safe temporary IDs and restores constraint settings before commit.
Inventory IDs, allocation IDs, quantities and other operational fields are
verified against the backup. Historical location columns and JSON snapshots
are corrected consistently. Inventory updates retain normal audit triggers
and are recorded as `LOCATION_RENAME` / `TEST_DATA_SETUP`, without temporary
IDs in the audit log. No operational records are deleted.


## Extended local test layout

`Web/scripts/extend_test_warehouse_layout.py` fills missing locations through
J08E03: aisles A–J, bays 1–8, levels A–E and positions 1–3. Level A is PICK;
levels B–E are BULK. It creates corresponding PICK/BULK zones for new aisles,
preserves every existing location and refuses conflicting measurements.
Run without arguments for a dry run, or with `--apply` to insert missing rows.
Re-running adds nothing once complete. The full layout has 1,200 locations
(240 pick and 960 bulk), retaining the earlier spacing and dimensions.
