# ASN Receipts

An ASN (advance shipping notice) tells you which container holds which goods before they arrive. In Warehouse Together it is an inbound shipment with a container number on every line. The receiver scans the container, checks a summary and confirms. Everything in that container is received together.

The handset process is **Receive ASN**, at **Inbound → Receive → Receive ASN** in the base installation. It suits suppliers who label their cartons or pallets reliably. If the labels often disagree with the paperwork, use a [shipment receipt](shipment-receipts.md) instead.

## What makes a shipment an ASN

Two separate things matter:

| Where | Rule |
| --- | --- |
| The **Inbound ASNs** page | Lists every shipment of type `ASN`, including ones still being prepared |
| The handset | Needs a container number on **every** line of the shipment. If one line has none, no container on that shipment can be received this way. |

Each container number must be unique across all inbound shipments, including past ones. A supplier who reuses a pallet number causes the message **Container is assigned to more than one inbound shipment**. One container can hold several lines of the same shipment.

## Create the pre-advice

1. Open **Inbound → Receiving → Inbound ASNs** and choose **Create Inbound ASN**.
2. Enter the **ASN reference** and select the **Client**. The type is already `ASN`. The expected quantity is optional.
3. Choose **Create ASN**. The lines page opens.
4. Choose **Add Line From PO**, select the PO and line, then enter the **Container Number** printed on the supplier's label and the quantity. Repeat for each line. The steps are the same as for [shipment lines](shipment-receipts.md#add-lines-from-a-po).
5. Return to **Inbound ASNs** and check the row before the vehicle arrives. **Container Numbers** should list every label, and **Shipment Lines** should equal **Receivable Lines**.

Expected lot codes, expiry dates, custom attributes and serial numbers can be sent by an integration as `expected_attributes`. The platform forms do not have fields for them. Without them, the receiver is asked for these details at the dock.

**Do not change the type of an ASN in Edit Details.** The form's **Type** list does not include ASN.

## Receive the ASN on the handset

1. At **Scan ASN Container**, scan the supplier's container label.
2. Check the summary against the goods. It shows the shipment, client and container, then each product with its expected, received and proposed quantities, its PO line and any pre-advised lot or expiry.
3. Choose one:
   - **Confirm** when the goods match.
   - **Adjust** when less has arrived. Each line shows its **Safe remaining** quantity. Enter the actual quantity in whole base units.
   - **Back** to leave without receiving anything.
4. Answer any lot, expiry or attribute prompts. If the site asks you to confirm pre-advised values, choose **Use Pre-Advice**, or **Correct Attributes** if that is allowed.
5. Scan serial numbers if the product records them on receipt. If the pre-advice listed the serials, only those are accepted unless attribute override is on.
6. The handset confirms each product received. Scan the next container.

Every line on the container is checked and saved together. If one line fails, nothing on that container is received. Correct the problem and scan it again.

## Worked example

ASN `ASN-3301` has two containers. The values are examples.

| Container | Product | Expected |
| --- | --- | --- |
| `SUP-0001` | `MUG-WHITE` | 120 |
| `SUP-0002` | `MUG-WHITE` | 60 |
| `SUP-0002` | `BOWL-WHITE` | 40 |

1. Scan `SUP-0001`. The summary proposes 120. Count it and choose **Confirm**. That line closes.
2. Scan `SUP-0002`. The summary proposes 60 mugs and 40 bowls, but only 35 bowls are there.
3. Choose **Adjust**. Keep 60 for the mugs and enter `35` for the bowls.

Received: 120 + 60 + 35 = 215 of 220. The bowl line is `PARTIALLY_RECEIVED` with 5 outstanding, so the shipment stays open.

If the 5 bowls are found while `SUP-0002` is still in the receiving location, scan it again and receive them. After it has been put away, receiving into it at the dock is rejected. The supervisor decides whether to close the shipment short.

## What happens to statuses

- A line becomes `PARTIALLY_RECEIVED` after a short receipt and `CLOSED` when its full quantity is received.
- When every line is closed, the ASN shipment closes automatically. Ordinary shipment receiving does not do this.
- A linked PO stays open until someone closes it.
- The receipt type is `ASN`. The receipt keeps both the expected and actual lot, expiry and attributes, and whether an override was used.

## ASN process settings

An administrator sets these on the installed **Receive ASN** [handset process](../../../user-guide/admin/handset-processes.md):

| Setting | Key | Default | Effect |
| --- | --- | --- | --- |
| Default receiving location | `default_receiving_location` | `INB` | Where stock is received. Checked before receiving starts. An empty or unknown location stops the process with a message. |
| Allowed types | `allowed_types` | `ASN` | Must include `ASN`, or the process stops with a message |
| Show confirmation summary | `show_confirmation_summary` | On | Shows the summary with **Confirm**, **Adjust** and **Back**. When off, the process continues without it. Keep it on unless every supplier is reliable. |
| Expected quantity mode | `expected_quantity_mode` | `CONFIRM_EXPECTED` | `CONFIRM_EXPECTED` proposes the remaining quantity. `ENTER_QUANTITY` asks for a quantity on every line. |
| Allow partial receipt | `allow_partial_receipt` | On | Allows less than the remaining quantity. When off, each line must be received in full. More than the remaining quantity is never allowed. |
| Use pre-advised attributes | `use_pre_advised_attributes` | On | Uses the expected lot, expiry and custom attributes when present. When off, the receiver enters them. |
| Confirm pre-advised attributes | `confirm_pre_advised_attributes` | Off | Asks the receiver to agree the pre-advised values first |
| Allow attribute override | `allow_attribute_override` | Off | Lets the actual lot, expiry, attributes or serials differ from the pre-advice. When off, a difference stops the whole container. |
| Inline inspection | `inline_inspection` | Off | Continues straight into a configured inspection |

Three more settings appear on the form but do not change what happens:

| Setting | Key | What happens anyway |
| --- | --- | --- |
| Capture LPN | `capture_lpn` | ASN receiving always starts with a container scan |
| Close line on complete | `close_line_on_complete` | Lines always close when the full quantity is received |
| Close line on short receipt | `close_line_on_short_receipt` | Short lines always stay `PARTIALLY_RECEIVED` |

## Problems

| Message | What to do |
| --- | --- |
| **Container not found on an open ASN** | Check the label. Then check that the shipment is not closed and has this container number. |
| **Container already received** | Every line on it is complete. Check **Receipts** before doing anything else. |
| Container is not part of a fully pre-advised ASN | At least one line on the shipment has no container number. Ask the supervisor to use a shipment receipt. |
| Container is assigned to more than one inbound shipment | The number has been used before. Use a shipment receipt with a new label. |
| Serials not pre-advised | A scanned serial is not on the supplier's list. Check the unit and tell the supervisor. |
| Lot or expiry does not match | Set the container aside. Only a process with attribute override on can accept the difference. |
| The container is in a different location | It already holds stock somewhere else. Find out where before you continue. |
