# Working with Data

Most pages in Warehouse Together are either **Tables** (for viewing lists of data) or **Forms** (for entering or editing data).

## Using Tables

Tables are used to display inventory, orders, shipments, and more.

### Sorting
Click any column header to sort the data by that column. 
- Click once for **Ascending** (A-Z, 0-9).
- Click again for **Descending** (Z-A, 9-0).
- A small arrow indicates the current sort direction.

### Filtering
Every column has a filter icon. Click it to open the filter menu:
- **Text Columns**: Use "Contains" or "Is exactly".
- **Numeric Columns**: Use "More than", "Less than", or "Equal to".
- **Date Columns**: Select specific dates.
- Multiple filters can be active at once to narrow down exactly what you need.

To use more than one condition on a column, click **Add condition** in its filter menu:

- **Match all (AND)** requires every condition to match, such as quantity more than 10 and less than 25.
- **Match any (OR)** accepts any condition, such as status Open or Held.

Click **Apply** to use the conditions. **Remove** deletes one condition; **Clear** removes the whole column filter.
Filters on different columns always combine with AND. For example, status Open or Held together with quantity more than 10 shows only matching statuses whose quantity is above 10.

When a saved view is selected, filter changes show as **Unsaved changes**. Choose **Save changes**, then **Update**, to save them to that view if you have permission. Otherwise, choose **Save as new view** to make a personal copy. **Reset changes** restores the saved settings.

### Downloading
The download button saves the rows and columns you see as Excel or CSV. See [import and export](import-and-export.md).

### Pagination
At the bottom of every table, you can navigate through large datasets using the pagination controls (First, Previous, Next, Last).

### Row Selection & Actions
Click a row to select it. Some actions (like "Edit" or "Delete" buttons in the toolbar) may only appear when a row is selected.

---

## Using Forms

Forms are used to create new records or update existing ones.

### Field Types
- **Autocomplete**: Start typing in these fields (e.g., Product SKU) to see a list of matching suggestions. Select one from the list.
- **Select Menus**: Choose from a predefined list of options.
- **Date/Time Pickers**: Use the built-in calendar and time selectors.
- **File uploads**: Choose a file from your computer.
- **Checkboxes**: Toggle settings on or off.

### Submitting
Click the primary action button (usually at the bottom) to save your changes. If there are errors (e.g., a required field is missing), they will be highlighted in red.

---

## Page Configuration (Designer Mode)

If you have administrative permissions, you will see a **Settings (gear) icon** at the bottom right of dynamic pages.
- Click this to open the **Page Editor**.
- You can modify the SQL query, change column visibility, add buttons, or adjust form fields.
- Changes can be saved as new versions or deployed live immediately.
