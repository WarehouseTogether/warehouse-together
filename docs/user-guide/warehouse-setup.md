# Set up an operational warehouse

This guide is for the administrator and warehouse supervisor preparing a new site after [installation](../getting-started/installation.md). The result should be one proven receiving-to-dispatch flow with reconciled stock. Complete configuration and trial transactions in a test environment before loading opening balances into production.

## Agree the operating model

Record the site's stock owners, product/UOM rules, receiving methods, primary picking method, packing destination, shipping method, and exception owners. Decide whether shipments leave independently or through journeys. Agree how returns are held and inspected, who may adjust stock, and which external system owns orders and financial records.

## Configure in dependency order

| Order | Configure | Check before continuing |
| --- | --- | --- |
| 1 | **Business Entities → Clients**, then **Owners** | Owners are active and linked to the correct client. Products and order-line owners must match the order client. |
| 2 | Location types, locations, zones, and areas in **Locations** | Receiving, reserve, pickface, packing, returns, suspense, and dispatch destinations exist where required. Set movement, picking, replenishment, and shipping eligibility deliberately. |
| 3 | UOMs, products, product UOM conversions, and barcodes in **Items** | Scan a real barcode; verify base quantities and inbound UOM conversion. Add required lot/expiry settings. Product cube is needed where clustering uses capacity. |
| 4 | Container types, containers, and equipment | Allowed tote/carton types match processes; trolley equipment is active and located correctly. Configure capacity where used. |
| 5 | Reason codes and inventory controls | Count and adjustment reasons exist. Configure the suspense location and exclude held/returns/suspense stock from allocation as required. |
| 6 | Handset process installations | Receiving locations, allowed types, owner defaults, staging destinations, short-pick policy, and count modes match the site. Test with an operator login. |
| 7 | Putaway, replenishment, allocation, and wave rules | Prove one eligible source/destination and one excluded location. Configure min/max pickfaces or dynamic demand as appropriate. |
| 8 | Scheduler jobs | Allocation, clustering, and replenishment jobs run successfully at suitable intervals; someone owns failed or delayed work. |
| 9 | Packing and shipping | Packing Bench destinations and carton sequence/type are valid. For journeys, configure a ship-enabled, non-exploding dock permitting movement in and out. |
| 10 | Labels, printers, integrations, and access | Print and scan a real label; verify external mappings; exercise each operational role and a denied action. |

The source Packing Bench uses carton type `PKG`, sequence `PackageNo`, and destination `PACK_OUT`; its printer mode is `none`. The installed return receipt process uses `RETURNS-IN`. These are configuration references, not instructions to assume those locations or printer settings exist at your site.

Use [directed putaway](../warehouse-processes/putaway/directed-putaway.md), [replenishment](../warehouse-processes/replenishment/README.md), and [waves](../warehouse-processes/outbound/waves-and-allocation.md) for detailed rule setup. Page visibility alone is not a substitute for action permissions.

For step-by-step preparation of the main records, follow [products, locations, and containers](master-data.md). Use [warehouse terms](warehouse-terms.md) for unfamiliar names and [the 3D view](warehouse-layout.md) for location measurements.

## Prepare and load opening stock

Agree an opening-stock method with the implementer using the existing receiving, adjustment, or integration facilities. There is no universal opening-stock import wizard documented here. Do not use ordinary supplier receipts for opening balances without agreeing how they will be distinguished in reporting and external systems.

Prepare a reviewed file containing product, owner, location, container where applicable, base quantity, and required lot, expiry, and receipt references. Validate references and conversions first. Keep different owners and traceability layers separate; a product/location total alone is insufficient.

1. Agree a cutover time and stop overlapping receipts, picks, and movements while balances are established.
2. Record physical opening quantities and source-system totals.
3. Load once using the agreed method, retaining its batch/reference records.
4. Compare **Inventory By Location** and **Inventory By Product** with the approved file by owner and traceability layer.
5. Investigate differences before enabling normal order allocation. Retain the reconciliation and approval record.

## Prove readiness

Run the [reference journey](../warehouse-processes/reference-journey.md) with a scanner and the intended printer. Confirm each stock handoff, a deliberate shortage, an interrupted operation, and external shipment acknowledgement if integrated. Verify backup recovery using [backup and rollback](../operations/backup-and-rollback.md).

Record the configuration version, test evidence, opening balance sign-off, support contacts, and unresolved limitations. The warehouse supervisor owns operational acceptance; the administrator owns service readiness. Start routine work only after both agree the configured flow is usable.
