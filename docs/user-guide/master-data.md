# Prepare products, locations, and containers

The supervisor and administrator prepare the records that operators select and scan. Complete these steps before the first receipt or order for a new product. Use [warehouse setup](warehouse-setup.md) for the full site setup order. Names below follow the supplied pages; your menu may group them differently.

## Identify whose stock it is

A client is the business served by the warehouse. An owner identifies whose stock is held within that client. Selecting the right owner keeps one business's stock from fulfilling another's demand.

1. Open **Business Entities → Clients**, choose **Add Client**, and enter its ID and name. Keep **Active** selected for a client in use.
2. Open **Owners**, choose **Add Owner**, and link the owner to its client.
3. Check both records before creating products or orders. Products and order-line owners must belong to the order's client.

Use **Edit** to maintain the displayed details. Agree the effect on open work before making a client or owner inactive. Inactivation is not a transfer of its stock to another owner.

## Prepare an item for receiving and picking

1. Open **Items → Item Master** and choose **Add Item**. Enter the SKU (the product identifier), description, client, and known dimensions and weight.
2. Select the item and open **View Details**. Check its identity and measurements. The details display dimensions in millimetres and weight in grams; consistent dimensions matter when work is divided into containers by capacity.
3. Open **View Barcodes → Add Barcode**. Enter the exact barcode operators will scan and select **Set as Primary Barcode** where appropriate. Save with **Save Barcode**.
4. Open **View UOMs** to add the product's units of measure. A unit of measure describes how quantity is entered, for example each or case. Create the required active code in **Units Of Measure → Add UOM** first, then use the item's **Add UOM** action and enter its **Conversion Factor**. To remove one, select it and use **Delete**. The base unit and the item's default units cannot be deleted.
5. Ask the configurator to verify the base unit, default receiving unit, lot/expiry requirements, receipt attributes, and inspection profile. The simple **Add Item** and **Edit Item** forms do not expose all of those settings.
6. Trial a receipt using the intended barcode and unit, then verify the saved quantity and traceability before routine use.

For example, if one case contains 12 base units, a conversion factor of 12 means receiving 2 cases records 24 base units. This is an example, not a default. See [receiving quantities](../warehouse-processes/inbound/receiving/traceability-and-quantity.md) for prompts and limits.

If a barcode identifies more than one product, check the selected product and owner before proceeding. Do not guess from a similar description. Have the master-data owner correct unintended ambiguity.

Use **Archive Item** only after reviewing outstanding work. Archiving a product does not remove physical stock or complete its orders.

## Prepare storage and work locations

A location is an address where the application records stock. Its location type determines how it can be used; its zone and area help group work.

1. Review **Locations → Location Types**. **Pick From** identifies stock sources for ordinary picking; **Replenish From** identifies reserve sources when no custom allocation template is supplied.
2. Review **Explode Container** and **Merge Inventory Locations** with the configurator before using the type. These affect how container stock is represented after a move; they are not simply labels for the rack.
3. In the locations list choose **Create Location → Create One Location**. Enter the location ID and type.
4. Select the location and open its edit action to assign the intended zone. Use **Zones → Create Zone** and **Areas → Add Area**, then **Manage Zones**, when work must be grouped into areas.
5. Ask the configurator to verify movement and shipping eligibility, walk order, and any process destinations not exposed by these forms. The type list shows **Ship From**, but the supplied type forms do not expose every operational flag.
6. Label the physical location and trial a permitted movement. Verify the recorded destination in **Inventory By Location**.

Use [location locks](../warehouse-processes/inventory/holds-and-traceability.md) to restrict an address temporarily. Use [stock conditions](../warehouse-processes/inventory/stock-conditions.md) when only particular goods need to be held. A zone or a name such as “QC” does not by itself put stock on hold.

## Prepare containers and equipment

A container groups stock under one licence-plate identifier (LPN), such as a pallet or tote. Equipment, such as a picking trolley, carries work and can be assigned to an operator.

1. Review **Container Types** with the configurator. The **Create New Container Type** form captures a name; have required dimensions/capacity and process type references configured before capacity-based clustering.
2. In **Container Summary**, find a container and choose **View Contents** to check product quantities and its recorded location. Review **Parent Container** when containers are nested.
3. In **Equipment List**, choose **Create New Equipment** and enter the ID and equipment type. Creation also creates an associated location with the same ID.
4. Before giving equipment to an operator, check its active state, location and **Current User**. Resolve an existing assignment through the site's handset/supervisor procedure.
5. Print and scan a trial container label through the configured [printing process](../warehouse-processes/handset-enquiry-print-arrival.md). Verify it identifies the existing container.

In the supplied catalogue, **Create New Container** in **Container Summary** currently opens the container-type form. It does not provide a manual container-ID entry flow. Ask the configurator which installed receiving/container workflow should create the physical container.

Container creation and label generation depend on the installed workflow. Do not use a stock receipt merely to obtain a label. Hand the proven product, owner, location and container references to the receiver and outbound supervisor; continue with [warehouse operations](../warehouse-processes/README.md).
