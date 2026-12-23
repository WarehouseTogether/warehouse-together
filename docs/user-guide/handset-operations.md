# Handset operations

Warehouse Together is designed to be used on the warehouse floor via handheld devices (handsets).

For scanning stock enquiries, reprinting labels and marking deliveries arrived, see
[Stock enquiry, label reprinting and inbound arrival](../warehouse-processes/handset-enquiry-print-arrival.md).

## Handset layout

Open `/handset` for the standard handset display. The redesigned layout is also the default when opening the handset inside the main app. Existing `/handset?experimental=true` bookmarks continue to work. Both layouts use the same handset server, permissions, processes, and responses.

The standard layout has larger touch targets, a visible connection indicator, and a bottom action bar for **Back** and **Continue** when the current process provides those actions. Scan or type into the input field, then press Enter or tap **Continue**. Numbered menu shortcuts still work when no input field is active.

Open the handset menu and choose **Use classic layout** or **Use standard layout** to switch without restarting your current handset session or clearing the value you have typed. The classic option uses `/handset?layout=classic`; bookmarking that address preserves your preference. Older `?experimental=false` links also continue to select the classic layout.

## Start and complete work

1. Sign in with your own operator account and choose the required process from the menu. If it is missing, ask the supervisor to check your access and the installed processes.
2. Read the prompt before scanning. Check whether it asks for a location, product, container or document reference.
3. Enter the physical quantity in the displayed unit. Follow any lot, expiry, owner or condition prompts; do not substitute a different stock layer to pass a check.
4. Review the confirmation and wait for the result before moving on. Some processes save at a scan or quantity confirmation; use the process guide to identify that point.
5. After completion, place goods at the confirmed destination and hand the reference to the next operator.

An error asks you to correct or investigate the operation. An informational message may simply confirm success. Acknowledge the message after reading it. Use the offered **Back** action to correct an entry; leaving a process does not reverse stock changes already saved.

## Record your activity time

Use **Start or Stop Activity** on the main handset menu to record what you are working on. Supervisors use this time, with the work you confirm, to compare output with standard times.

1. Open **Start or Stop Activity** when you begin work. The screen shows the activity you are on and since when, or *No activity recorded*, and your shift if you are on the rota.
2. Tap your activity. The one on your rota is listed first. Start it before your first pick, so that your picks count towards it.
3. When you move to other work, open it again and tap the new activity. This ends the previous one for you.
4. Tap **Stop** when you finish for the day.

You do not need to stop for a break on your rota: the productivity report already leaves rostered breaks out of your time.

An activity that needs a skill is listed only while you hold that skill and it is in date. If yours is missing, or you forgot to start or stop, ask your supervisor to correct it.

## Reconnecting and resuming

A connection interruption retains your running process for 30 minutes by default (`HANDSET_DISCONNECT_GRACE_SECONDS`). Reopening the handset during that period restores its page title and any question still awaiting your response. If the process is already working on your last response, it shows a waiting screen until the next question is ready.

Opening another handset connection for the same user transfers the session to that connection and closes the previous connection. The previous handset displays a connection message; it no longer accepts scans. Complete or cancel the current process before launching a different one from the desktop.

Session continuation uses the handset server's memory. Restarting the server or reaching the disconnect timeout ends that continuation. This is the intended recovery boundary of the current engine.

## The virtual handset

For testing and administration, you can use the **Virtual Handset** directly in your browser.
- Click the **Smartphone icon** in the top right header.
- A draggable window will appear that mimics a physical handheld device.
- You can minimize this window or move it around while you work.

## Common processes

Names and menu placement depend on installed processes and permissions. The source includes:

- [Receive Purchase Order](../warehouse-processes/inbound/receiving/po-receipts.md), shipment/ASN and blind receiving.
- [Move LP and Move Loose Stock](../warehouse-processes/inventory/movement/README.md) for moves and putaway.
- [Single Step Replenishment](../warehouse-processes/replenishment/execution/single-step-replenishment.md).
- [Container Picking and Bulk Picking](../warehouse-processes/outbound/picking.md).
- [Unpick Stock](../warehouse-processes/outbound/picking.md#unpick-stock) to return picked or packed stock to a location.
- [Location Count and Inventory Adjustment](../warehouse-processes/inventory/counting-and-reconciliation.md).
- [Create Shipment, Add Containers To Shipment, Ship Shipment, and Directed Loading](../warehouse-processes/outbound/loading-and-dispatch.md).
- [Receive Return](../warehouse-processes/returns/README.md), installed as a configured receiving process.

[Packing Bench](../warehouse-processes/outbound/packing.md) is a platform workflow. Use the detailed process guides for prerequisites, completion checks, and recovery.

## Using the handset interface
- **Scanning**: In the virtual handset, you can type values as if you were scanning a barcode.
- **Navigation**: Use the on-screen buttons to move through the steps of a process.
- **Errors**: If a scan is invalid or a quantity is wrong, the handset will provide immediate feedback.

Process authors can use the [prompt and alert reference](../components/handset/prompt-authoring.md) to configure the wording shown to operators.
