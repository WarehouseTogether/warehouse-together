# Location locks and traceability

Use location controls to keep stock out of unsuitable operations while it is investigated. The inventory controller owns the hold reason and review; operators follow the resulting movement and allocation restrictions.

## Hold and release a location

1. Locate the stock in **Inventory By Location** and record affected products, owners, containers, and open work.
2. In **Location Locks**, inspect **Location Lock Status** and existing locks before creating or applying another lock through the configured location controls.
3. Record the approved reason/comment and the required **IN** and **OUT** restrictions. Confirm which locations the lock covers.
4. Verify the resulting status and coordinate existing pick/replenishment work with the supervisor. Do not assume a new lock cancels previously generated work.
5. When the cause is resolved, open the intended lock's release action, check its reason, restrictions, and affected locations, and release it.
6. Recheck effective location status: another lock may still apply. Resume affected work only after the supervisor confirms eligibility.

An IN restriction controls movement into the location; an OUT restriction controls movement out. Allocation also depends on location type, stock status, and configured rules. Test the required combination for quarantine, returns, and damaged stock during setup rather than relying on a location's name.

## Trace a stock layer

Start with **Receiving → Receipts** for the receipt reference and its PO/shipment links. Follow product, owner, container, receipt, lot, and expiry through inventory views and **Inventory Transactions**. For outbound investigation, compare order/allocation records, final carton contents, and outbound shipment lines.

Trace both directions in the site's acceptance test: from a supplier receipt to remaining/shipped quantities, and from a shipped order back to its source stock. Record any split containers or repacking steps. Receipt attributes alone do not prove serial-number enforcement or a complete recall workflow.

## Damaged or returned stock

Identify and segregate the physical goods under the site's agreed policy. Apply a blocking [stock condition](stock-conditions.md) to the affected quantity and use location locks where needed. Inspect outstanding allocations with the supervisor. Use [counts and reconciliation](counting-and-reconciliation.md) for quantity corrections and [returns](../returns/README.md) for customer returns. Moving stock to a location labelled 'damaged' or 'returns' does not record an inspection decision by itself.
