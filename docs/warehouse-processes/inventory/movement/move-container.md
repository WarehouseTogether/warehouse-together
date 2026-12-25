# Move Container

Use **Move LP** when stock is in an LPN or other container and the whole container moves together. Operatives use it mainly for putaway. It is normally found at **Inbound → Put Away → Put Away LP**. The entry may show as **Move LP**.

To move loose stock, use [Move Loose](move-loose.md).

## Before you start

- The container has a label that scans.
- On a standard installation, the container type is `LPN` and it is in the `RECV` area. An administrator can widen this.
- None of the stock in the container is reserved for orders.
- You can reach the destination and it has room. The system does not measure free space when you enter a location yourself.

## Handset steps

1. At **Enter or Scan Container ID**, scan the container.
2. The handset checks the container type, area and reserved stock. If a check fails, it tells you why and returns to the container scan.
3. If a search rule is set, the handset looks for a suggested destination and shows it in the next prompt. If it finds none, choose a suitable location yourself.
4. Take the container to the destination.
5. At **Enter New Location ID**, scan the location label. The move is sent as soon as the location is accepted. There is no separate confirmation screen, so scan only when the container is in place.
6. If you scan a location other than the suggested one, the handset may ask you to confirm it, depending on the settings. Choose **Yes** to use your location or **No** to scan again.
7. Wait for **Success: Container moved**. The handset is ready for the next container.

### Worked example

Pallet `LPN-100` (an example) is in receiving with 48 units of one product and a smaller container inside it holding 12 of another.

1. You scan `LPN-100`. The handset suggests `A05`.
2. You place the pallet and scan `A05`.
3. Both containers and all 60 units now show in `A05`. Nothing remains in receiving for this pallet.

## What the move changes

The move includes the scanned container and every container inside it. It is all or nothing: the process never moves part of a container.

If the destination's location type is set to explode containers, the stock is stored loose there. It loses its link to the container. This suits a pick shelf, where units are taken out of the pallet. After that, use [Move Loose](move-loose.md) for the stock.

The move does not change ownership, lot, expiry, condition or quantity.

## Allocation protection

| Setting value | Effect |
| --- | --- |
| `disallow_if_container_contains_allocated_stock` | Refuse the move when any stock in the container is reserved, including stock already picked or packed. This is the standard setting for **Move LP**. |
| `allow_all_stock_moves` | Allow the move. Reservations stay with the stock. |

The check covers containers inside the scanned one. It happens before anything moves.

## Move LP settings

| Setting | Installed default | Effect |
| --- | --- | --- |
| `allowed_container_types` | `LPN` | Comma-separated container types that can be scanned. Blank allows all types. |
| `allowed_pickup_areas` | `RECV` | Comma-separated areas the container can be moved from. Blank allows all areas. |
| `allowed_dropoff_areas` | Blank | Comma-separated areas the container can be moved to. Blank allows all areas. |
| `directed_search_rule` | `findEmptyPutaway` | Search rule used to suggest a destination. Blank turns suggestions off. |
| `directed_override_behavior` | Warning | Whether another location is blocked, confirmed with a warning, or allowed. |
| `prevent_move_if_allocated` | `disallow_if_container_contains_allocated_stock` | Allocation protection described above. |

The restriction to `RECV` means the standard process is for putaway only. For general container moves, an administrator can add a second copy of the process with a wider pickup area and its own menu entry. See [set up handset processes](../../../user-guide/admin/handset-processes.md) and [configure directed putaway](../../putaway/directed-putaway.md).

A standard installation also uses the same process for cages (**Move Cage**) and picked totes (**Move Picked Totes**). Those copies allow reserved stock.

## Problems and what to do

| Message or problem | What to do |
| --- | --- |
| **Move blocked due to allocation policy** | Leave the container where it is. The supervisor checks which order or task needs the stock. |
| **Container type is not allowed** | Check the label. Use the process meant for that container type. |
| **Container is not in an allowed pickup area** | Check where the system says the container is. It may already have been put away. |
| The destination is not accepted | Check the label, the allowed areas and any [location lock](../holds-and-traceability.md). |
| The network fails after you scan the destination | Look up the container on **Stock → Containers → Containers** or with **Stock Enquiry** before you try again. |

## Related guides

- [Movement overview](README.md)
- [Putaway](../../putaway/README.md)
