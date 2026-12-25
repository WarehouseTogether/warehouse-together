# Prepare products, locations, and containers

The supervisor and administrator prepare the records that operators select and scan. Complete these steps before the first receipt or order for a new product. Use [warehouse setup](warehouse-setup.md) for the full site setup order. Names below follow the supplied pages; your menu may group them differently.

As installed, the setup pages are for the Superuser role and administrators. Shift Managers and Stock Control can also open **Containers**.

## Work in this order

Each record refers to the ones above it.

1. Client, then owner
2. Zones, areas and location types, then locations
3. Units of measure, then items, their barcodes and their units
4. Suppliers, reason codes, container types and equipment

For more than about 20 records, use [import](import-and-export.md). It covers items, barcodes, pack sizes, locations and suppliers, and it checks everything before it saves.

## Identify whose stock it is

A client is the business served by the warehouse. An owner identifies whose stock is held within that client. Selecting the right owner keeps one business's stock from fulfilling another's demand. If all the stock is yours, add your own business as one client with one owner.

1. Open **Configuration → Business Entities → Clients**, choose **Add Client**, and enter its ID and name. Keep **Active** selected for a client in use.
2. Open **Owners**, choose **Add Owner**, and link the owner to its client.
3. Check both records before creating products or orders. Products and order-line owners must belong to the order's client.
4. Open **Suppliers** and add the businesses that send you goods. Each supplier belongs to one client.

Use **Edit** to maintain the displayed details. IDs cannot be changed later, so agree them first. Agree the effect on open work before making a client or owner inactive. Inactivation is not a transfer of its stock to another owner. **Delete** works only when nothing uses the record.

## Prepare an item for receiving and picking

1. Open **Items → Items** and choose **Add Item**. Enter the SKU (the product identifier), description, client, and dimensions and weight.
2. Choose how to handle **Serial Numbers**. The usual choice is **Don't record**.
3. Select the item and open **View Details**. Check its identity and measurements.
4. Open **View Barcodes → Add Barcode**. Enter the exact barcode operators will scan and select **Set as Primary Barcode** where appropriate. Save with **Save Barcode**.
5. Open **View UOMs** to add the product's units of measure. Create the unit in **Items → Units Of Measure → Add UOM** first, then use the item's **Add UOM** action and enter its **Conversion Factor**. To remove one from the item, select it and use **Delete**.
6. Set up tracking for batches or expiry dates if you need it, as described below.
7. Trial a receipt using the intended barcode and unit, then verify the saved quantity and traceability before routine use.

| Field | What to enter |
| --- | --- |
| **SKU** | The code on orders and labels. It cannot be changed. |
| **Description** | What operators see. Put the difference between similar items first. |
| **Client** | Whose product it is. It cannot be changed on the form. |
| **Length**, **Width**, **Height** | Millimetres, for one base unit. |
| **Weight** | Grams, for one base unit. |
| **Serial Numbers** | When to scan them. See [serial numbers](../warehouse-processes/inventory/serial-numbers.md). |

### Why measurements matter

Work is divided into containers by volume, so wrong dimensions give containers that are too full or half empty. For example, a mug in its box is 100 × 80 × 90 mm, which is 720,000 mm³. A tote of 600 × 400 × 300 mm is 72,000,000 mm³. By volume it holds 100 mugs. If someone enters the mug in centimetres, the system believes that far more will fit.

The calculation uses volume only. It does not check shape or weight.

### Units and conversion

Every item added on the form is counted in `EA` (each). A unit describes how a larger quantity is entered. If one case contains 12 base units, a conversion factor of 12 means receiving 2 cases records 24 base units. This is an example, not a default. See [receiving quantities](../warehouse-processes/inbound/receiving/traceability-and-quantity.md) for prompts and limits.

Count what is in a real case before you enter the factor. An error here makes every receipt wrong.

The base unit and the item's default units cannot be deleted from the item. Choose another default first.

### Settings that are not on the item form

**Add Item** and **Edit Item** do not show the base unit, the default receiving and picking units, batch and expiry tracking, or minimum life on receipt. Set these with an [item import](import-and-export.md#item-columns-that-the-form-does-not-have), or ask whoever runs your integration. Set tracking before the first receipt, because earlier stock will not have the missing details.

If a barcode identifies more than one product, check the selected product and owner before proceeding. Do not guess from a similar description. Have the master-data owner correct unintended ambiguity.

Use **Archive Item** only after reviewing outstanding work. Archiving a product does not remove physical stock or complete its orders.

## Prepare storage and work locations

A location is an address where the application records stock. Its location type determines how it can be used; its zone and area help group work.

1. Under **Configuration → Locations**, open **Zones** and choose **Create Zone** for each group of locations.
2. To group zones, open **Areas**, choose **Add Area**, then select it and choose **Manage Zones**.
3. Open **Location Types** and review or add the types you need.
4. Open **Locations**, choose **Create Location**, and enter the location ID and type.
5. Select the location and use the edit button to assign its zone. The create form does not ask for one.
6. Label the physical location and trial a permitted movement. Verify the recorded destination in **Stock → Inventory → Inventory By Location**.

| Location type setting | What it does |
| --- | --- |
| **Pick From** | Orders can be picked from here. |
| **Replenish From** | Stock here can top up pick locations when no other allocation template is set. |
| **Ship From** | Shipments can leave from here. |
| **Explode Container** | A pallet's identity ends when it is put away here, and its contents become loose stock. Use it for shelves, and never for a dock or a packing destination. |
| **Merge Inventory Locations** | Matching stock is joined into one record instead of being kept as separate entries. |

Typical choices are shown here as examples:

| Type | Pick From | Replenish From | Explode Container | Merge Inventory Locations |
| --- | --- | --- | --- | --- |
| Pick shelf | Yes | No | Yes | Yes |
| Pallet reserve | No | Yes | No | No |
| Packing area | No | No | No | No |

The type list shows **Ship From**, but the supplied forms cannot change it. Neither can they set the walk order. Load the walk order with a [location import](import-and-export.md), and ask whoever runs your integration to set **Ship From** through the API for your dispatch docks.

Locations are created one at a time on the page. The **Bulk Creation Utility** is not available, so use an import for more.

Choose location IDs that sort in walking order and that people can read, such as `A04B01`. An ID cannot be changed on the form.

Use [location locks](../warehouse-processes/inventory/holds-and-traceability.md) to restrict an address temporarily. Use [stock conditions](../warehouse-processes/inventory/stock-conditions.md) when only particular goods need to be held. A zone or a name such as "QC" does not by itself put stock on hold.

## Prepare containers and equipment

A container groups stock under one licence-plate identifier (LPN), such as a pallet or tote. Equipment, such as a picking trolley, carries work and can be assigned to an operator.

### Container types

1. Open **Stock → Containers → Container Types** and choose **Create New Container Type**. The form asks only for a name.
2. Select the new type and choose **Edit Container Type**. Enter its inside **Length**, **Width** and **Height** in millimetres, as for items. The capacity is worked out for you.

Without dimensions a type has no capacity, so work cannot be divided to fit it. The supplied clustering jobs look for a type called `TOTE`, and the Packing Bench uses `PKG`. Create these, or change the settings to match your own names.

### Containers

**Stock → Containers → Containers** lists every container with its location and total units. Choose **View Contents** to check what is in one. Review **Parent Container** when containers are nested. **Delete Container** works only for an empty one with no containers inside it.

In the supplied catalogue, **Create New Container** on this page opens the container type form. It does not let you enter a container by hand. Containers are created by the receiving, picking and packing processes. Do not make a stock receipt only to obtain a label.

### Equipment

1. Open **Configuration → Equipment → Create Equipment** and enter the ID and equipment type.
2. This also creates a location with the same ID, to hold the stock that the equipment carries.
3. Print the ID as a barcode and fix it to the equipment.
4. Before giving equipment to an operator, check **Active**, **Location** and **Current User** on the **Equipment** page. Resolve an existing assignment through the site's handset/supervisor procedure.

Two things must exist first: the equipment type, and a location type with the ID `EQUIP`. You can add the location type on **Location Types**. There is no page for equipment types, so ask whoever runs your integration to add them through the API.

## Check that a new item is ready

| Check | Where |
| --- | --- |
| The real barcode finds the item | Handset, **Stock Enquiry** |
| Two cases give the right base quantity | A trial receipt, then **Inventory By Product** |
| It has somewhere to be picked from | [Replenishment setup](../warehouse-processes/replenishment/README.md) |
| Its label scans | [Label printing](../warehouse-processes/handset-enquiry-print-arrival.md) |

Hand the proven product, owner, location and container references to the receiver and outbound supervisor; continue with [warehouse operations](../warehouse-processes/README.md).

## Problems and what to do

| Problem | What to do |
| --- | --- |
| "Client … was not found or is inactive" | Activate the client or choose another. |
| A scan finds nothing | Compare the barcode with **View Barcodes**. Look for missing leading zeros or a check digit. |
| Orders ignore stock in a location | Check **Pick From** on its type, then locks and conditions. |
| A location or type cannot be deleted | Something still uses it. Move the stock or change the records first. |
| Create Equipment fails | Check that the ID is new and that location type `EQUIP` exists. |
