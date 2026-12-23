# Import and export

Bring records in from a spreadsheet, and take any list out as one. A **file layout** says what the columns of a file mean, so files from other systems can be used as they are.

These pages are for Superusers and Shift Managers. Anyone can download a table they can open.

## Import a file

1. Open **Import & Export → Import a File**, or press **Import** on Orders, Items, Locations or Suppliers.
2. Choose the **Layout**. The standard ones recognise the usual headings, such as SKU, Qty and Order no. **Download Blank File** gives an empty file with a Help sheet.
3. Choose an Excel (`.xlsx`) or CSV file of up to 5,000 rows and 10 MB, then press **Check File**.
4. Look through the result. Nothing has been saved yet. Problem rows are at the top and say what is wrong.
5. Press **Load** to save the ready records. To fix the rest, press **Download Problem Rows**, correct that file and import it.

Checking saves every record for real and then undoes it, so it applies the same rules as entering the record by hand. If something changes between checking and loading, the record is reported as a problem and not saved.

| What | Existing records are found by | Notes |
| --- | --- | --- |
| Items | Item code | A **Barcode** column adds the barcode as well. |
| Item barcodes | Barcode | |
| Item pack sizes | Item code and unit | The unit must already be set up. |
| Locations | Location | The zone and location type must already be set up. |
| Suppliers | Supplier code | |
| Orders | Order number | One row for each order line, repeating the order number. |
| Purchase orders | Purchase order number | One row for each line, repeating the number. |
| Stock to add | Nothing: every row adds stock | Needs a reason code. The check warns if the same file was loaded before. |

A blank cell means "not given" and never wipes what is saved. Updating an order changes and adds lines; it never removes one.

**Imports** keeps the history. The rows themselves are deleted after 90 days because they can hold customers' addresses.

## Set up a layout for someone else's file

1. Open **Import & Export → File Layouts** and press **New Import Layout**.
2. Give it a name, choose what is in the file, and add an **Example file**. Its headings are matched for you.
3. On the columns page, select each row marked **Choose its heading** and press **Edit**.

For each column you can also set:

- **If blank, use**: a value for empty cells. With no heading, it is used on every row, such as your client code.
- **Change values**: one change on each line, such as `UK = GB` or `J = yes`.

The layout itself decides how dates are written, which row holds the headings, whether loading adds, updates or both, and whether one problem stops the whole file. Standard layouts cannot be changed; use **Copy** and change the copy.

## Download a table

Press the download button beside a table's search and views, then choose **Excel** or **CSV**. The file has the filters, search, sorting and columns you see, for up to 50,000 rows.

To give a customer their own headings and order, press **New Export Layout** on **File Layouts** and choose the page. Untick the columns to leave out, change headings, move columns, or **Add Fixed Text**. The layout then appears under that page's download button.

## Current limits

- Files are imported by hand. For automatic feeds use the [integration API](../components/integration-api.md).
- Old `.xls` and password-protected workbooks must be saved as `.xlsx` first. Only the first sheet is read.
- Items must exist before orders that use them.
