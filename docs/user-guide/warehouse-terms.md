# Warehouse terms

Use this reference alongside the [warehouse process map](../warehouse-processes/README.md). Page names and configured statuses may differ at your site.

## Goods and who owns them

| Term | Plain-English meaning |
| --- | --- |
| SKU / item / product | The identifier for the kind of goods, rather than one physical unit. |
| Client / owner | The client is the business served; the owner identifies whose stock is held within that client. |
| UOM / base quantity | Unit of measure, such as case or each. Base quantity is the quantity after converting to the product's stock unit. |
| Lot / batch | Goods made or supplied together. Both words mean the same thing here. |
| Expiry | The date after which goods should not be used. |
| Receipt layer | Stock from one receipt, kept apart from the same item received at another time. |
| Serial number | An identifier for one single unit. See [serial numbers](../warehouse-processes/inventory/serial-numbers.md). |
| Kit | An item made up from other items. See [kitting](../warehouse-processes/kitting.md). |

## Places and equipment

| Term | Plain-English meaning |
| --- | --- |
| Location | One address where stock is recorded. |
| Location type | The rules a group of locations shares, such as whether orders can be picked from them. |
| Zone / area | A zone is a group of locations. An area is a group of zones. |
| Pickface / reserve | A location used for picking, and a stock source used to top it up. Location settings determine eligibility. |
| LPN / LP / container | A licence-plate identifier identifies a pallet, tote or other container and its contents. |
| Equipment | Something an operator uses to carry goods, such as a trolley. It has its own location for the stock on it. |
| Dock | A door or bay where vehicles load or unload. |

## Goods coming in

| Term | Plain-English meaning |
| --- | --- |
| Purchase order (PO) | A document stating the goods expected from a supplier. |
| ASN | Advance shipping notice: details of goods expected in an incoming shipment. |
| Goods in diary | The bookings for vehicles bringing goods. See [goods in diary](../warehouse-processes/inbound/goods-in-diary.md). |
| Receipt | The saved record of goods received. Saving a receipt creates stock; merely planning an arrival does not. |
| Blind receipt | Receiving goods with no document to compare them with. |
| Putaway | Moving received goods to their storage location. |
| RMA | Return authorisation reference identifying customer goods expected back. |

## Stock

| Term | Plain-English meaning |
| --- | --- |
| On-hand / allocated | Stock physically recorded in the warehouse, and the part reserved for work. Allocation is not extra stock. |
| Unallocated | On-hand stock that is not reserved. |
| Replenishment | A planned stock move, usually from reserve to a pickface. |
| QC / inspection | Quality checks against particular stock. Starting a check does not automatically hold the goods. |
| Condition / location lock | A restriction on particular stock, or on movement at an address. Releasing one does not release the other. |
| Count variance / suspense | A difference between counted and recorded stock, and the balancing quantity awaiting investigation after a committing count. |
| Adjustment | A correction to a stock quantity, with a reason. |

For example, a location holds 100 units on hand and 30 are allocated to orders. Unallocated stock is 70. The shelf still holds 100 until someone picks.

## Orders going out

| Term | Plain-English meaning |
| --- | --- |
| Wave / clustering | A group of outbound orders, and the step that turns reservations into pick tasks and destination containers. |
| Released task | Work made available for operators to carry out. It has not necessarily started. |
| Fulfilment quantity / short | The quantity still intended to satisfy an order, and an accepted shortage. The original ordered quantity remains useful for comparison. |
| Packing | Transferring picked goods into final cartons. It does not confirm departure. |
| Shipment / journey | Goods grouped for a delivery, and a vehicle/departure plan that can group shipments for loading. |
| Dispatch | Confirmation that issues departing stock out of warehouse inventory. Loading alone does not do this. |

## The application

| Term | Plain-English meaning |
| --- | --- |
| Platform | The browser application used to plan, review and maintain warehouse work. |
| Handset | The scanner or mobile workflow used on the warehouse floor. |
| Handset process / app | The script that asks the questions, and the menu button that starts it. |
| Permission group | A set of access rights given to people. Also called a role. |
| View | Saved filters, sorting and columns for a table. |
| Allocation template | The rules for choosing which stock to reserve. |
| Scheduled job | Work the system repeats by itself, such as allocation. |
| Print queue | The list of labels waiting for a printer. |

For a connected example with quantities, follow the [receiving-to-dispatch walkthrough](../warehouse-processes/reference-journey.md).
