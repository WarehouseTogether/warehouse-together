# Move Container

Use **Move LP** when stock is held in a license plate or other container and the whole container should move together. For putaway, it is normally found at **Inbound → Put Away → Put Away LP**.

## Handset steps

1. At **Enter or Scan Container ID**, scan the container. The process can restrict the container type and pickup area through its settings.
2. If a directed-move search rule is configured, the handset looks up a suggested destination. If there is no match, enter a destination manually.
3. At **Enter New Location ID**, enter or scan the destination.
4. The destination is validated. A configured dropoff-area restriction is also checked. If a directed destination was suggested, a manual alternative is blocked, warned about, or silently allowed according to the override setting.
5. Confirm the move. The process shows **Success: Container moved** and returns to container scanning.

The move includes the scanned container and its descendant containers. It is all-or-nothing: the process does not move only part of a container hierarchy. The inventory service updates the move in one transaction, merges compatible inventory records where allowed, and updates the container location unless the destination location type explodes containers. An exploding destination removes the container link from the moved inventory rows.

## Allocation protection

The installed default blocks a move when the container hierarchy contains `ALLOCATED` or `COMMITTED` stock. The setting can instead:

| Setting | Effect |
| --- | --- |
| `allow_all_stock_moves` | Allow the move regardless of active allocations. |
| `disallow_if_container_contains_allocated_stock` | Block when allocated stock is present. |
| `disallow_if_container_contains_allocated_or_committed_stock` | Block when allocated or committed stock is present. |

The check occurs before any stock is moved.

## Move LP settings

| Setting | Installed default | Effect |
| --- | --- | --- |
| `allowed_container_types` | `LPN` | Comma-separated container types accepted for pickup; blank allows all types. |
| `allowed_pickup_areas` | `RECV` | Comma-separated source areas accepted; blank allows all areas. |
| `allowed_dropoff_areas` | Blank | Comma-separated destination areas accepted; blank allows all areas. |
| `directed_search_rule` | `findEmptyPutaway` | Search rule used to suggest a destination; blank disables suggestions. |
| `directed_override_behavior` | Warning mode | Whether a manually entered alternative is blocked, confirmed with a warning, or silently allowed. |
| `prevent_move_if_allocated` | `disallow_if_container_contains_allocated_or_committed_stock` | Allocation protection policy described above. |

See [Configure directed putaway](../../putaway/directed-putaway.md) for the search-rule setup.
