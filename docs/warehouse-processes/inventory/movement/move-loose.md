# Move Loose

Use **Move Loose Stock** when inventory has no source container and only part of the available SKU quantity should be moved. For putaway, it is normally found at **Inbound → Put Away → Move Loose**.

## Handset steps

1. At **Enter Location - Scan From Location**, scan the source location. A configured `From_Location` skips this prompt.
2. At the SKU step, scan or enter the product.
3. At **Enter Quantity**, enter the quantity. The process starts with the product’s `default_pick_uom` and converts the entered quantity to base quantity.
4. The handset checks that enough quantity is available at the source location. Only unallocated quantity is available to this process.
5. If configured, the handset resolves and displays a directed destination. Otherwise, or when no match is found, scan the destination manually.
6. The destination must exist. A directed alternative is blocked, confirmed with a warning, or silently allowed according to `directed_override_behavior`.
7. Submit the move. The handset shows **Success!** and returns to the source-location flow.

The handset sends the move with no source or destination container. The inventory service can split an inventory row when only part of its available quantity is moved, never moves allocated portions, and fails if the requested quantity cannot be fulfilled. Source and destination inventory are merged where the location types allow it.

## Move Loose settings

| Setting | Effect |
| --- | --- |
| `From_Location` | Optional fixed source location. When blank, the operator scans the source location. |
| `directed_search_rule` | Optional rule used to suggest a destination. |
| `directed_override_behavior` | `force_suggested_location`, `allow_override_with_warning`, or `allow_override_without_warning`. |

See [Configure directed putaway](../../putaway/directed-putaway.md) for the search-rule setup.
