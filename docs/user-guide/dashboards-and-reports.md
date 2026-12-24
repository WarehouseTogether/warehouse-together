# Dashboards and reports

Use the start page to find work, a dashboard to see the state of the warehouse, a list to look into the detail, and a report when you need paper.

| You want to | Use |
| --- | --- |
| Find a page to work on | The start page, or **Search pages** |
| See how the day is going | **Dashboards** |
| Find the records behind a number | The list page for that work |
| Work with rows in a spreadsheet | The download button on a list |
| Print paperwork | **Delivery Note** or a worksheet |
| Check background jobs and printing | **Admin → Operations**, for administrators |

## The start page

You see this page after signing in unless you have chosen another homepage. It greets you by name. **Start work** then shows up to six areas from your menu, with up to four pages in each. The rest of your pages are in the menu on the left.

The start page contains links only. It does not show how much work is waiting. Administrators also see **Set up your warehouse** until those steps are done or they press **Hide this**.

To open a dashboard first instead:

1. Open the account menu and choose **User settings**.
2. Under **Homepage**, choose a page in **Open this page**.
3. Press **Save homepage**.

## Use a dashboard

There are four dashboards. As installed, the Shift Manager and Superuser roles can open them.

- **Dashboards → Warehouse control** for the whole shift
- **Dashboards → Outbound control** for orders and deadlines
- **Dashboards → Stock control** for quantities, holds and expiry
- **Planning → Planning overview** for people and collections; see [planning](planning/README.md#planning-overview)

Each refreshes every 60 seconds while its tab is visible. The time of the last update is at the top. Press **Refresh** to update it now.

Select the arrow on a card, or its number, to open the related page. Not every card has a link. The page that opens may show more records than the card counted, so filter it before comparing the two.

**Outbound control** has a **Client ID** filter and **Stock control** has an **Owner ID** filter. Enter the exact ID and press **Apply**. **Reset** goes back to the figures the page opened with.

## What each figure means

### Orders

An open order is any order that is not shipped, shorted or cancelled. Orders on hold and orders not yet started are included.

| Card | What it counts | On |
| --- | --- | --- |
| **Open orders** | All open orders. | Warehouse, Outbound |
| **Past ship-by** | Open orders whose ship-by time has passed. Red when there is at least one. | Warehouse, Outbound |
| **Due in the next two hours** | Open orders with a ship-by time from now to two hours ahead. Amber when there is at least one. | Outbound |
| **Open orders by status** | Open orders split by status. | Warehouse, Outbound |
| **Next dispatch deadlines** | Open orders with a ship-by time, earliest first. Overdue orders are at the top. | Warehouse, Outbound |

An order with no ship-by time is in **Open orders** but cannot appear as late or due. Check these in **Orders** or, if you use Planning, under **No dispatch date** in **Dispatch coverage**.

### Work

| Card | What it counts | On |
| --- | --- | --- |
| **Open tasks** | Tasks that are not complete or cancelled, including tasks not released yet. | Warehouse |
| **Open work by task type** | The same tasks split by type. | Warehouse |
| **Open inspections** | Inspections waiting or in progress. To list them, use **Inbound → QC → Inspections in progress**. The card opens **QC stock queue**, which shows stock at one bench. | Warehouse |
| **Tasks completed per day · 7 days** | Tasks completed on each of the last seven days. Today is still counting. | Warehouse |

One task can have one line or many. Two people can finish the same number of tasks and do very different amounts of work, so do not use task counts to compare people or teams.

### Stock

These figures add up units of every product together. They are useful for spotting a change, not for checking one product.

| Card | What it counts |
| --- | --- |
| **Units on hand** | All stock with a quantity above zero, wherever it is. Reserved and held stock is included. |
| **Units by condition** | The same units split by [condition](../warehouse-processes/inventory/stock-conditions.md). |
| **Units on inspection hold** | Units with the condition `INSPECTION_HOLD`. |
| **Expired units** | Units with an expiry date before today. Amber when there is at least one. |
| **Expiry within 30 days or earlier** | Stock lines that expire within 30 days or have already expired, earliest first. |

**Units on hand** is not the quantity you can promise to a customer. For that, use **Stock → Inventory → Stock Conditions** and read the **Available** column.

### Example

**Warehouse control** shows 84 open orders and 3 past ship-by. **Next dispatch deadlines** shows the same 3 at the top with earlier times.

1. Select each of the 3 orders to see its status.
2. Two are waiting for stock. Look at them in **Pick → Orders → Problem Orders**.
3. The third is being picked. Find its task in **Move Tasks → Open Work** and see who has it.
4. Agree what happens next with the packer and shipper.

The dashboard told you where to look. The order, task and stock pages tell you why.

## Download a list

A dashboard has no download button. Open the list behind it, set the filters and columns you want, then press the download button beside the search and choose **Excel** or **CSV**. See [download a table](import-and-export.md#download-a-table) for limits and customer layouts.

A downloaded file is a copy from that moment. Add the time and the filters you used if you pass it on. Productivity, absence and customer address lists hold personal details, so share them only with people who need them.

Timeline pages, such as the rota and inbound schedule, have a **Print** button for the day or week shown.

## Print a report

Three printed reports are included.

| Report | Where to open it | What it shows |
| --- | --- | --- |
| **PO Receiving Worksheet** | **Inbound → Receiving → Purchase Orders**, select an order, then **Print Receiving Worksheet** | Supplier, dates, a barcode of the order number and the expected quantity of each product. |
| **Delivery Note** | **Pick → Orders → Orders**, select an order, then **Delivery Note** | Delivery address, any instructions, ordered and sent quantities, and serial numbers. |
| **Journey Loading Worksheet** | **Load & Ship → Journeys**, select a journey, then **Loading Worksheet** | Vehicle, dock, containers in loading order, whether each was loaded, and anything not ready. |

1. Open the report and check the reference at the top.
2. Press **Refresh** if the work has changed since you opened it.
3. Press **Print**. Your browser's print window opens. Choose a printer or, if your browser offers it, save as PDF.

A worksheet shows the position when it was opened. Ticking or writing on it does not receive stock or load a container. Finish the work in the matching handset process. If the loading plan changes, throw away the old worksheet and print it again.

**Sent** on a delivery note is the quantity picked or shipped. Print the note after picking is finished, so the figure is final. The **Packing Bench** can print one for each carton; see [packing](../warehouse-processes/outbound/packing.md#exceptions-and-printing).

## Operations page for administrators

**Admin → Operations** is for the health of the system. It is separate from the start page and the dashboards.

| Tab | Use it to |
| --- | --- |
| **Overview** | See warehouse counts, work that has stood too long and print jobs that need attention. |
| **Integrity** | Press **Run checks** to look for stock records that do not add up. It changes nothing. |
| **Scheduler** | See recent runs of background jobs and any failures. |
| **Integrations** | See recent API requests, events and failures. |
| **Stock trace** | Follow stock by lot, serial, container, order or another exact reference. |

See [monitoring](admin/monitoring.md) for what to do with each.

## Change or add a dashboard

A person with page design access can move cards, edit them and build new dashboards. A card is shared, so editing it changes every dashboard that uses it. See [pages](admin/pages.md).

## Problems and what to do

| Problem | What to do |
| --- | --- |
| A dashboard is not in your menu | Ask an administrator for access. |
| **Widget unavailable or access denied.** | You can open the dashboard but not that card. An administrator checks both. |
| **No matching records** | Nothing meets the card's rule. If you did not expect that, check the **Client ID** or **Owner ID**. |
| **First 100 rows only** | The card is cut short. Use the list page for the full set. |
| The card and list do not agree | Check the update time and the filters on the list. |
| The number has not changed | Check that the work was saved and finished, then press **Refresh**. |

## Current limits

- Dashboards show figures as they are now. Apart from the seven-day task chart, they do not keep a history.
- Reports are opened and printed by hand. No scheduled or emailed reports are included.
- There is no financial, carrier performance or service-level report.
