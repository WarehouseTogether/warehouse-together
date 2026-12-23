# Inventory

Inventory control keeps physical stock, recorded stock, and reservations consistent after receiving. The inventory controller owns discrepancies and audit review; warehouse operators perform authorised movements and counts.

- [Movement](movement/README.md) — move loose stock or a complete container.
- [Counts, adjustments, and reconciliation](counting-and-reconciliation.md) — check counts, committing counts, reason codes, and suspense resolution.
- [Location locks and traceability](holds-and-traceability.md) — restrict movements and investigate receipt-to-shipment history.
- [Stock conditions](stock-conditions.md) — mark damaged or held quantities and control their availability for fulfilment.

Use **Inventory By Product** and **Inventory By Location** to inspect stock, and **Inventory Transactions** for recorded changes. Compare the correct owner, container, lot, and receipt layer, not only product totals. Allocation reserves part of on-hand stock; it does not add stock.

After correcting availability, hand affected orders back to the supervisor for [allocation recovery](../exceptions.md). For returned goods, use the [returns guide](../returns/README.md) before releasing stock for reuse.
