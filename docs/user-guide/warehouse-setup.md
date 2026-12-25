# Set up an operational warehouse

This guide is for the administrator and the warehouse supervisor who prepare a new site after [installation](../getting-started/installation.md). At the end you should have one proven flow from receiving to dispatch, with stock that agrees.

Set up and test on a separate test system first. Load opening stock into the live system last.

## Agree the operating model

Write down these decisions before you create records. [Plan your rollout](../getting-started/plan-your-rollout.md) has a fuller list.

| Decision | Example |
| --- | --- |
| Whose stock is it? | One client and one owner, or several |
| How are goods received? | Against purchase orders, into labelled pallets |
| How are orders picked? | Each order into its own tote |
| Where are goods packed? | One bench, with cartons placed at `PACK_OUT` |
| How do goods leave? | Single shipments, or journeys with a loading plan |
| Who may adjust stock and approve shortages? | Named supervisors |
| Which system owns orders and accounts? | The shop or accounts system |

Also agree how returns are held and checked, and what each unit of measure means.

## Configure in dependency order

An administrator sees **Set up your warehouse** on the start screen, with links to the first records. The table below is the full order. Where a page has **Import**, you can load the records [from a spreadsheet](import-and-export.md).

| Order | Configure | Check before continuing |
| --- | --- | --- |
| 1 | **Configuration → Business Entities → Clients**, then **Owners** | Owners are active and linked to the correct client. Products and order-line owners must match the order client. |
| 2 | **Configuration → Locations**: **Location Types**, **Zones**, **Areas**, then **Locations** | Receiving, reserve, pick, packing, returns, suspense and dispatch locations exist where you need them. |
| 3 | **Items**: **Units Of Measure**, then **Items**, pack sizes and barcodes | Scan a real barcode. Check the base unit, the pack sizes, and any batch, expiry or serial settings. Enter dimensions if work is divided by container capacity. |
| 4 | **Stock → Containers → Container Types**, and **Configuration → Equipment** | Types match the process settings. Each trolley is active. |
| 5 | **Configuration → Reason Codes** | Reasons exist for counts, adjustments, locks and short picks. The suspense location exists. |
| 6 | **Admin → Handset Apps** | Receiving, staging and return locations match your site. Test with an operator's sign-in. |
| 7 | Putaway, replenishment, allocation and wave rules | Test one location that should be used and one that should not. |
| 8 | **Admin → Scheduler** | Allocation, clustering and replenishment jobs run without errors. Someone checks for failures. |
| 9 | Packing and shipping | The carton type, numbers and destination are correct. For journeys, the dock can be used for shipping and keeps containers together. |
| 10 | Labels, printers, integrations and [users](admin/users-and-roles.md) | Print and scan a real label. Each role can do its own work and cannot do restricted work. |

For the steps to create the main records, follow [products, locations and containers](master-data.md). For rules, see [directed putaway](../warehouse-processes/putaway/directed-putaway.md), [replenishment](../warehouse-processes/replenishment/README.md) and [waves](../warehouse-processes/outbound/waves-and-allocation.md). For measurements, see [the 3D view](warehouse-layout.md). Unfamiliar words are in [warehouse terms](warehouse-terms.md).

## Names the supplied settings expect

The supplied processes already name some locations, areas and types. A new installation does not create them, except the container type `LPN`, which the first receipt into a new container adds. Create the records with these exact IDs, or change the setting to your own.

| ID | Kind | Used by |
| --- | --- | --- |
| `INB` | Location | Handset receiving processes, as the starting receiving location |
| `RETURNS-IN` | Location | **Receive Return** |
| `QC01` | Location | The quality control queue and **Inspect Stock** |
| `PACK_IN` | Location | Container and bulk picking, as the staging location. **Pack In Containers** also looks here. |
| `PACK_OUT` | Location | **Packing Bench**, as the destination. **Pack Out Containers** also looks here. |
| `SUSPENSE` | Location | Committing counts and adjustments that use suspense |
| `RECV` | Area | **Put Away LP**. It collects containers only from locations in this area. |
| `BULK` | Area | The supplied rule that suggests an empty putaway location |
| `PICK` | Area | The supplied eCommerce picking allocation template |
| `EQUIP` | Location type | **Create Equipment**, which makes a location for each trolley |
| `TROLLEY` | Equipment type | Container Picking |
| `TOTE` | Container type | Container and bulk picking |
| `LPN` | Container type | Received pallets and **Put Away LP** |
| `PKG` | Container type | Cartons from **Packing Bench** |
| `CAGE` | Container type | **Pack Parcel To Cage** and **Move Cage** |

A location joins an area through its zone. Create the area, create the zone, link them with **Areas → Manage Zones**, then set the zone on each location.

### Example location types

This is an example for a small site with floor-level pick locations and reserve racking. Adjust it to your own operation.

| Type | Explode Container | Pick From | Replenish From | Merge Inventory Locations | Ship From |
| --- | --- | --- | --- | --- | --- |
| Receiving | No | No | No | No | No |
| Pick location | Yes | Yes | No | Yes | No |
| Reserve rack | No | No | Yes | No | No |
| Packing | No | No | No | No | Yes |
| Dock | No | No | No | No | Yes |
| `EQUIP` | No | No | No | No | No |
| Suspense | No | No | No | Yes | No |

**Explode Container** turns container stock into loose stock when it arrives. Never use it for reserve pallets, docks or trolleys, where the container must stay whole.

## Settings that need an administrator

The supplied pages do not cover these first-time settings. Without them, some work stops with an error, so plan them with the person who installs the system.

| Setting | Needed for | How to set it |
| --- | --- | --- |
| `ship_from` on a location type | Shipping stock, or confirming a journey dock | API |
| `allow_negative_inventory` on the suspense location type | Committing counts, and adjustments that use suspense | API |
| Equipment types, such as `TROLLEY` | Creating a trolley | API |
| Wave strategies | Creating a wave profile, and so any wave | Database |

### Set location and equipment types with the API

Create an API key in **Admin → Integration → API Keys**. Tick `locations:write` and `tasks:write`, and set an expiry date. Replace the address, key and IDs below with your own. The types `DOCK` and `SUSPENSE` are examples and must already exist.

```bash
curl -X PATCH https://wms.example.com/api/location-types/DOCK \
  -H "X-API-Key: YOUR_KEY" -H "Content-Type: application/json" \
  -d '{"ship_from": true}'

curl -X PATCH https://wms.example.com/api/location-types/SUSPENSE \
  -H "X-API-Key: YOUR_KEY" -H "Content-Type: application/json" \
  -d '{"allow_negative_inventory": true}'

curl -X POST https://wms.example.com/api/equipment-types \
  -H "X-API-Key: YOUR_KEY" -H "Content-Type: application/json" \
  -d '{"id": "TROLLEY", "name": "Picking trolley", "active": true}'
```

Set `ship_from` on the type used by `PACK_OUT` too, if shipments leave straight from packing. Check the **Ship From** column in **Location Types** afterwards, and deactivate the key when you finish.

### Add the wave strategies

The supplied clustering jobs look for two strategy names:

| Strategy | Result |
| --- | --- |
| `MULTI_CONTAINER_PICK` | Each order is picked into its own containers |
| `SINGLES_BULK` | Matching work from several orders is picked together |

With the bundled database, the administrator can add them from the project folder. Make a backup first. This command uses the default database name and user:

```bash
docker compose exec db psql -U warehouse_together -d warehouse_together -c "
INSERT INTO wms.wave_strategies (id, description, active) VALUES
  ('MULTI_CONTAINER_PICK', 'One tote per order', true),
  ('SINGLES_BULK', 'Orders picked together', true)
ON CONFLICT (id) DO NOTHING;"
```

Any other strategy needs its own clustering job. See [full pallets](../warehouse-processes/outbound/waves-and-allocation.md#full-pallets).

An administrator can then create a wave profile in **Pick → Waves → Wave Profiles** and choose one of them. The profile also says which [steps its waves take by themselves](../warehouse-processes/outbound/waves-and-allocation.md#automatic-steps).

## Check the handset settings

Open **Admin → Handset Apps** and review the settings of each process you will use. These supplied values often need a decision:

| Process | Supplied behaviour | Decide |
| --- | --- | --- |
| **Location Count** | Records differences without changing stock, for a location the operator scans | To correct stock, set `count_mode` to `COUNT` and `reason_code` to a valid reason. To work through requested counts, set `work_mode` to `task_queue`. |
| **Container Picking** | A shortage returns to allocation. No count is raised. | Should an accepted shortage reduce the order? Should it raise a count? |
| **Receive ASN** | Allows a part receipt and shows a summary | Should part receipts be allowed? |
| **Single Step Replen** | Needs scans of the source, product and destination | Keep the scans unless you have tested without them. |

If operators need both a check count and a correcting count, ask the administrator to install the process twice with different names. See [handset processes](admin/handset-processes.md).

## Prepare and load opening stock

The usual method is to import a file with the **Stock to add** layout. A few lines can be entered with **Inventory Adjustment** on the handset. Do not use ordinary supplier receipts for opening stock unless you have agreed how to tell them apart in reports.

Prepare one row for each location, item, owner, container, batch and expiry date. A total for each item is not enough. The columns are:

| Column | When it is needed |
| --- | --- |
| Item code, Location, Quantity | Always. Quantity is in base units. |
| Reason | Always. Use a reason for adding stock, such as `FOUND` or your own. |
| Stock owner | When the client has more than one owner |
| Container | For stock on a labelled pallet or in a tote |
| Batch, Expiry date | When the item tracks them |
| Serial number | When the item tracks serials in stock: one row for each, with quantity 1 |
| Condition | When it is not `GOOD` |

1. Agree a cutover time. Stop receipts, picks and moves in the old system.
2. Count the stock, or agree which source total you trust. Record the totals.
3. Make a backup of the new system.
4. Open **Import & Export → Import a File**, choose the stock layout and your file, and press **Check File**. Nothing is saved yet.
5. Correct problem rows until the result is clean, then press **Load** once.
6. Compare **Inventory By Location** and **Inventory By Product** with the approved file, by owner, batch and expiry.
7. Investigate every difference before orders are allocated. Keep the file, import record and approval.

**Every load adds stock.** Loading the same file twice doubles it. The check warns you if the file was loaded before.

As an example, a file has 40 units of `DEMO-01` at `A-01-01` and 120 on pallet `LP00000001` at `B-01-01`. After loading, **Inventory By Product** should show 160, and **Inventory By Location** should show 40 and 120.

## Prove readiness

1. Run the [worked example](../warehouse-processes/reference-journey.md) with a scanner and the real printer.
2. Include a shortage, an interrupted scan and, if connected, a reply from the other system.
3. Run the [acceptance tests](../operations/acceptance-tests.md) for the processes you will use.
4. Restore a backup, following [backup and rollback](../operations/backup-and-rollback.md).
5. Finish the [go-live checklist](../operations/go-live-checklist.md).

Record the version, test results, opening stock approval, contacts and open limits. The supervisor accepts the operation, and the administrator accepts the service. Start routine work only when both agree.

## Problems

| Problem | What to check |
| --- | --- |
| **Create Equipment** fails | The location type `EQUIP` exists, and the equipment type exists. |
| **Wave Strategy** has no choices | Add the [wave strategies](#add-the-wave-strategies). |
| Shipping says the type is not ship-enabled | Set `ship_from` on the type of the location where the goods are. |
| A count says suspense does not allow negative inventory | Set `allow_negative_inventory` on the type used by the suspense location. |
| **Put Away LP** says the container is not in an allowed pickup area | Link the receiving location's zone to the area `RECV`, or change `allowed_pickup_areas`. |
| No putaway location is suggested | There is no empty location in the area `BULK`, or the area does not exist. |
| A wave stays in `CLUSTERING` | The strategy name matches a clustering job, the item has dimensions, and the tote type has a capacity. |
