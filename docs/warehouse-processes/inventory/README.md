# Inventory

Inventory control keeps three things in agreement after goods are received: the stock on the shelf, the stock on record, and the stock promised to orders. The **Stock Control** role owns discrepancies and audit review. Operatives look up stock, move it and report what does not match. Shift managers decide what happens to the work affected by a discrepancy.

## Guides in this section

- [Movement](movement/README.md): move a container, loose stock or everything in a location.
- [Counts, adjustments, and reconciliation](counting-and-reconciliation.md): request counts, count a location, read variances and clear suspense.
- [Adjust stock](adjustments.md): add or remove a known quantity, choose reason codes and post write-offs.
- [Location locks and traceability](holds-and-traceability.md): stop movement in or out of a location and trace stock from receipt to shipment.
- [Stock conditions](stock-conditions.md): mark damaged or held quantities and control whether they can be used for orders.
- [Serial numbers](serial-numbers.md): choose when serials are captured and see what each process asks for.

## What a stock line records

One physical pile can be several stock lines. Each line has one product, owner, location, container (or none), receipt, lot, expiry date, condition and, for some products, serial number. Two piles that differ in any of these stay separate.

Check the whole line when you investigate, not only the product total. Ten units that belong to one owner cannot cover a shortage of ten for another.

| Term | Meaning |
| --- | --- |
| On hand | The quantity recorded in the location. |
| Allocated | The part of on hand that is reserved for work. It is not extra stock and it has not moved. |
| **Held (pending count)** | Stock kept back after a short pick or short replenishment, until someone counts the location. |
| Available | On hand less reservations, where the condition and location permit use for orders. |
| Suspense | A holding location for differences that are still being investigated. |

For example, a location holds 20 units: 6 are allocated to orders and 4 are held pending a count. On hand is 20 and 10 are free.

## Which screen answers which question

Open these pages on the platform. The pages you see depend on your role.

| Question | Page |
| --- | --- |
| How much of this product do we have altogether? | **Stock → Inventory → Inventory By Product** |
| Where is it, and how much is reserved or held? | **Stock → Inventory → Inventory By Location** |
| Which owner, lot or receipt does this line belong to? | **Stock → Inventory → Stock Conditions**, then **All Stock** or a condition code |
| How much is damaged or blocked? | **Stock → Inventory → Stock Conditions** |
| Which serial numbers are on hand? | The **Serials** number on **Inventory By Product** or **Inventory By Location** |
| Who changed this stock, when and why? | **Stock → Inventory → Inventory Transactions** |
| Which differences are still under investigation? | **Stock → Inventory → Suspense Workbench** |
| Where is this container and what is in it? | **Stock → Containers → Containers**, then **View Contents** |
| Is this location locked? | **Stock → Location Locks → Location Lock Status** |
| Which counts are waiting? | **Stock → Counts → Count Task Queue** |
| What did past counts find? | **Stock → Counts → Count History** and **Count Variances** |
| What still needs putting away? | **Inbound → Putaway → Stock Awaiting Putaway** |
| Which pick locations are low? | **Replenishment → Locations Below Min** |

On the handset, use **Other → Inventory → Stock Enquiry**. Scan a product, location or LPN to see its stock. See [stock enquiry](../handset-enquiry-print-arrival.md#stock-enquiry).

### Read the figures correctly

- **Inventory By Product** has one row for each product and condition. **Total Quantity** covers every location, including suspense, so it can be higher than the stock you can pick.
- **Inventory By Location** does not show the owner or lot. Use the stock condition view when those matter.
- **Available** in the stock condition view counts only stock with a usable condition, in a location type marked **Pick From**, without an OUT lock and outside suspense. Stock in reserve can therefore show an available quantity of zero.
- **Inventory Transactions** shows the latest 1,000 changes across the warehouse. On a busy site that may cover only a short period, so look soon after a problem is reported.

## Who can do what

| Task | Roles on a standard installation |
| --- | --- |
| Look up stock on the platform or handset | Operative, Shift Manager, Stock Control, Superuser |
| Count a location or adjust stock on the handset | Shift Manager, Stock Control, Superuser |
| Request counts, lock locations, change conditions, resolve suspense | Shift Manager, Stock Control, Superuser |
| Set up reason codes and condition codes | Superuser |

Admin can use every page.

## Choose the right correction

| What you found | What to do |
| --- | --- |
| The stock is right but in the wrong place | [Move it](movement/README.md). Do not adjust one location down and the other up. |
| The recorded quantity may be wrong | [Count the location](counting-and-reconciliation.md). |
| You know exactly what was lost, broken or found | [Adjust the stock](adjustments.md). |
| The stock is there but must not be used | [Change its condition](stock-conditions.md). |
| Nothing should enter or leave the location | [Lock the location](holds-and-traceability.md). |
| The stock was picked or packed by mistake | Correct the pick or pack. See [exceptions](../exceptions.md). |

After you correct availability, tell the shift manager so that affected orders can be checked. See [allocation recovery](../exceptions.md). For returned goods, follow the [returns guide](../returns/README.md) before you release the stock.

## Daily check

1. Open **Count Task Queue** and look for counts nobody has started, especially those with a reference beginning `SHORT PICK COUNT`. They are holding stock back.
2. Open **Suspense Workbench**. Give every balance an owner and a date for a decision.
3. Open **Location Lock Status** and check that each lock is still needed.
4. Open **Stock Conditions** and review quantities in blocked conditions.
5. Look through **Inventory Transactions** for adjustments nobody recognises.
