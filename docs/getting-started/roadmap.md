# Roadmap and process coverage

This page lists what the software covers now, and what it does not. Use it to decide whether Warehouse Together suits your site. It does not list future features or dates.

The guides describe the version they are supplied with, so an older installed version may differ. From 1.0, [versions and compatibility](../operations/versioning.md) says what stays the same between versions. A listed process still needs [testing at your site](../operations/acceptance-tests.md).

## Documented process coverage

| Area | Covered |
| --- | --- |
| [Inbound](../warehouse-processes/inbound/README.md) | Goods in diary, purchase orders, shipments, advance shipping notices (ASN) and blind receipts |
| [Inspections](../warehouse-processes/inspections.md) | Questions with branches, outcomes and stock moves, for receipts, returns and stock |
| [Putaway](../warehouse-processes/putaway/README.md) | Container and loose moves, with suggested locations from rules |
| [Inventory](../warehouse-processes/inventory/README.md) | Moves, counts, adjustments, suspense, location locks, stock conditions, lots, expiry dates and [serial numbers](../warehouse-processes/inventory/serial-numbers.md) |
| [Replenishment](../warehouse-processes/replenishment/README.md) | Minimum and maximum levels, order demand, and single-step tasks |
| [Outbound](../warehouse-processes/outbound/README.md) | Orders, holds, waves that can allocate, cluster and release themselves, allocation, container, bulk and full pallet picking, packing bench, shipments, and journeys with directed loading |
| [Returns](../warehouse-processes/returns/README.md) | Authorisation, receipt and inspection |
| [Kitting](../warehouse-processes/kitting.md) | Bills of materials and work orders for physical assembly |
| [Planning](../user-guide/planning/README.md) | Order forecast, staffing, rota, absences, recorded time and productivity |
| [Import and export](../user-guide/import-and-export.md) | Excel and CSV files, with layouts you can set up |
| [Integration](../components/integration-api.md) | REST API, event feed and API keys |

## Remaining implementation boundaries

Check these limits against your needs before you commit to a rollout.

### Stock and quality

- Each line of stock has one [condition](../warehouse-processes/inventory/stock-conditions.md). You cannot apply several separate holds to the same stock, but you can also lock its location.
- An inspection does not dispose of stock or issue a refund. Record those steps separately.
- Inspections cover stock. There are none for vehicles or equipment.
- Quantities are whole base units.

### Inbound and replenishment

- Replenishment is a single move from reserve to pick location, with no staging step between.
- Kitting covers physical assembly. It does not cover scrap, by-products, production costs, reversing a completion or splitting a sales bundle when an order arrives.

### Outbound

- Everything left in a wave must be reserved before release. You can move an unreserved balance out first. See [split orders across waves](../warehouse-processes/outbound/split-orders-across-waves.md).
- There is no built-in carrier booking, rating or carrier label service. You can record carriers, services and tracking references.
- Directed loading has no route optimisation, proof of delivery or offline loading.
- A dispatched shipment cannot be undone. Use a return or an agreed correction.

### Connections and printing

- There are no ready-made connectors for named shops, marketplaces, carriers or accounts systems. Build one with the API, or use file imports.
- Changes are collected from an event feed. The system does not send webhooks.
- The Print Worker sends labels to network printers. The printer form also offers USB and CUPS connections, but the Print Worker cannot print to them.

### People and planning

- Planning uses one time zone and one current forecast. It does not cover pay, holiday entitlement or public holidays.
- Suppliers and customers have no portal of their own.

### Running the system

- The supported production set-up is one server. See [architecture](architecture.md#limits).
- Some first-time settings [have no page](../user-guide/warehouse-setup.md#settings-that-need-an-administrator).

## Check a feature before you rely on it

1. Read its guide, including any limits.
2. Find the page or handset process in your installed version.
3. Run it with your own products, labels and equipment.
4. Run the [worked example](../warehouse-processes/reference-journey.md) from receipt to dispatch.
5. Record gaps and agree how to handle each one, using [Plan your rollout](plan-your-rollout.md).

Changes in each version are listed in the project's [changelog](https://github.com/WarehouseTogether/warehouse-together/blob/main/CHANGELOG.md).

## Development philosophy

Provide capable warehouse systems that small businesses can configure and maintain. Prefer reusable workflows and consistent application behaviour over scenario-specific APIs.
