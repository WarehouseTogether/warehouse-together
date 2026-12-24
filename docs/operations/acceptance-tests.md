# Acceptance tests

Use these tests to prove that Warehouse Together works at your site, with your data, equipment and people. The warehouse supervisor owns them. The people who do each job run them, and the administrator helps with faults and recovery.

A page that opens is not a passed test. Each test is about a result in the warehouse: the right goods, in the right place, with records that agree.

## Before you start

1. Use a separate test system. These tests move stock, change orders and stop services.
2. Agree the scope. Leave out processes you will not use, and write down why.
3. Complete [warehouse setup](../user-guide/warehouse-setup.md) on the test system.
4. Record the version, from `./warehouse-together status`, and the settings you changed.
5. Give each tester an account with the permission group they will really use.
6. Prepare the test data below, and record the opening stock.

### Test data

| Data | Prepare |
| --- | --- |
| Items | An ordinary item, one with a case size, and one of each type you use: batch, expiry date, serial number |
| Barcodes | A label for each item, and one barcode the system does not know |
| Owners | Two owners with stock, if you hold stock for more than one |
| Locations | Receiving, reserve, pick, packing, dock, returns and suspense, and one locked location |
| Containers | Labelled pallets and totes, one of them mixed |
| Documents | A purchase order with several lines, a delivery and several orders, one larger than your stock |
| Equipment | The real handset, scanner, label printer, trolley and packing bench |

## How to record a result

Copy this table for each test, or put one row for each test in a spreadsheet.

| Field | Example |
| --- | --- |
| Test | REC-02 |
| Tester and role | A receiver, using an Operative account |
| Date and version | 12 March, 0.2.1 |
| Starting point | Order `PO-TEST-1` for 20 units, none received |
| What was done | Received 12, left the process, then received 8 |
| Expected | 20 received and 20 in stock |
| Actual | 20 received and 20 in stock |
| Result | Pass |
| Proof and notes | Receipt references, a screenshot, a problem number |

Use one of these results:

| Result | Meaning |
| --- | --- |
| Pass | The full expected result was seen and checked |
| Fail | Something was different |
| Blocked | It could not be run, because of an earlier problem |
| Not run | Nobody has tried it yet |
| Not needed | Outside your scope, with a reason and a name |

After a fix, run the failed test again, and any test before it that the fix could affect.

**Must** marks tests that protect stock, access or essential work. Pass every one in your scope before going live. **Should** marks tests to run and review. If something goes wrong, someone must accept it in writing.

## Access

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| ACC-01 | Sign in as each role and do a normal piece of its work. | Everything needed is available without an Admin account. | Must |
| ACC-02 | As an Operative, look for **Admin** pages and open the address of one directly. | The page is missing from the menu, and refused by its address. | Must |
| ACC-03 | Open the handset as each role. | Only the processes for that role appear. | Must |
| ACC-04 | Deactivate a test user, then try to sign in as them. | Sign-in is refused. | Must |
| ACC-05 | Reset a user's password and ask them to choose their own. | They must choose a new one before they can work. | Should |
| ACC-06 | Two people try to use the same trolley. | Only one can use it, and the message is clear. | Should |

## Items and locations

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| SET-01 | Receive 2 cases of an item with 12 units in a case. | Stock rises by 24 units. | Must |
| SET-02 | Try an order line with an item and owner from different clients. | The line is refused. | Must |
| SET-03 | Move goods to a location of each type and check them. | Containers stay whole, or become loose stock, as you intended. | Must |
| SET-04 | Scan a sample of printed location and item labels. | Each scan finds the right record. | Must |
| SET-05 | Import a file with one bad row. Check it, then load it. | The bad row is explained and not saved. Good rows load once. | Should |

## Receiving

Test each method you will use. See [receiving](../warehouse-processes/inbound/receiving/README.md).

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| REC-01 | Receive a whole purchase order line into a labelled pallet. | One receipt. Quantity, owner, pallet and location are right. | Must |
| REC-02 | Receive part, leave the process, then receive the rest. | The two receipts add up to the physical total. | Must |
| REC-03 | Try to receive more than expected, the wrong item, and a closed order. | Each is refused and no stock is added. | Must |
| REC-04 | Plan a delivery and mark it as arrived. | No stock is created. | Must |
| REC-05 | Book two deliveries into the same slot at the same time. | The second is refused. | Should |
| REC-06 | Receive an ASN pallet with several items. | All lines are saved together, with the right quantities. | Must |
| REC-07 | Receive a blind delivery with no document. | Stock appears with the right owner and receipt type. | Must |
| REC-08 | Leave out a required batch or expiry date, then enter it. | Nothing is saved until it is valid. It then shows on the stock. | Must |
| REC-09 | Receive an item that needs serial numbers. Scan one serial twice. | The repeat is refused. Each unit has its own serial. | Must |
| REC-10 | Disconnect the handset just after confirming a receipt, then reconnect. | One receipt exists. The operator can tell whether it was saved. | Must |
| REC-11 | Two people receive the last units of one line together. | The total never goes above the expected quantity. | Must |

## Moving and replenishing

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| MOV-01 | Put away a received pallet. | It leaves receiving and arrives in storage. The total does not change. | Must |
| MOV-02 | Accept a suggested location, then choose another valid one. | Both work, and the record matches the floor. | Should |
| MOV-03 | Move stock into and out of locked locations. | Each lock blocks the direction it covers. | Must |
| MOV-04 | Put away a pallet with stock reserved for an order. | It follows your setting. The supplied setting refuses the move. | Must |
| MOV-05 | Move a cage that holds other containers. | Everything inside moves with it. | Should |
| REP-01 | Set a minimum of 10 and maximum of 30, with 4 in the location and enough reserve. Run replenishment twice. | One request for 26. The second run adds nothing. | Must |
| REP-02 | Complete the task. | Reserve falls and the pick location rises by the same quantity. | Must |
| REP-03 | Move less than the task asks for. | The moved quantity is right, and the rest is easy to see. | Must |

## Orders and waves

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| ORD-01 | Create or import an order and check every line. | Client, owner, items, quantities and address are right. | Must |
| ORD-02 | Allocate an order, then ask again. | Stock is reserved once. On-hand stock does not change. | Must |
| ORD-03 | Order more than you have. | **Problem Orders** shows the shortage. Nothing is reserved twice. | Must |
| ORD-04 | Add stock and retry the short order. | The missing quantity is reserved. | Must |
| ORD-05 | Put an order on hold, then take it off. | It is not picked or shipped while on hold, and then continues. | Should |
| ORD-06 | Cancel an order before picking, and try one after picking. | The first releases its stock. The second is refused until the stock is unpicked. | Must |
| WAV-01 | Create a wave, allocate, cluster and release it. | Pick tasks cover every line once and appear on the handset. | Must |
| WAV-02 | Try to release a wave that is not fully reserved. | Release is refused, with a reason. | Must |
| WAV-03 | Stop the scheduler during allocation, then start it. | Waiting work continues, with no duplicates. | Should |

## Picking

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| PCK-01 | Pick one order into a tote and stage it. | The tote holds the right goods and the order shows as picked. | Must |
| PCK-02 | Pick several orders on one trolley. | Each tote holds only its own order. | Must |
| PCK-03 | Scan the wrong location, item and tote. | Each is refused, and nothing moves. | Must |
| PCK-04 | Complete a bulk pick for several orders. | The total is shared correctly between the orders. | Must |
| PCK-05 | Find fewer units than planned, and choose a reason. | The found quantity is saved. The rest follows your shortage setting. | Must |
| PCK-06 | Stop part-way. Ask another person to continue. | Nothing is picked twice, and the trolley is free to use. | Must |
| PCK-07 | Use **Unpick Stock** on a picked item. | The stock is free at its new location, and the order no longer counts it. | Should |

## Packing and dispatch

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| PAC-01 | Pack a tote into one carton, and another into two. | Cartons add up to the order. Stock has not left the warehouse. | Must |
| PAC-02 | Scan a wrong item, then too many of the right one. | Both are refused. | Must |
| PAC-03 | Close the browser before completing a carton. | The unfinished carton is not saved. The tote is unchanged. | Must |
| PAC-04 | Pack a mixed tote for several orders. | Each carton belongs to the right order. | Must |
| PAC-05 | Print a carton label and a delivery note. | They print, scan and match the contents. | Must |
| SHP-01 | Add cartons to a shipment, review them and ship. | Stock falls by exactly the shipped quantity. | Must |
| SHP-02 | Add a carton from the wrong location. Try to ship the same shipment twice. | Both are refused. | Must |
| SHP-03 | Ship one order in two shipments. | The order is complete only after the second. | Must |
| JRN-01 | Plan a journey with two drops, confirm the dock and load it. | Containers are asked for in reverse delivery order. | Must |
| JRN-02 | Try to load a container that belongs to another journey. | It is refused, and nothing is loaded. | Must |
| JRN-03 | Unload a container, reload it, close loading and dispatch. | Only loaded goods leave stock, and only at dispatch. | Must |
| JRN-04 | Close loading with a container missing. | It follows your left-off setting, and the goods stay in stock. | Must |

## Returns, inspection and stock control

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| RET-01 | Authorise a return and receive part of it. | The receipt is linked to the return, with the right quantity remaining. | Must |
| RET-02 | Try to receive more than was authorised. | It is refused. | Must |
| RET-03 | Apply your agreed hold to returned goods, such as a condition or location lock. Then allocate an order for the same item. | The held goods are not reserved. A location name alone does not hold them. | Must |
| QC-01 | Inspect goods, leave half-way, then continue. | Saved answers remain, and no step repeats. | Must |
| QC-02 | Finish with a pass and with a fail. | Only the actions you set up happen. Check stock condition and location. | Must |
| CNT-01 | Do a check count with a difference. | The difference is recorded. Stock does not change. | Must |
| CNT-02 | With **Location Count** set to correct stock (`COUNT`), count a location with a shortage and a surplus. | The location matches the count. Suspense holds the difference. | Must |
| CNT-03 | Resolve a suspense balance. | It clears, with a reason in the history. | Must |
| CNT-04 | Adjust stock without permission. | It is refused. | Must |
| INV-01 | Mark stock as damaged, then allocate an order. | Damaged stock is not reserved. | Must |
| INV-02 | Trace one batch from receipt to customer, and back again. | Every quantity is explained. | Must |

## Kits, staff planning and integrations

Run these only if they are in your scope.

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| KIT-01 | Complete part of a work order, then the rest. | Components fall and finished stock rises by the right amounts. | Must |
| KIT-02 | Complete more than your components allow. | It is refused, and no stock changes. | Must |
| PLN-01 | Create a rota, then start and stop an activity on the handset. | The shift and the recorded time show in Planning. | Should |
| INT-01 | Send an order from the other system, ship it and return the result. | References and quantities agree in both systems. | Must |
| INT-02 | Send the same message twice, using the retry key. | The work is recorded once. | Must |
| INT-03 | Send an unknown item. | It is refused, and the right person is told. | Must |

## Faults and recovery

Run these with the administrator.

| Test | Do this | Expected result | Level |
| --- | --- | --- | --- |
| OPS-01 | Turn off Wi-Fi during receiving, picking and packing. | People can find the last saved step and continue safely. | Must |
| OPS-02 | Restart the handset service during a pick. | The task can continue, with no double movement. | Must |
| OPS-03 | Switch off the printer, print, then switch it on. | The failed or waiting job can be found. A reprint does not repeat stock work. | Must |
| OPS-04 | Make a backup and restore it to a separate system. | Stock and orders match, and the time is within your limit. | Must |
| OPS-05 | Practise an upgrade on a copy of your system. | It finishes, and your own pages and settings are still right. | Should |
| OPS-06 | Run **Admin → Operations → Integrity** after the tests. | Nothing is reported that you cannot explain. | Must |

## Speed and peak volume

Agree the numbers with the supervisor first. The software does not set them for you.

1. Write down your busiest hour: receipts, orders, lines, users and handsets.
2. Load a realistic number of items, locations and past orders.
3. Have people receive, pick, pack and count at the same time, at that rate.
4. Measure how long a scan takes to answer, and how long a wave takes to allocate.
5. Check that stock still agrees afterwards.

## End-to-end journeys

These join the processes together. Use one set of references from start to finish, and hand over between real roles. Do not skip a stage by using stock prepared earlier.

| Journey | Path | Final check |
| --- | --- | --- |
| E2E-01 | Purchase order, two part receipts, putaway, order, wave, container pick, pack, shipment | Received, shipped and remaining stock agree |
| E2E-02 | Receipt to reserve, order short of stock, replenishment, retry, bulk pick, mixed packing, shipment | Every order gets the right quantity |
| E2E-03 | Short pick, count, suspense resolved, replacement stock, order completed | The difference is explained and the customer order is right |
| E2E-04 | Several orders, cages, journey with two drops, loading, dispatch | Loaded and shipped contents match the vehicle |
| E2E-05 | Shipment, return, inspection, part restocked and part held | Each returned unit is counted once |
| E2E-06 | E2E-01 with two owners and one shared item | Neither owner's stock is used for the other |

The [worked example](../warehouse-processes/reference-journey.md) gives steps and quantities for a similar journey.

Check each journey with this sum, for each item and owner:

**Opening + received + returned + adjustments - shipped = closing**

For example: 50 opening, plus 20 received, plus 2 returned, minus 1 adjusted, minus 7 shipped, leaves 64. Moves, reservations, picking and packing do not change the total. Include stock in totes, cartons and suspense.

## Order of work

1. Access, items and locations.
2. E2E-01, to find basic problems early.
3. The detailed tests in your scope.
4. Integrations, faults and speed.
5. All journeys again, on the version you will use live.

If the version or an important setting changes later, repeat the tests it affects and at least E2E-01.

## Sign off

You are ready to agree the result when:

- every **Must** test and journey in your scope has passed
- every **Should** test has been run, and open problems have an owner and an accepted workaround
- every stock difference has been explained
- people know how to recover from each fault you tested
- tests marked Not needed have a reason

| Area | Name | Version tested | Open problems accepted | Date |
| --- | --- | --- | --- | --- |
| Receiving | | | | |
| Stock control | | | | |
| Picking and packing | | | | |
| Dispatch | | | | |
| Administration | | | | |
| Integrations | | | | |

Keep the results with your site records. Passing these tests proves this set-up only. Then continue with the [go-live checklist](go-live-checklist.md).
