# Stock enquiry, label reprinting and inbound arrival

These processes use the existing handset layout and operational APIs. The handset catalogue installs them for the appropriate existing warehouse roles; menus depend on the signed-in user's role.

## Stock Enquiry

Open **Other → Inventory → Stock Enquiry** and scan a SKU, active product barcode, location or LP. One match opens immediately. Multiple matches, including a shared product barcode or a value used for both an LP and a location, appear in a choice list labelled by record type and identifier. No match returns an explanatory message and another scan opportunity.

Stock records show product, base-unit quantity, allocated/unallocated quantity, location, LP or loose stock, owner, lot, expiry and receipt where available. Use **Next** and **Previous** for further records, **Refresh** to reload, or **Scan again**. Unallocated quantity is not a promise that allocation rules or location restrictions permit picking.

An LP enquiry shows stock directly in that LP. **Child LPs** opens nested containers without treating an empty parent as an empty hierarchy. **Back** returns to the parent enquiry. The process is read-only and does not claim warehouse tasks.

## Print / Reprint Label

Open **Other → Print / Reprint Label**. Choose a label template, scan or enter its declared parameter values, choose an active label printer, enter copies and review before selecting **Print**. The standard `container_id`, `location_id` and `product_id` parameters must identify an existing record. Printing does not create a container or receive stock.

The process uses the existing label print queue. **Label queued** acknowledges a job; collect and verify the physical print. After a timeout or uncertain response, check the print queue and printer before manually reprinting. The handset does not automatically repeat a print submission.

Per-install settings:

- `allowed_label_pages`: comma-separated page names; blank permits the active label templates returned by the existing printing service. Configure a subset for specialist operator menus. Handset printable access follows the printing API's existing identity behavior, not browser page permissions.
- `max_copies`: maximum per request, default 20.

The standard Licence Plate Label now binds its barcode to `container_id` in both the visual layout and ZPL, replacing the fixed sample barcode. Printer-command characters are rejected in handset parameter input. Document/report printing remains separate from this label process.

## Inbound Arrival

Open **Inbound → Receive → Inbound Arrival**, scan an existing inbound delivery reference or ID, verify the delivery and receiving slot, then choose **Confirm arrival**. This updates only delivery status to `ARRIVED`; it does not receive goods, move stock or complete putaway.

The handset accepts `OPEN` or `DUE`. Already-arrived deliveries show their current state without another update. Receiving, held, closed, cancelled and unknown states are not moved backwards by this flow. **Back** cancels before submission.

The delivery is read again after confirmation; a changed status stops the update. A lost update response is reconciled by reading status, without automatically replaying the update. The existing generic delivery API has no expected-status/version precondition, so this client recheck does not eliminate a concurrent change between that read and the update. Do not claim atomic compare-and-set behavior; stronger server-side transition enforcement would require a separately authorised API change.

## Movement scope

Splitting quantities belongs to movement. Whole-LP and loose-stock handset moves are unchanged. The movement API supports source/destination containers, but the current loose-stock handset flow supplies neither. A future LP-quantity option should extend that flow and retain the engine's unallocated-stock, owner and traceability rules rather than introduce a separate splitting engine.

## Verification on 20 September 2026

Installed only these three new processes (local install IDs 29–31). Updated the LP label through the page-version workflow, version 1727, and its packaged configuration. No APIs were added or edited.

Browser checks: the handset menu exposes all three; A01B03 opens a location enquiry; TestItem opens SKU stock with Next reaching page 2 of 15; W118_C001 opens its LP enquiry with six allocated units. Printing reaches the correct LP/printer/copies confirmation, then Back cancels. IB000005 reaches arrival confirmation from OPEN, then Back cancels. The rendered LP preview displays W118_C001 instead of the sample barcode.

All 164 handset/printing checks passed, and the packaged page catalogue validates. Automated tests cover scan ambiguity across types and multiple barcode matches, collection/stock pagination, scoped stock reads, cancellation, arrival state guards and changed-status checks, lost-response recovery, parameter validation, print payloads and catalogue discovery. Physical printing and a real delivery status mutation were deliberately not performed during these UI checks. Target scanner and printer hardware acceptance remains separate.
