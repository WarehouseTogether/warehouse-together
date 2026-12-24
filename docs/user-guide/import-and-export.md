# Import and export

Bring records in from a spreadsheet, and take any list out as one. A **file layout** says what the columns of a file mean, so files from other systems can be used as they are.

These pages are for Superusers and Shift Managers. Anyone can download a table they can open.

## Before you import

- Set up what the file refers to first. For example, items need their client and units, and locations need their zones and location types.
- Decide who checks the result. The person loading the file should know what the right answer looks like, such as "412 items".
- Try a file of 5 or 10 rows first.
- Import in this order on a new system: locations, suppliers, items, pack sizes and extra barcodes, purchase orders and orders, then stock.

## Import a file

1. Open **Import & Export → Import a File**, or press **Import** on Orders, Items, Locations or Suppliers.
2. Choose the **Layout**. The standard ones recognise the usual headings, such as SKU, Qty and Order no. **Download Blank File** gives an empty file with a Help sheet.
3. Choose an Excel (`.xlsx`) or CSV file of up to 5,000 rows and 10 MB, then press **Check File**.
4. Look through the result. Nothing has been saved yet. Problem rows are at the top and say what is wrong.
5. Press **Load** to save the ready records. To fix the rest, press **Download Problem Rows**, correct that file and import it.

If the whole file is wrong, press **Discard** and start again.

Checking saves every record for real and then undoes it, so it applies the same rules as entering the record by hand. If something changes between checking and loading, the record is reported as a problem and not saved.

### What each result means

| Row result | Meaning |
| --- | --- |
| **Ready** | It will be saved when you press **Load**. **Details** says what is new or what will change. |
| **Problem** | It will not be saved. **Details** says why. |
| **Left alone** | Nothing to do. The record already matches, or the layout does not add or update it. |
| **Loaded** | It has been saved. |

The import itself is **Checked, not loaded**, **Loaded**, **Part loaded** or **Discarded**. **Part loaded** means that some records had problems.

### Worked example

A customer sends an order file with these rows. The codes are examples.

| Order no | Customer | SKU | Qty | Ship date |
| --- | --- | --- | --- | --- |
| SO-1001 | Harbour Stores | MUG-01 | 24 | 14/10/2026 |
| SO-1001 | Harbour Stores | MUG-02 | 12 | 14/10/2026 |
| SO-1002 | Mill Lane Shop | MUG-01 | 6 | 15/10/2026 |
| SO-1003 | Quay Gifts | MUG-99 | 10 | 15/10/2026 |

The file has 4 rows but 3 orders, because rows with the same order number make one order. `MUG-99` is not set up, so the check shows 2 ready records and 1 problem. Press **Load** to save SO-1001 with two lines and SO-1002 with one, 42 units in all. Add the missing item, download the problem rows and import that file to save SO-1003.

## What you can import

| What | Existing records are found by | Notes |
| --- | --- | --- |
| Items | Item code | A **Barcode** column adds the barcode as well. |
| Item barcodes | Barcode | A barcode that belongs to another item is a problem. |
| Item pack sizes | Item code and unit | The unit must already be set up. |
| Locations | Location | The zone and location type must already be set up. |
| Suppliers | Supplier code | |
| Orders | Order number | One row for each order line, repeating the order number. |
| Purchase orders | Purchase order number | One row for each line, repeating the number. |
| Stock to add | Nothing: every row adds stock | Needs a reason code. The check warns if the same file was loaded before. |

A blank cell means "not given" and never wipes what is saved. Updating an order changes and adds lines; it never removes one. If an item is on two lines of the same order, the file needs line references so that the right line changes.

### Item columns that the form does not have

The item file can set more than the **Add Item** form: base, default, inbound and pick units, tracking of batches, expiry and receipts, and minimum life on receipt in days. This is the easiest way to set them. The base unit cannot be changed after the item is created.

### Add stock from a file

**Stock to add** is for opening stock and other agreed corrections. It is not for deliveries, which need a [receipt](../warehouse-processes/inbound/README.md).

- Each row needs an item, a location, a whole quantity of 1 or more, and a reason code for adding stock.
- It can also hold a container, batch, expiry date, condition, serial number and owner. The condition is `GOOD` if you leave it blank.
- For a serial number, use one row for each unit, with a quantity of 1.

**Loading the same file twice adds the stock twice.** Read the warning on the check, and compare **Inventory By Product** with your file after you load it. There is no undo; correct a mistake with [adjustments](../warehouse-processes/inventory/adjustments.md).

## Set up a layout for someone else's file

1. Open **Import & Export → File Layouts** and press **New Import Layout**.
2. Give it a name, choose what is in the file, and add an **Example file**. Its headings are matched for you.
3. Press **Create Layout**.
4. On the columns page, select each row marked **Choose its heading** and press **Edit**.

For each column you can also set:

- **If blank, use**: a value for empty cells. With no heading, it is used on every row, such as your client code.
- **Change values**: one change on each line, such as `UK = GB` or `J = yes`.

The layout itself has these options. Change them later with **Edit** on **File Layouts**.

| Option | What it does |
| --- | --- |
| **When loading** | Add new and update existing, only add new, or only update existing. |
| **Dates are written** | Day first, month first or year first. Check this carefully: 03/04/2026 can mean two dates. |
| **Headings are on row** | Use this when a file has a title above its headings. Enter 0 if it has no headings; its columns are then called A, B, C. |
| **Load the whole file or nothing** | One problem stops every record. Use it when part of a file is no use. |
| **In use** | Clear it to stop people choosing the layout. |

Standard layouts cannot be changed; use **Copy** and change the copy.

## Look back at an import

**Import & Export → Imports** lists each file with who checked it, when, and how many records were loaded, left alone or had problems. Select one and press **Open** to see its rows. The rows themselves are deleted after 90 days because they can hold customers' addresses. The summary stays.

## Download a table

Press the download button beside a table's search and views, then choose **Excel** or **CSV**. The file has the filters, search, sorting and columns you see, for up to 50,000 rows.

To give a customer their own headings and order, set up an export layout:

1. Press **New Export Layout** on **File Layouts** and choose the page.
2. Untick the columns to leave out, change headings and use **Move Up** and **Move Down**.
3. Press **Add Fixed Text** for a column that says the same on every row, or stays blank.
4. Open the page and choose the layout under its download button.

A download is a copy of what the table showed at that moment. It does not update. Take care where you keep files with customers' addresses.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| "This is an old .xls or password-protected Excel file" | Save it as `.xlsx` or CSV and try again. |
| "The file has headings but no rows" | Check **Headings are on row**, and that the data is on the first sheet. |
| Every row has the same problem | A column is not matched. Copy the layout and set its heading. |
| Dates are wrong, or "is not a date" | Change **Dates are written** on the layout. |
| "should be a whole number" | Remove units and words from the quantity, such as "12 cases". |
| Leading zeros are missing from codes | Excel has removed them. Format the column as text before you enter the codes. |
| "This import has already been loaded" | Someone has pressed **Load**. Open it in **Imports** to see the result. |
| "This layout loads the whole file or nothing" | Fix the problem rows and import the whole file again. |

## Current limits

- Files are imported by hand. For automatic feeds use the [integration API](../components/integration-api.md).
- Old `.xls` and password-protected workbooks must be saved as `.xlsx` first. Only the first sheet is read.
- Items must exist before orders that use them.
- An import cannot delete records or remove order lines.
- Clients, owners, zones, location types and units have no import. Enter them on their pages.
