# Putaway

Putaway moves received stock from the receiving location to storage, where it can be picked. It is done by receivers or putaway operators, normally on the handset. The Operative, Stock Control, Shift Manager and Superuser groups can use it.

Putaway changes where the stock is. It does not create a receipt or change the quantity received. The system does not force it: stock can be received straight into a storage location, but a separate putaway step keeps the dock and the shelves easier to check.

## Before you start

- Finish any [inspection](../inspections.md) first. Moving goods with an open inspection makes the inspection fail with a stock changed message.
- Check that the container label is readable.
- Know where the goods may be stored, or follow the suggestion if your site uses [directed putaway](directed-putaway.md).

## Stock awaiting putaway

Open **Inbound → Putaway → Stock Awaiting Putaway**. It lists stock in every location whose location type is `RECV`. Each row shows:

| Column | Use it to |
| --- | --- |
| **Putaway Mode** | See whether the row is a whole container or loose stock |
| **Container / LPN**, **Container Type** | Match the label |
| **Current Location** | Find the goods |
| **Product(s)**, **Owner(s)**, **Receipt(s)**, **Lot(s)** | Confirm the contents |
| **On Hand**, **Allocated**, **Available** | See whether any of it is already reserved for an order |

If received stock is missing from the page, check that its location has the type `RECV` in **Configuration → Locations**. Loose stock that is fully allocated is not listed.

## Perform putaway

Use the handset when you are moving the goods. Use the platform to record a move that has already been made, or when a handset is not available.

### On the handset

| Goods | Menu in the base installation | Guide |
| --- | --- | --- |
| A whole container | **Inbound → Put Away → Put Away LP** | [Move Container](../inventory/movement/move-container.md) |
| Loose stock, or part of a location | **Inbound → Put Away → Move Loose** | [Move Loose](../inventory/movement/move-loose.md) |

To put away a container:

1. At **Enter or Scan Container ID**, scan the LPN. The base installation accepts containers of type `LPN` picked up from the area `RECV`.
2. Take the container to the location. If there is a suggestion, the prompt shows it: **Enter New Location ID (Suggested: ...)**.
3. Scan the location label. If it differs from the suggestion, you may be asked to confirm.
4. Wait for **Success: Container moved** before you leave.

To put away loose stock:

1. Scan the location you are taking it from, then the product.
2. Enter the quantity and check the unit.
3. If the location holds more than one lot, receipt or owner of that product, choose which stock you moved.
4. Scan the destination and wait for **Success!**

### On the platform

1. Open **Stock Awaiting Putaway** and select the row.
2. Choose **Put Away Container** or **Put Away Loose Stock**.
3. For loose stock, enter the **Quantity to Move**. For a container, everything inside it moves, including containers nested within it.
4. Enter the **Destination Location**, then choose **Confirm Container Putaway** or **Confirm Putaway**.

The platform does not use directed putaway rules. If someone else moved the stock while the page was open, it asks you to refresh and try again.

## Worked example

Receiving put 216 mugs into three containers in `INB`. The values are examples.

| Container | Quantity | Put away to |
| --- | --- | --- |
| `LP00000101` | 72 | `B-01-01` |
| `LP00000102` | 96 | `B-01-02` |
| `LP00000103` | 48 | `B-01-03` |

After the first two moves, **Stock Awaiting Putaway** shows one row for 48. After the third, there are none. **Inventory By Location** shows 72 + 96 + 48 = 216 in storage, and the receipts still total 216.

## What changes

- The stock and container have the new location. Product, owner, lot, expiry and receipt stay the same.
- **Stock → Inventory → Inventory Transactions** records the move and who made it.
- Some location types are set to remove the container when stock arrives. There the stock becomes loose and the LPN is no longer needed. See [Move Container](../inventory/movement/move-container.md).
- Stock on hold is still on hold. Putaway does not release it.

## Directed putaway

A directed putaway rule suggests a location when the operator scans the goods. The site chooses how strict it is:

- **Advise:** show the suggestion and allow a different location, with or without a warning.
- **Enforce:** require the suggested location when the rule returns one.

In the base installation, **Put Away LP** suggests an empty location in the `BULK` area. **Move Loose** makes no suggestion. See [Configure directed putaway](directed-putaway.md).

## Problems

| Problem | What to do |
| --- | --- |
| The container cannot be picked up from here | The base process only accepts pickups from the `RECV` area. For other moves, use the general container move. |
| The container holds allocated stock | The base installation blocks this move. Ask the supervisor before you change anything. |
| The destination holds the same product for another owner | Choose another location |
| The destination is locked | Choose another location, and tell stock control if the lock looks wrong |
| The suggested location is not empty | Another operator may have had the same suggestion. Scan another valid location if allowed, or scan the container again. |
| **Directed destination is required for this move** | The site enforces suggestions. Use the location shown, or ask the supervisor. |
| No confirmation appeared | Look up the container before you move it again |
