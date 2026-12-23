# Putaway

## Stock awaiting putaway

After stock has been received, it is visible on the stock awaiting putaway page (**Inbound → Putaway → Stock Awaiting Putaway**). By default, this page will show any inventory in a location of type 'RECV' (Receiving).

Putaway changes the inventory location; it does not create a receipt or change the receipt quantity. Putaway is also not a mandatory process, and stock can be received directly into the storage location (however it is recommended in almost all scenarios).

## Perform putaway

Putaway moves received stock from a receiving location into a storage location. Warehouse Together uses the inventory movement processes for this work:

1. [Move Container](../inventory/movement/move-container.md) — use **Move LP** to move a complete license plate/container and its contained stock.
2. [Move Loose](../inventory/movement/move-loose.md) — use **Move Loose Stock** to move a requested quantity of loose, unallocated stock by SKU.

Both processes can be configured with a [directed putaway rule](directed-putaway.md) which will suggest to the user where to put the product away. 

## Directed putaway

A directed putaway rule is a configured search that recommends a location for putaway. The rule ranks valid candidate locations for the container and returns a preferred `location_id` for the handset to show as a suggestion.

The operator still scans or enters the destination. The process can be configured either to:

- **Advise** - show the suggested location and allow a different valid location, with or without a warning.
- **Enforce** - require the suggested location when the rule returns one.

If the rule fails or returns no match, the handset falls back to manual destination entry. The normal movement validation still applies in either mode.

As the rules are defined in SQL, different rules can be applied based on any queryable ruleset.

See [Configure directed putaway](directed-putaway.md) for the rule contract, process settings, and installed example.
