# Plan your rollout

This guide helps the person leading the project move from a first look to live use. It covers the phases, the people, the decisions, the data and the equipment.

There is no standard timescale. It depends on your products, integrations, staff and how much you change. Move to the next phase when its result is true, not when a date arrives.

## The phases

| Phase | Aim | Finished when |
| --- | --- | --- |
| 1. Try it | See whether it suits your work | You know which processes fit, and which gaps matter |
| 2. Decide | Agree the scope and rules | Decisions are written down and have owners |
| 3. Build a test system | Set up your site with your own data | One product goes from receipt to dispatch and the stock agrees |
| 4. Test | Prove normal work, mistakes and faults | Required tests pass and someone has accepted every open problem |
| 5. Train | Prepare each person for their role | Each person has done their own tasks without help |
| 6. Go live | Move stock and work across | Opening stock agrees and the first day's work is reconciled |
| 7. Settle in | Fix early problems, then review | Stock, orders and backups pass their regular checks |

## Who does what

One person can hold several roles at a small site. Name a deputy for each.

| Role | Responsible for |
| --- | --- |
| Project lead | Scope, decisions, dates and the final decision to go live |
| Warehouse supervisor | How work is done, test cases, training and accepting the result |
| Stock controller | Item and location data, opening stock, counts and differences |
| Administrator | Server, access, backups, printers, upgrades and faults |
| Integration owner | Links to shop, accounts or carrier systems, and failed messages |
| Key users | Testing their own process and helping colleagues |

Warehouse Together is open source. If you run it yourself, your team looks after the server, backups, upgrades and faults. Agree early who does this outside working hours.

## Phase 1: try it

1. Look through the [process map](../warehouse-processes/README.md) and mark the processes you use.
2. Install a test copy, following [installation](installation.md). Do not use real customer data yet.
3. Follow the [worked example](../warehouse-processes/reference-journey.md).
4. Read the [limits](roadmap.md#remaining-implementation-boundaries), and list any that affect you.
5. Ask someone who does the job now to try a handset process.

Decide whether each gap can be handled by changing how you work, by set-up, by your own development, or not at all.

## Phase 2: decide

Keep the first scope small. One main way to receive, pick, pack and ship is easier to prove than every variation.

| Decision | Questions to answer | Guide |
| --- | --- | --- |
| Clients and owners | Do you hold stock for others? Can two owners hold the same product? | [Master data](../user-guide/master-data.md) |
| Units | What is the base unit? Which cases or pallets do you receive and pick? | [Master data](../user-guide/master-data.md) |
| Traceability | Which items need batches, expiry dates or serial numbers? | [Traceability](../warehouse-processes/inbound/receiving/traceability-and-quantity.md) |
| Receiving | Purchase order, shipment, ASN or blind? What happens to extra goods? | [Receiving](../warehouse-processes/inbound/receiving/README.md) |
| Inspection | Which goods are checked? What stops them being sold before then? | [Inspections](../warehouse-processes/inspections.md) |
| Storage | Fixed or free locations? Should the system suggest one? | [Putaway](../warehouse-processes/putaway/README.md) |
| Replenishment | Minimum levels, order demand, or both? | [Replenishment](../warehouse-processes/replenishment/README.md) |
| Picking | One order at a time, several on a trolley, or bulk? | [Picking](../warehouse-processes/outbound/picking.md) |
| Shortages | Wait for stock, or send what you have? Who may decide? | [Exceptions](../warehouse-processes/exceptions.md) |
| Dispatch | Single shipments or vehicle journeys? Who books the carrier? | [Dispatch](../warehouse-processes/outbound/loading-and-dispatch.md) |
| Returns | Who authorises, checks and decides the outcome? | [Returns](../warehouse-processes/returns/README.md) |
| Counts | How often? Who approves a correction? | [Counts](../warehouse-processes/inventory/counting-and-reconciliation.md) |
| Access | Which permission group suits each person? | [Users and roles](../user-guide/admin/users-and-roles.md) |
| Other systems | Which system owns each record? What comes back? | [Integrations](../user-guide/integrations.md) |
| Recovery | How much work could you afford to enter again? How long could you stop shipping? | [Backup](../operations/backup-and-rollback.md) |

Record each decision with its owner, its date and what you turned down. This saves the same discussion later.

## Gather your data

Start early. Cleaning data often takes more work than loading it.

| Data | Include | Common problems |
| --- | --- | --- |
| Clients and owners | Code and name | Two codes for one business |
| Items | Code, description, client, size and weight | Old items, missing sizes, repeated codes |
| Barcodes | The exact number the scanner reads, for each item | The same barcode on two items, lost leading zeros |
| Pack sizes | Unit, and number of base units | A case size that changed over time |
| Locations | Code, type, zone and walking order | Labels that do not match the list |
| Suppliers | Code and name | Several spellings of one supplier |
| Open purchase orders | Number, lines, and quantity still expected | Lines already partly received |
| Open customer orders | Number, lines, address and ship-by date | Orders already being picked |
| Stock | Item, location, owner, container, batch, expiry date and quantity | A total with no location |
| People | Name, email address and role | Shared sign-ins |

[Import and export](../user-guide/import-and-export.md) loads items, barcodes, pack sizes, locations, suppliers, orders, purchase orders and stock from Excel or CSV. Clients, owners, zones and location types are entered in their pages first.

Give each file one owner. Practise the whole load on the test system, in the order you will use on the day.

## Test the equipment

Test the exact models you will use, in the places you will use them.

| Equipment | Test |
| --- | --- |
| Handset or phone | The browser opens your address over HTTPS. Text can be read and buttons used with gloves. The battery lasts a shift. |
| Scanner | It reads your labels, types the full code, and sends Enter afterwards if you want to move on without a tap. |
| Wi-Fi | Walk every aisle, dock and freezer with a process open. |
| Label printer | It is on the network and uses the language of your templates. The supplied labels use ZPL. |
| Labels | They print at the right size, stay on, and scan from a working distance. |
| Packing bench | Screen, scanner and printers are within reach. |
| Trolleys and totes | Each has a label that can be scanned. |

Buy one of each and test it before you order the rest.

## Phase 3: build a test system

1. Install it separately from the live system, with its own database and passwords.
2. Follow [warehouse setup](../user-guide/warehouse-setup.md). Plan for the [settings that need an administrator](../user-guide/warehouse-setup.md#settings-that-need-an-administrator).
3. Load a small, real sample of items and locations.
4. Connect test versions of other systems, never the live ones.
5. Run one product from receipt to dispatch, then add variations.

Keep a list of every setting you change. You need it to build the live system.

## Phase 4: test

Use the [acceptance tests](../operations/acceptance-tests.md). Ask the people who will do the work to run them. Include mistakes, shortages, lost Wi-Fi and a restored backup, as well as normal work.

## Phase 5: train

Train on the test system. The virtual handset in the live system makes real stock changes.

- Give each person their own sign-in and the guide for their role.
- Cover the steps, then what to do when goods and screen disagree.
- Teach everyone to check a record before repeating an action.
- Let people practise again if training was some time before going live.

| Role | Start with |
| --- | --- |
| Everyone | [Find your way around](../user-guide/getting-started.md) and [handset](../user-guide/handset-operations.md) |
| Receivers | [Receiving](../warehouse-processes/inbound/receiving/README.md) and [putaway](../warehouse-processes/putaway/README.md) |
| Pickers and packers | [Picking](../warehouse-processes/outbound/picking.md) and [packing](../warehouse-processes/outbound/packing.md) |
| Shippers | [Loading and dispatch](../warehouse-processes/outbound/loading-and-dispatch.md) |
| Stock control | [Counts and adjustments](../warehouse-processes/inventory/counting-and-reconciliation.md) |
| Supervisors | [Shift review](../user-guide/daily-checks.md) and [exceptions](../warehouse-processes/exceptions.md) |

## Phase 6: go live

Choose how to move across:

| Approach | Suits | Watch for |
| --- | --- | --- |
| Everything at once | A small site with one main process | All problems arrive on the same day |
| One client, product group or area first | A site where stock can be kept apart | Items or orders that cross the line between systems |

Do not keep the same stock live in two systems. Totals soon differ, and nobody knows which is right.

Pick a quiet day with your key people present. Finish or cancel half-done work in the old system. Then follow the [go-live checklist](../operations/go-live-checklist.md), which covers the final checks, the day itself, and when to stop and go back.

## Phase 7: settle in

- Hold a short review each day at first. Record problems, owners and dates.
- Compare physical stock with the system in a few locations every day.
- Check orders due, orders short of stock and failed jobs.
- Check that each backup was made and copied off the server.
- Change one setting at a time, on the test system first.

When things are steady, plan the parts you left out. Treat each one as a small rollout: decide, set up, test, train, then use it.
