# Blind Receipts

Use a blind receipt when there is no PO or inbound shipment to match. The handset process is **Blind Receive**, at **Inbound → Receive → Blind Receive** in the base installation.

Nothing checks the product or quantity against an order, so the receiver is responsible for both. The receipt has no PO line and no shipment line.

## When to use a blind receipt carefully

| Situation | Better choice |
| --- | --- |
| The PO exists but the paperwork is missing | Find the PO by supplier in **Purchase Orders** |
| The goods were ordered but no PO was entered | Ask the supervisor to create the PO, then use a [PO receipt](po-receipts.md) |
| More arrived than was ordered | Set the excess aside and ask the supervisor |
| Free samples, found stock from a delivery, or opening stock | A blind receipt may be right |
| A count shows more stock than the system | [Adjust the stock](../../inventory/adjustments.md) instead |

Blind receipts do not add to any PO or shipment total. If you receive a PO's goods this way, the PO still shows them as outstanding, and a second receipt could count them twice.

Agree who can authorise a blind receipt. Write down the supplier, delivery note number and reason, because the process does not ask for them.

## Handset steps

1. At **Scan Receiving Location**, scan the location. The base installation sets `INB` as the default, so this step is skipped. If the configured location cannot be found, the handset warns you and asks for a scan.
2. At **Enter SKU**, scan or enter the product.
3. Resolve the owner. The handset uses the configured owner, or the only active owner. Otherwise it asks you to choose from a list, or to enter the owner ID if there are many. Check the owner carefully. It cannot be changed on the receipt later.
4. Complete the lot, expiry and other prompts, if any.
5. At **Enter Quantity**, enter the quantity in the unit shown. Use **Change UOM** for another unit.
6. Scan serial numbers if the product records them on receipt.
7. At **Scan Container**, scan the LPN. It must be empty or already in the receiving location. A new number is created automatically if the setting allows it.
8. The receipt is saved. The handset shows **Success: Receipt recorded** and returns to **Enter SKU**.

Use **back** at **Enter SKU** to choose another location, or to leave the process when a default location is set.

## Worked example

A supplier sends 30 sample trays with no order. The supervisor agrees that they should be kept. The values are examples.

1. Label a container `LP00000200` and open **Blind Receive**.
2. Scan `TRAY-SAMPLE`. Two owners are active, so choose the right one.
3. Enter `30` with **Each** shown. Scan `LP00000200`.
4. Open **Inbound → Receiving → Receipts**. There is one new receipt for 30 with type `BLIND`, and no PO or shipment line.
5. The container appears in **Stock Awaiting Putaway** with 30 on hand.

## Blind process settings

| Setting | Key | Default | Effect |
| --- | --- | --- | --- |
| Default receiving location | `default_receiving_location` | Blank (`INB` in the base installation) | Blank means the receiver scans a location. A valid value skips that step. |
| Capture LPN | `capture_lpn` | On | Adds the container step |
| Allow create container if missing | `allow_create_container_if_missing` | On | Creates a scanned container that does not exist yet |
| Allow empty container | `allow_empty_container` | On | Accepts an empty container that has no location |
| Show Print New Container Label | `show_print_new_container_label` | On | Offers label printing at the container step |
| New container label template | `new_container_label_template` | `container_label` | Label page to print |
| New container sequence code | `new_container_sequence_code` | `ContainerLpn` | Number sequence for new containers |
| Default owner ID | `default_owner_id` | Blank | Owner used before asking |
| Always prompt owner | `always_prompt_owner` | Off | Asks for the owner every time. Use this in a warehouse with several owners. |
| Inline inspection | `inline_inspection` | Off | Continues straight into a configured inspection |

**Set up label printing before you use it.** The base installation does not contain a label page called `container_label` or a sequence called `ContainerLpn`. Ask an administrator to set these to `lbl_licence_plate` and `InboundContainerNo`, or to your own values. Otherwise **Print New Container Label** fails. You can still scan a label you already have.

## Reconcile afterwards

At the end of the shift, the supervisor should:

1. Open **Receipts** and filter **Receipt Type** to `BLIND`.
2. Match each receipt to a delivery note and an authorised reason.
3. Check the product, quantity, owner, lot and container.
4. Look for an open PO that the goods should have been received against. If there is one, agree how to correct it before anyone receives it again.

## Problems

| Message or problem | What to do |
| --- | --- |
| Product not found | The product must be set up first. Do not use a similar product. |
| Wrong owner in the list, or owner missing | Ask the administrator to check that the owner is active |
| Location already contains the product for another owner | Use a different receiving location |
| Container is not in the receiving location | It holds stock elsewhere. Use a new label. |
| Label does not print | Check the two settings above, then the [printer](../../../user-guide/admin/labels-and-printers.md) |
