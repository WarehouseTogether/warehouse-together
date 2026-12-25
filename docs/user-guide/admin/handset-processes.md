# Handset processes

An administrator decides what operators see on the handset menu. Open **Admin → Handset Apps**.

## Processes and apps

- A **process** is the script that asks the questions, such as moving a licence plate.
- An **app** is a button on the handset menu that starts a process. The page calls it an install. It has its own name, menu place, settings and roles.

One process can have several apps. For example, the supplied **Put Away LP**, **Move Cage** and **Move Picked Totes** all use the same move process with different settings.

Select a row to change it.

| Action | What it does |
| --- | --- |
| Click the status | Switches the app between active and inactive. |
| **Test in Virtual Handset** | Starts it on screen. This does real work, so use a test system or test stock. |
| **Screens and flow** | Shows the screens and how they connect. |
| **Settings** | Changes how it behaves. |
| **Roles** | Chooses the permission groups that see it. |
| **Edit** | Changes its name, menu path and category. |
| **Delete** | Removes the button. The process stays available. |

## What comes installed

| Menu | Apps |
| --- | --- |
| **1. Inbound** | Inbound Arrival, Purchase Order Receive, Receive ASN, Pre-Advised Receipt, Blind Receive, Close Purchase Order, Put Away LP, Move Loose, Receive Return |
| **2. Replenish** | Single Step Replenish |
| **3. Pick** | Container Picking, Bulk Picking, Full Pallet Picking, Unpick Stock |
| **4. Pack** | Pack Parcel To Cage, Move Cage |
| **5. Ship** | Create Shipment, Add Containers To Shipment, Ship Shipment |
| **6. Start or Stop Activity** | Records what the operator is working on |
| **8. Other** | Change Equipment, Inventory Adjustment, Location Count, Stock Enquiry, Print or Reprint Label |
| **9. Admin** | Move Picked Totes |

A few more sit in their own folders, such as **Inspect Stock**, **Directed Loading** and **Trolley Setup**. **Inventory Adjustment**, **Location Count**, **Unpick Stock** and **Inspect Stock** are not given to **Operative**. **Move Picked Totes** is for Admin, Superuser and Shift Manager. Your site may have changed this list.

Turn off the apps your site does not use. A shorter menu is quicker and avoids mistakes.

## Add an app

1. Press **New**.
2. Choose the **Process** and enter the **Button Name**.
3. Choose a **Category**. This only groups the list on this page.
4. Enter a **Menu Path**, using `/` between folders. The number at the start of each part sets its order.
5. Press **Install**.
6. Open **Roles** and choose the groups. **A new app has no roles, so nobody can see it, including administrators.**
7. Open **Settings** and check every value.
8. Sign in to the handset as an operator and complete the whole process once.

For example, to give returns their own putaway button, install the move process as "Put Away Returns" with the menu path `1. Inbound/3. Returns/2. Put Away Returns`, then set its roles and the locations it may use.

If a new script has been added to the server, press **Discover**. It lists scripts that have not been imported, and **Import and Install** adds one.

## Change settings

**Settings** lists what the process allows you to change, such as a receiving location, allowed container types or how a shortage is handled. Each has a description.

- A change is saved as you make it. There is no save button.
- It is used the next time an operator starts the app, not in the middle of one.
- **Refresh From Script** adds settings that a newer script introduced and keeps your values.
- **Reset Defaults** puts every setting back. Note your values first.

Settings that name a location, container type or printer must match a record that exists. The process guides explain the important ones:

- [Receiving](../../warehouse-processes/inbound/receiving/po-receipts.md)
- [Moving stock](../../warehouse-processes/inventory/movement/README.md)
- [Picking](../../warehouse-processes/outbound/picking.md)
- [Counting and adjustments](../../warehouse-processes/inventory/counting-and-reconciliation.md)

## View the screens and change their wording

**Screens and flow** draws a process from its script.

- **This app** shows the screens this app can reach with its current settings. **Everything possible** shows them all.
- **Tidy** hides some of the lines and **All arrows** shows every one.
- Select a box to see the screens in that step. **View code** shows the script.

You can edit the words on a screen here:

1. Select the screen and change its text. Keep any placeholder exactly as it is, because the handset fills it with a value such as the item code.
2. Press **Save to script**.
3. The first time, choose whether this app gets its own copy or the change applies to every app that uses the process.
4. Start the app again and read the new wording on the handset.

> With the supplied Docker setup, saved wording does not reach the handsets. The website and the handset service each keep their own copy of the scripts, and an update replaces both. Put wording changes in the script itself and rebuild instead; see [writing a process](../../components/handset/writing-a-process.md).

An app with its own copy does not receive later improvements to the original process. Choose that only when the wording must differ from the other apps.

**You cannot add a step, remove one or change the logic here.** There is no visual workflow designer. A different flow needs a Python script; see [writing a process](../../components/handset/writing-a-process.md) and the [prompt reference](../../components/handset/prompt-authoring.md).

## Upgrades

An app you have changed keeps your version when the supplied one has not changed. After an upgrade, check your settings, press **Refresh From Script** where a process has new options, and try your main apps before the shift starts.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| An app is not on someone's menu | Check **Status**, then **Roles**, then the person's groups. Return to the main menu, or sign out and in. |
| "No processes available" | None of the person's groups has an active app. |
| It is in the wrong place | Correct **Menu Path** in **Edit**. Check for a spelling or number that differs from the folder you meant. |
| A new setting has no effect | Leave the app and start it again. |
| "not found" for a location or container type | A setting names a record that does not exist. |
| An operator is stuck on a screen | See [handheld sessions](monitoring.md#help-with-a-stuck-handset). |

## Related guides

- [Handset operations](../handset-operations.md), for operators
- [Users and roles](users-and-roles.md)
