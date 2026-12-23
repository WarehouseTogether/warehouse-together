# ASN Receipts

An ASN (advance shipping notice) is represented in Warehouse Together as an inbound shipment whose lines already have container numbers. Receive it with the dedicated **Receive ASN** handset process. This keeps ASN activity distinct in receipt history while reusing the standard receipt and traceability engine.

## What makes a shipment an ASN

Open **Receiving → Inbound ASNs** to see the ASN list. A shipment appears there only when:

- it has at least one shipment line; and
- every shipment line has a non-blank container number.

The ASN list shows the shipment reference, client, shipment type, status, planned start, total expected units, and the pre-advised container numbers.

If even one line has no container number, the shipment is not shown in this list. That does not necessarily make the shipment unusable; it simply is not complete enough for the ASN view.

## Create the pre-advice

1. Create or open the shipment in **Inbound Shipments**.
2. Add its lines from PO lines where appropriate, or add shipment lines through the configured shipment-line workflow.
3. Enter a container number on every line. A line can carry an optional container number and an expected quantity.
4. Confirm that **Inbound ASNs** lists the shipment before the truck arrives.

When a line is added from a PO, the platform carries the PO’s product and owner relationship and checks the quantity against the PO amount still available to plan.

## Receive the ASN on the handset

Use **Receive → Receive ASN**:

1. Scan the physical pre-advised container.
2. Review the shipment, client, products, expected/received/proposed quantities, linked PO lines, and pre-advised traceability values.
3. Confirm the safe remaining quantities or choose **Adjust** when partial receipt is permitted.
4. Confirm or correct lot, expiry, and configured custom attributes according to the process settings. Serial-number pre-advice is blocked until serial inventory is supported.
5. Confirm the receipt. Every open line on the container is validated and committed together; if one line fails, no stock or receipt rows remain.
6. Review the completion message, then scan the next container.

## ASN process settings

These settings are configurable on the installed **Receive ASN** handset process:

| Setting | Key | Default | Effect |
| --- | --- | --- | --- |
| Default receiving location | `default_receiving_location` | `INB` | Location used for the receipt and container validation. It is checked before receiving starts; an empty or unknown location stops the process with a configuration message. |
| Capture LPN | `capture_lpn` | On | Retained for consistency with the other receiving processes. ASN receiving always starts with a container scan, even when this setting is off. |
| Allowed types | `allowed_types` | `ASN` | Comma-separated or JSON-list receipt types permitted by this process. `ASN` must be present or the handset stops with a configuration message. The process always records successful receipts as `ASN`. |
| Show confirmation summary | `show_confirmation_summary` | On | Shows the shipment, client, container, SKU, expected quantity, already received quantity, proposed quantity, linked PO line, and pre-advised traceability before submission. The operator can choose **Confirm**, **Adjust**, or **Back**. When off, the process continues after validation without this summary. |
| Expected quantity mode | `expected_quantity_mode` | `CONFIRM_EXPECTED` | `CONFIRM_EXPECTED` proposes the safe remaining quantity and shows it in the summary. `ENTER_QUANTITY` asks for a quantity on every line before confirmation. Values other than `ENTER_QUANTITY` currently use the confirm-expected behaviour. |
| Allow partial receipt | `allow_partial_receipt` | On | Allows an adjusted quantity below the line’s safe remaining quantity. The line remains **PARTIALLY_RECEIVED**. When off, each line must receive its complete remaining quantity. Quantities above the safe remaining amount are never allowed. |
| Use pre-advised attributes | `use_pre_advised_attributes` | On | Uses the expected lot code, expiry date, and configured custom lot attributes when they are present. When off, the normal product traceability prompts capture the actual values. |
| Confirm pre-advised attributes | `confirm_pre_advised_attributes` | Off | When pre-advised traceability exists, asks the operator whether to use it before receipt. If attribute overrides are enabled, the operator can instead choose **Correct Attributes**. |
| Allow attribute override | `allow_attribute_override` | Off | Allows actual lot, expiry, or custom attribute values to differ from the supplier pre-advice. The receipt snapshot records that an override occurred. When off, a mismatch blocks the whole container receipt. |
| Close line on complete | `close_line_on_complete` | On | Documents the standard server rule: a line closes when total received equals expected quantity. The server always enforces the line-status transition so a completed line cannot be received again. |
| Close line on short receipt | `close_line_on_short_receipt` | Off | Reserved for a future authorised short-receipt/variance workflow. A short receipt currently remains **PARTIALLY_RECEIVED** and is never silently closed, even if this reserved setting is changed. |

The process does not support serial-number capture. If `serial_numbers` contains values in the pre-advice, the container receipt is blocked rather than storing those values as ordinary lot attributes.

Lines become **PARTIALLY_RECEIVED** after a short receipt and **CLOSED** only when their full expected quantity has been received. A closed or cancelled line cannot be received again. Linked PO capacity and shipment-line capacity are checked inside the same transaction.

Receipt history records `receipt_type = ASN` and an immutable snapshot of the expected and actual traceability values, including whether an authorised override occurred.
