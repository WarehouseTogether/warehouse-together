# Handset operations

Warehouse Together is designed to be used on the warehouse floor via handheld devices (handsets).

For scanning stock enquiries, reprinting labels and marking deliveries arrived, see
[Stock enquiry, label reprinting and inbound arrival](../warehouse-processes/handset-enquiry-print-arrival.md).

## Sign in and choose your work

1. Open the handset address on the device. It ends in `/handset`.
2. Sign in with your own email and password.
3. Check that the connection indicator says **Connected**.
4. Tap a menu folder, such as **3. Pick**, then the job.

The menu shows only the jobs your permission group can do. Tap **back** to return to the folder above. Choose **Logout** in the handset menu when you finish or hand the device on.

## Handset layout

Open `/handset` for the standard handset display. The virtual handset inside the main app uses the same layout.

The standard layout has large buttons, a visible connection indicator, and a bottom action bar for **Back** and **Continue** when the current process provides those actions. Scan or type into the input field, then press Enter or tap **Continue**. When there is no input field, you can press a menu item's number instead of tapping it.

| You see | It means |
| --- | --- |
| **Connected** | You can work. |
| **Connecting** | Wait. Do not scan yet. |
| **Offline** | Nothing you scan is being received. |
| "Waiting for your next screen…" | Your last answer is being processed. Do not repeat it. |

Open the handset menu and choose **Use classic layout** or **Use standard layout** to switch without restarting your current handset session or clearing the value you have typed. The classic option uses `/handset?layout=classic`; bookmark that address to keep it.

## Start and complete work

1. Sign in with your own operator account and choose the required process from the menu. If it is missing, ask the supervisor to check your access and the installed processes.
2. Read the prompt before scanning. Check whether it asks for a location, product, container or document reference.
3. Enter the physical quantity in the displayed unit. Follow any lot, expiry, owner or condition prompts; do not substitute a different stock layer to pass a check.
4. Review the confirmation and wait for the result before moving on. Some processes save at a scan or quantity confirmation; use the process guide to identify that point.
5. After completion, place goods at the confirmed destination and hand the reference to the next operator.

An error asks you to correct or investigate the operation. An informational message may simply confirm success. Acknowledge the message after reading it. Use the offered **Back** action to correct an entry; leaving a process does not reverse stock changes already saved.

### Example: move a pallet

The codes here are examples. The exact questions depend on how your site is set up.

1. Tap **1. Inbound**, then **2. Put Away**, then **Put Away LP**.
2. At **Enter or Scan Container ID**, scan the pallet's licence plate, `PAL-0042`.
3. The next screen asks for the new location. If your site uses directed putaway, it also suggests one, such as `A04B01`.
4. Drive the pallet there, put it away and scan the location.
5. Wait for the confirmation. The pallet's 48 units are now recorded at `A04B01`.

Scan the location when you are standing at it, not from a list or from memory.

### Good habits

- Scan instead of typing wherever there is a barcode.
- Count first, then enter the quantity.
- Keep unlabelled goods apart, and report them.
- Never scan the wrong item, location or batch to get past a message.
- If you are not sure whether something was saved, check before you repeat it.

## Record your activity time

Use **Start or Stop Activity** on the main handset menu to record what you are working on. Supervisors use this time, with the work you confirm, to compare output with standard times.

1. Open **Start or Stop Activity** when you begin work. The screen shows the activity you are on and since when, or *No activity recorded*, and your shift if you are on the rota.
2. Tap your activity. The one on your rota is listed first. Start it before your first pick, so that your picks count towards it.
3. When you move to other work, open it again and tap the new activity. This ends the previous one for you.
4. Tap **Stop** when you finish for the day.

You do not need to stop for a break on your rota: the productivity report already leaves rostered breaks out of your time.

An activity that needs a skill is listed only while you hold that skill and it is in date. If yours is missing, or you forgot to start or stop, ask your supervisor to correct it. See [record time and review productivity](planning/time-and-productivity.md) for how the time is used.

## Reconnecting and resuming

If the handset goes offline:

1. Stop scanning, and keep the goods where they are.
2. Move to where the signal is better, then open the handset menu and tap **Reconnect**.
3. Read the screen. It should be the question you were on.
4. If you are back at the main menu, check whether your last step was saved before you do it again. **Stock Enquiry** shows where the stock is now.

A connection interruption retains your running process for 30 minutes by default (`HANDSET_DISCONNECT_GRACE_SECONDS`). Reopening the handset during that period restores its page title and any question still awaiting your response. If the process is already working on your last response, it shows a waiting screen until the next question is ready.

Opening another handset connection for the same user transfers the session to that connection and closes the previous connection. The previous handset displays a connection message; it no longer accepts scans. Complete or cancel the current process before launching a different one from the desktop.

Restarting the handset server, or being disconnected for longer than that, ends the process. Work already saved stays saved. You sign in or start from the menu again. If you are stuck, a supervisor can ask an administrator to [reset the handset](admin/monitoring.md#help-with-a-stuck-handset).

## The virtual handset

For testing and administration, you can use the **Virtual Handset** directly in your browser.
- Click the **Smartphone icon** in the top right header.
- A draggable window will appear that mimics a physical handheld device.
- You can minimize this window or move it around while you work.

It does real work. A move made here moves stock, as it would on a scanner. You can have one handset session at a time, so opening the virtual handset takes over from a scanner signed in with the same account. Use a separate account when you are testing beside someone who is working.

## Common processes

Names and menu placement depend on installed processes and permissions. The supplied processes include:

- [Receive Purchase Order](../warehouse-processes/inbound/receiving/po-receipts.md), shipment/ASN and blind receiving.
- [Move LP and Move Loose Stock](../warehouse-processes/inventory/movement/README.md) for moves and putaway.
- [Single Step Replenishment](../warehouse-processes/replenishment/execution/single-step-replenishment.md).
- [Container Picking](../warehouse-processes/outbound/picking.md), and [Bulk Picking and Trolley Setup](../warehouse-processes/outbound/bulk-and-trolley-picking.md).
- [Unpick Stock](../warehouse-processes/outbound/picking.md#unpick-stock) to return picked or packed stock to a location.
- [Location Count and Inventory Adjustment](../warehouse-processes/inventory/counting-and-reconciliation.md).
- [Create Shipment, Add Containers To Shipment, Ship Shipment, and Directed Loading](../warehouse-processes/outbound/loading-and-dispatch.md).
- [Stock Enquiry, Print or Reprint Label and Inbound Arrival](../warehouse-processes/handset-enquiry-print-arrival.md).
- [Receive Return](../warehouse-processes/returns/README.md), installed as a configured receiving process.

[Packing Bench](../warehouse-processes/outbound/packing.md) is a platform workflow. Use the detailed process guides for prerequisites, completion checks, and recovery.

## Using the handset interface
- **Scanning**: In the virtual handset, you can type values as if you were scanning a barcode.
- **Navigation**: Use the on-screen buttons to move through the steps of a process.
- **Errors**: If a scan is invalid or a quantity is wrong, the handset will provide immediate feedback.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| A job is not on your menu | Ask your supervisor to check your permission group. |
| "No processes available" | Your account has no handset jobs. Ask your administrator. |
| The scanner beeps but nothing appears | Tap the input field, then scan again. Check that the scanner is not set to another app. |
| A scan is refused | Read the message. Check that you scanned what the screen asked for, not another barcode on the same box. |
| The item is not where the handset says | Do not pick from somewhere else. Use the short or exception option if there is one, and tell your supervisor. |
| The screen says another handset connected | Someone signed in with your account. Use one device, and never share an account. |
| You entered the wrong quantity | Use **Back** if it is not yet confirmed. If it is saved, tell your supervisor. |

## Related guides

- [Handset processes](admin/handset-processes.md), for administrators who choose the menu
- [Prompt and alert reference](../components/handset/prompt-authoring.md), for people who write processes
