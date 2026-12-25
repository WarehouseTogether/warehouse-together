# Working with Data

Most pages in Warehouse Together are either **Tables** (for viewing lists of data) or **Forms** (for entering or editing data). They behave the same way everywhere, so what you learn on one page works on the others.

## Using Tables

Tables show orders, stock, shipments and most other records. A table loads 20 rows at a time, but sorting, filtering and downloading work on every row, not only the ones you can see.

### Sorting

Select a column heading to sort by it. Select it again to reverse the order. An arrow shows the direction. A table sorts by one column at a time.

### Searching

Some tables have a **Search** box above the columns. It looks in the main columns, such as the reference and name. Use a column filter when you need to be exact.

### Filtering

Every column has a filter icon. Select it, choose a condition, enter a value and press **Apply**. The conditions depend on what the column holds.

| Column | Conditions |
| --- | --- |
| Text | Contains, Does not contain, Is exactly, Does not equal |
| Number | More than, Less than, Equal to, Does not equal |
| Date | Relative date, Is on date, Is not on date, On or after date, On or before date, Between dates |
| Date and time | The same, with Relative time, exact times and Between times |
| Status | Is exactly, Does not equal, Contains, Does not contain, chosen from a list |
| Any | Is blank, Is not blank |

**Relative date** and **Relative time** move with the calendar, such as in the last 7 days or in the next 60 minutes. Use them in saved views, so that the view is still right tomorrow.

To use more than one condition on a column, select **Add condition** in its filter menu:

- **Match all (AND)** requires every condition to match, such as quantity more than 10 and less than 25.
- **Match any (OR)** accepts any condition, such as status Open or Held.

**Remove** deletes one condition. **Clear** removes the whole column filter. A column can have up to 20 conditions.

Filters on different columns always combine with AND. For example, status Open or Held together with quantity more than 10 shows only matching statuses whose quantity is above 10.

### Save a view

A view remembers the filters, sort order and visible columns, so you do not have to set them up each day.

1. Set the filters and sorting you want.
2. Select the eye icon, **Edit views**, then **Create New View**.
3. Enter a name, such as "Urgent today".
4. Untick any columns you do not need. This is also where you show columns that are hidden at first.
5. Tick **Set as default for this scope** if the page should open with this view.
6. Press **Save New**.

Choose a view from the list above the table. **My Views** are yours alone. **Global Views** are for everyone, and only administrators can create them. Your own default is used before a global one.

When you change a filter while a view is selected, a dot on the eye icon shows unsaved changes. Open it, then:

- choose **Save changes**, then **Update**, to save them to that view;
- choose **Save as new view** when the view belongs to someone else;
- choose **Reset changes** to go back.

**Delete Current View** removes the selected view.

### Downloading

The download button saves the filtered rows and visible columns as Excel or CSV, up to 50,000 rows. See [import and export](import-and-export.md#download-a-table).

### Pagination

The bottom of the table shows how many rows match and which page you are on. Use **First**, **Previous**, **Next** and **Last** to move through them. Check the total after you filter. If it is much larger or smaller than you expect, check the filters.

### Row Selection & Actions

Select a row, then press a button above the table. A button that does not apply may be missing or greyed out. Point at a greyed-out button to see why, where the page gives a reason.

Some tables have tick boxes so that you can select several rows. The box in the heading selects the rows on this page only, not every matching row. Changing the page, sorting or filters clears the selection.

Read the confirmation before you accept it. It names what will happen, and some actions cannot be undone.

### A worked example

A supervisor wants the open orders that must leave today.

1. Open **Pick → Orders → Orders**.
2. On **Ship By**, choose **Relative date**, then **In this** and **Days**. That means today, whichever day you open the view.
3. On **Status**, add three conditions with **Match all (AND)**: does not equal **Shipped**, does not equal **Shipped short** and does not equal **Cancelled**.
4. Sort by **Status**, so that orders at the same stage are together.
5. Save it as a view called "Leaving today" and make it the default.

If the table then shows 34 results, download it and you will get 34 rows.

---

## Using Forms

Forms create new records or change existing ones. A form opens as a page or in a window over the table you came from.

### Field Types

| Field | How to use it |
| --- | --- |
| Text and number | Type or scan the value. Numbers may have a minimum. |
| Autocomplete | Type a few characters, then **select a suggestion from the list**. Typing the text alone may not be enough. |
| Select menu | Choose from a list. Some let you choose several. |
| Date and time | Type the date or use the calendar. |
| File | Choose a file from your computer. |
| Checkbox | Tick for yes. |
| Grey, read-only | Shown for information. You cannot change it here. |

Fields marked `*` are required.

### Submitting

1. Check the reference at the top of the form, so that you change the right record.
2. Complete the required fields.
3. Press the main button, usually at the bottom, once.
4. Wait for the message. If something is wrong, it is shown in red beside the field or at the top of the form. Nothing is saved until you correct it.
5. Check the record in its table.

If the connection drops while you are saving, look for the record before you try again. It may already have been saved.

Refreshing or leaving a page loses anything you have not saved.

---

## Problems and what to do

| Problem | What to do |
| --- | --- |
| A record is missing from a table | Choose **No view**, clear the filters and the search box, then look again. |
| A number of rows seems wrong | Check for a default view. Its name is shown above the table. |
| **Apply** is greyed out | A condition has no value. Fill it in or press **Remove**. |
| A button is missing | Select a row first. You may also not have access to that action. |
| A choice list is empty | The records behind it have not been set up, or are inactive. |
| A form will not save and shows no message | Scroll up. The field with the problem may be off the screen. |
| A download is refused | Filter the table to 50,000 rows or fewer. |

---

## Page Configuration (Designer Mode)

Administrators can change most pages: the columns, the query, the fields and the buttons. Choose **Enter Design mode** from the account menu, then press the gear, **Configure page**. The gear does not show outside design mode. Changes are live for everyone as soon as they are saved. Read [pages](admin/pages.md) before you start.
