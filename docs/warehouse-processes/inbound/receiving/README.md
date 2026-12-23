# Receiving

Receiving records stock arriving at the warehouse and places it in a receiving location, usually inside a container (LPN). Warehouse Together currently supports four receiving patterns:

1. [PO Receipts](po-receipts.md) — Receive against a purchase order. This is the simplest / most common approach.
2. [Shipment Receipts](shipment-receipts.md) — Receipts against a pre-advised delivery. As the shipment contents are known, the user receives against the shipment, with an optional link back to a PO line. 
3. [ASN Receipts](asn-receipts.md) — This is a 'single scan' receiving process, which can be used when the shipment contents also have a pre-advised a container number. 
4. [Blind Receipts](blind-receipts.md) — Receive stock when there is no PO or shipment to match. This is usually not advised, as it does not provide the same level of control/auditability as other options.

All four receiving processes are completed on the handset. 

## Receiving access

Creating a receipt requires an active user with the **receiver**, **supervisor**, or **admin** role, or a role assigned to an active receiving handset process. The receipt API checks this permission for both browser sessions and handset tokens before recording stock. A picker without receiving access cannot create receipts by calling the API directly. Global integration API keys retain their existing application-wide access.

Delivery and ASN receipts linked to a PO count towards the same PO quantity as direct receipts. Receiving rejects quantities above the remaining demand and receipts against closed or cancelled documents.

## After Receiving

Every successful handset receipt creates a receipt record and inventory. The receipt carries the product, quantity, date, owner, and (when supplied) lot and expiry information. Inventory is put into the selected receiving location and, when an LPN is used, the selected container.

Use the [Receipts](receipts-and-follow-up.md) page to review the transaction and the stock-awaiting-putaway work to move received stock onward.

## Choosing a process

| What is known at the dock?                                        | Use                                      |
| ----------------------------------------------------------------- | ---------------------------------------- |
| A PO number and the goods should be checked against the order     | [PO Receipt](po-receipts.md)             |
| An inbound shipment reference and shipment lines                  | [Shipment Receipt](shipment-receipts.md) |
| A shipment with a container number already assigned to every line | [ASN Receipt](asn-receipts.md)           |
| No PO or shipment reference                                       | [Blind Receipt](blind-receipts.md)       |

## Receiving screens on the platform

The Receiving menu currently includes:

- **Inbound Process Overview** — the visual map from PO or inbound shipment, through a handset receipt, to a receipt record and stock awaiting putaway. It also shows Blind Receipt and the Goods In Diary relationship.
- **Purchase Orders** — find and manage POs; open their contents, edit the header, close them, or print a receiving worksheet.
- **Inbound Shipments** — find shipments, add a shipment, edit its details, and view its lines.
- **Inbound ASNs** — a filtered list of shipments where every line has a non-blank container number.
- **Receipts** — review receipt lines, including links to the PO and shipment line where applicable.
