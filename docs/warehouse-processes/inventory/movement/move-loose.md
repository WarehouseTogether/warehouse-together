# Move Loose

Use **Move Loose Stock** when stock is not in a container and you want to move some or all of one product. It is normally found at **Inbound → Put Away → Move Loose**. The entry may show as **Put Away Loose Stock**.

To move a container, use [Move Container](move-container.md). This process cannot take stock out of a container or put it into one.

## Before you start

- The stock is recorded as loose in the source location. Check with **Stock Enquiry** if you are unsure.
- The quantity you want is free. Allocated stock and stock held for a count cannot be moved here.
- You know the destination, or your site has set up suggestions.

## Handset steps

1. At **Enter Location - Scan From Location**, scan the source location. If the administrator has set a fixed source, this step is skipped.
2. At **Scan SKU - Scan Product Code**, scan the product.
3. At **Enter Quantity**, enter how much you are moving. The process starts with the product's default pick unit and converts it to base units.
4. If the location holds more than one kind of free stock for the product, the handset asks **Which stock was moved?** Choose the line that matches the goods in your hand. Check owner, lot, expiry and condition.
5. At **Scan To Location**, scan the destination. If a search rule is set, the prompt shows a suggested location. Another location may be blocked, confirmed with a warning or allowed, depending on the settings.
6. Wait for **Success!** The move is sent when you scan the destination. There is no separate confirmation screen.

### Worked example

Receiving location `RECV-01` (an example) has 50 loose units: 30 from lot L1 and 20 from lot L2. You put away 20 units of lot L2 in `A07`.

1. Scan `RECV-01`, then the product.
2. Enter `20`.
3. At **Which stock was moved?**, choose lot L2.
4. Scan `A07`.

`RECV-01` now holds 30 units of L1. `A07` holds 20 units of L2. The total is still 50.

## Quantities and units

Check the unit shown before you enter a number. If the unit is a case of 6 and you enter `2`, 12 base units move. See [prepare an item](../../../user-guide/master-data.md#prepare-an-item-for-receiving-and-picking) for units of measure.

## What the move changes

Only the quantity you enter moves. The rest stays where it is. The stock keeps its owner, lot, receipt, condition and serial number. If matching stock is already at the destination, the two lines may be joined.

The process never moves reserved stock, and it fails as a whole if the full quantity is not free.

## Move Loose settings

| Setting | Effect |
| --- | --- |
| `From_Location` | A fixed source location. When blank, the operator scans one. |
| `directed_search_rule` | Search rule used to suggest a destination. It is blank on a standard installation, so there is no suggestion. |
| `directed_override_behavior` | `force_suggested_location` blocks other locations, `allow_override_with_warning` asks for confirmation, and `allow_override_without_warning` allows them. |

See [Configure directed putaway](../../putaway/directed-putaway.md) for the search-rule setup.

## Problems and what to do

| Message or problem | What to do |
| --- | --- |
| **Insufficient quantity in source location** | The message shows the free loose stock. Check for reservations, a hold pending a count, or stock recorded in a container. |
| The product is not found | Check the barcode. An administrator can add it to the item. |
| The destination is refused | Check the label, any [location lock](../holds-and-traceability.md), and whether another owner's stock of the same product is there. |
| The lot on the goods is not in the list | Stop. The stock is recorded wrongly or is in the wrong place. Ask Stock Control to [count the location](../counting-and-reconciliation.md). |
| The network fails after you scan the destination | Check both locations with **Stock Enquiry** before you try again. |

## Related guides

- [Movement overview](README.md)
- [Putaway](../../putaway/README.md)
