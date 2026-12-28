# Page configuration reference

Most screens in Warehouse Together are pages, and each page is described by one JSON document. The document says what the page shows, where its data comes from and what its buttons do. Change the document and the screen changes. You do not need to build or restart anything.

This reference is for administrators and developers who are comfortable with JSON and SQL. To create, copy or publish pages on screen, and to give people access to them, see [pages](../../user-guide/admin/pages.md).

A page's queries and buttons run against the live database. Work on a test system or on a copy of the page.

## Contents

- [How a page is built](#how-a-page-is-built)
- [Worked example](#worked-example)
- [Page types](#page-types)
- [Parameters, filters and dates](#parameters-filters-and-dates)
- [Forms](#forms)
- [Field types](#field-types)
- [Tables](#tables)
- [Actions](#actions)
- [Values passed to links and actions](#values-passed-to-links-and-actions)
- [Conditional behaviour](#conditional-behaviour)
- [Dashboards and widgets](#dashboards-and-widgets)
- [Record pages](#record-pages)
- [AI agent pages](#ai-agent-pages)
- [Timelines](#timelines)
- [Matrices](#matrices)
- [Workbenches](#workbenches)
- [Reports and labels](#reports-and-labels)
- [Write page SQL](#write-page-sql)
- [Validation and publishing](#validation-and-publishing)
- [Move pages between systems](#move-pages-between-systems)
- [Problems and what to do](#problems-and-what-to-do)

## How a page is built

Every document can have these parts:

| Key | Meaning |
| --- | --- |
| `type` | The [page type](#page-types). |
| `header` | `{"title": "Carriers"}`. The title at the top of the page. |
| `parameters` | Values that the page takes from its address or shows as filters. |

The rest depends on the type. A table has `elements.table`, a form has `form_structure` and `form_layout`, and a dashboard has `dashboard`.

A page also has a **name**, which is its fixed identifier, and an **alias**, which is its label in the menu. Links use the name. Neither is part of the JSON.

## Worked example

This example builds a list of carriers with a search box, a status badge, and buttons to edit and delete. The supplied **Configuration → Carriers** page does much the same, so you can compare them. The page names `my_carriers` and `my_carrier_edit` are examples.

### 1. Create the list

In **Admin → Page Manager**, create a page called `my_carriers` with the type **Table**. Open its **JSON** tab and enter:

```json
{
  "type": "Table",
  "header": {"title": "My carriers"},
  "parameters": {},
  "elements": {
    "table": {
      "sql": "SELECT code, name, adapter_key, active FROM wms.carriers ORDER BY name, code",
      "search_columns": ["code", "name"],
      "columns": {
        "code": {"title": "Code", "type": "text", "visible": true, "sort_order": 1},
        "name": {"title": "Carrier", "type": "text", "visible": true, "sort_order": 2},
        "adapter_key": {"title": "Adapter", "type": "text", "visible": true, "sort_order": 3},
        "active": {
          "title": "Status",
          "type": "bool",
          "visible": true,
          "sort_order": 4,
          "display_type": "status",
          "status_values": {
            "true": {"label": "Active", "severity": "success"},
            "false": {"label": "Not in use", "severity": "neutral"}
          }
        }
      },
      "buttons": {
        "edit": {
          "title": "Edit",
          "display_mode": "LINE_SELECTED",
          "sort_order": 1,
          "link": {
            "link_page": "my_carrier_edit",
            "open_mode": "modal",
            "parameters": {"code": {"type": "table_column", "value": "code"}}
          }
        },
        "delete": {
          "title": "Delete",
          "colour": "#dc2626",
          "display_mode": "LINE_SELECTED",
          "sort_order": 2,
          "disabled_when": {"source": "row", "field": "active", "op": "eq", "value": true},
          "disabled_reason": "Make the carrier inactive first.",
          "action": {
            "type": "sql",
            "selection": "single",
            "confirm": "Delete carrier {row.name}?",
            "sql": "DO $$ BEGIN IF EXISTS (SELECT 1 FROM wms.carrier_accounts WHERE carrier_code = :code) THEN RAISE EXCEPTION 'Carrier % is used by carrier accounts and cannot be deleted.', :code; END IF; DELETE FROM wms.carriers WHERE code = :code; END $$",
            "on_success": {"message": "Carrier {row.name} deleted", "refresh": "table"}
          }
        }
      }
    }
  }
}
```

### 2. Create the form

Create a second page called `my_carrier_edit` with the type **Form**:

```json
{
  "type": "Form",
  "header": {"title": "Edit carrier"},
  "parameters": {"code": {"type": "string"}},
  "load_sql": "SELECT code, name, adapter_key, active FROM wms.carriers WHERE code = :code",
  "form_layout": {
    "mode": "grid",
    "columns": {"md": 1, "xl": 2},
    "gap": "normal",
    "label_position": "top"
  },
  "form_structure": [
    {"type": "text", "name": "code", "label": "Code", "readOnly": true, "autoPopulateColumn": "code"},
    {"type": "text", "name": "name", "label": "Name", "required": true, "maxlength": 60, "autoPopulateColumn": "name"},
    {
      "type": "text",
      "name": "adapter_key",
      "label": "Adapter",
      "required": true,
      "help": "The name of the carrier connection.",
      "autoPopulateColumn": "adapter_key"
    },
    {"type": "checkbox", "name": "active", "label": "Active", "autoPopulateColumn": "active"},
    {
      "type": "button",
      "id": "save",
      "button_label": "Save changes",
      "variant": "primary",
      "action": {
        "type": "sql",
        "sql": "UPDATE wms.carriers SET name = :name, adapter_key = lower(:adapter_key), active = :active WHERE code = :code",
        "on_success": {"message": "Carrier {form.name} saved", "refresh": "close_and_refresh"}
      }
    }
  ]
}
```

### 3. Publish and try it

1. Save both pages. Assign the same groups to both on the **Permissions** tab.
2. Open **My carriers**. Type part of a code in the search box. The list shows only the matching rows.
3. Select one carrier and press **Edit**. The form opens over the list with the carrier's details.
4. Untick **Active** and press **Save changes**. The form closes, a message appears and the badge changes to **Not in use**.
5. Select the same carrier. **Delete** is now available.
6. Press **Delete** and confirm. If the carrier has an account, the page shows the message from the SQL and deletes nothing.

### What each part does

| Part | Effect |
| --- | --- |
| `:code` in the form's `load_sql` | Takes its value from the page address. The **Edit** link put it there from the selected row. |
| `autoPopulateColumn` | Fills a field from a column of that query. |
| `:name` in the save SQL | Takes the value the user typed. |
| `disabled_when` | Greys out **Delete** while the carrier is active, with a reason. |
| `RAISE EXCEPTION` | Stops the deletion and shows your message. |
| `close_and_refresh` | Closes the form and reloads the list. |

## Page types

These are all the types a page can have. The first group is for pages you design.

| Type in JSON | Name on screen | Use it for |
| --- | --- | --- |
| `Table` | Table | A list from a query, with filters and buttons. |
| `Form` | Form | Entering or changing one record. |
| `workbench` | Workbench (Form + Table) | A form and a related list on one screen. |
| `dashboard` | Dashboard | Up to 24 widgets together. |
| `widget` | Widget | One number, chart or short list. |
| `timeline` | Timeline | People or places down the side and time across. |
| `matrix` | Matrix | A grid of values to edit together. |
| `record` | Record (Details + Tabs) | One thing, such as a wave or an order, with its facts, buttons and lists. |
| `agent` | AI Agent | A chat that finds things in your other pages and prepares changes. |
| `report` | Report | A printable document. |
| `label` | Label | A label for a ZPL printer. |

The second group holds special screens. The layout and behaviour are built in, and the JSON changes only some settings. The simplest way to make one is to copy the supplied page.

| Type in JSON | Name on screen | Use it for |
| --- | --- | --- |
| `inbound_schedule` | Inbound Schedule | Booking deliveries into receiving slots. |
| `packing_bench` | Pack Bench | Packing. |
| `wave_order_selection` | Wave Screen | Deprecated. The earlier Manage Wave screen. Existing pages keep working in 1.x; use a [record page](#record-pages) instead. |
| `inspection` | Inspection | Recording an inspection. |
| `process_flow` | Process Flow Diagram | A diagram of a process. |
| `warehouse_3d` | Warehouse 3D | The warehouse model. Its settings are `source_page`, `edit_page` and `units`. |
| `builtin` | Built-in Screen | A fixed administration screen, chosen with `builtin.screen`. |

`builtin.screen` can be `operations`, `scheduler`, `logs`, `handset_sessions`, `handset_apps`, `page_manager`, `api_schema` or `api_schema_engine`.

## Parameters, filters and dates

A parameter is a named value that the page's SQL, buttons and links can use. It comes from the page address, from the link that opened the page, or from a filter.

```json
"parameters": {
  "day": {"type": "date", "label": "Day", "default": "today"},
  "team": {"type": "string", "label": "Team", "lookup_source": "planning_teams"}
}
```

| Setting | Meaning |
| --- | --- |
| `type` | Required. `string`, `number`, `date`, `boolean`, `int`, `integer`, `bigint`, `float` or `decimal`. |
| `default` | The value to use when none is given. |
| `label` | Shows the parameter as a filter. Works on tables, matrices, timelines and dashboards. |
| `options` | A fixed list of `{"value": ..., "label": ...}` for the filter. |
| `lookup_source` | A lookup source that fills the filter. Use this or `options`, not both. Both need a `label`. |
| `sort_order` | The order of the filters. |

A name starts with a letter or underscore, and then has letters, numbers and underscores only. `current_user_id` and `current_user_email` are reserved.

When someone changes a filter, the page reloads its data. A `date` filter also has buttons for the previous and next day.

A date default can be `today`, `tomorrow`, `monday` (this week's) or `next_monday`. They also work as the `defaultValue` of a date or datetime field. The SQL always receives the actual date.

Lookup sources are named lists, kept under **Admin → Global Settings → Lookup Sources**.

## Forms

A form needs `form_structure`, a list of fields and buttons, and `form_layout`.

### Layout

```json
"form_layout": {
  "mode": "grid",
  "columns": {"md": 1, "xl": 2},
  "gap": "normal",
  "label_position": "top"
}
```

| Setting | Values |
| --- | --- |
| `mode` | Always `grid`. |
| `columns.md`, `columns.xl` | 1 to 6 columns on medium and extra-large screens. The default is 2, and `xl` follows `md`. Phones always use one column. |
| `gap` | `compact`, `normal` or `spacious`. |
| `label_position` | `top` or `side`. |

A field can set its own width with `"layout": {"xl": {"span": 2, "start": 1}}`. `span` is a number of columns or `"full"`. `start` is a column number or `"auto"`.

### Load the values

Fill the form in one of two ways:

- `load_sql` is a query that returns one row. Each field takes the column named in its `autoPopulateColumn`.
- `load_source` names a page operation, for example `{"type": "operation", "operation": "lifecycle.config"}`. It returns an object, and the fields are filled in the same way.

Set one, not both. In the form editor, the **Values from** setting on the **Load SQL** tab switches between them.

## Field types

### Inputs

| Type | What it is | Its own settings |
| --- | --- | --- |
| `text` | One line of text | `minlength`, `maxlength`, `pattern` |
| `textarea` | Several lines of text | `rows` |
| `number` | A number | `min`, `max`, `step` |
| `date` | A date | `min`, `max`, each an ISO date or `today` |
| `datetime` | A date and time | |
| `checkbox` | A tick box. Its value is `true` or `false` | |
| `radio` | A choice shown as buttons | `options` |
| `select` | A choice from a fixed list | `options`, `multiple` |
| `model_select` | A choice from a lookup source | `lookup_source` (required), `lookup_params`, `multiple` |
| `autocomplete` | Suggestions from a lookup source as the user types | `lookup_source` (required), `lookup_params` |
| `password` | Hidden text | `minlength`, `pattern` |
| `code` | An editor for SQL, JSON, Python or text | `language`, `rows` |
| `file` | A file to send | `accept`, `max_size_mb` |
| `guid` | A unique identifier, filled in when the form opens | |
| `autogen_id` | A unique identifier, created by the server when none is sent | |
| `hidden` | A value the user does not see | |

### Display only

These are not sent with the form and need no `name`.

| Type | What it shows | Its own settings |
| --- | --- | --- |
| `header` | A section heading | `label` |
| `alert` | A coloured note | `text`, and `alertType`: `info`, `success`, `warning` or `danger` |
| `button` | A button | `id` (required), `button_label`, `variant`, `action` |
| `image` | A picture | `source_field` |
| `label_preview` | A drawing of a ZPL label | `source_field`, `media_field` |

A button's `variant` is `primary`, `secondary` or `danger`.

### Settings for every input

| Setting | Meaning |
| --- | --- |
| `name` | Required, and unique on the form. The SQL uses it as `:name`. |
| `label` | The text beside or above the field. |
| `required` | A value must be present. `0` and an unticked box count as values. Spaces alone do not. |
| `readOnly` | Shows the value but does not let the user change it. |
| `placeholder` | Example text in an empty field. |
| `help` | A short line under the field. |
| `defaultValue` | The starting value. |
| `autoPopulateColumn` | The column that fills the field when the form loads. |
| `visible_when`, `required_when`, `disabled_when` | See [conditional behaviour](#conditional-behaviour). |
| `layout` | The field's place in the grid. |

Write settings directly on the field. The keys `default` and `properties` are refused.

### Choices and lookups

Give fixed choices as `{"value": "EA", "label": "Each"}`.

`lookup_params` passes values to a lookup source, so that one choice can narrow another. Each entry names a field on the form, or a page parameter with `url:` in front:

```json
{
  "type": "model_select",
  "name": "account_id",
  "label": "Account",
  "lookup_source": "example_accounts",
  "lookup_params": {"carrier": "carrier_code", "client": "url:client_id"}
}
```

When a value it depends on changes, a `model_select` is cleared, because the old choice may no longer apply.

With `"multiple": true`, a `select` or `model_select` shows tick boxes and its value is a list. `required` then means at least one.

- `load_sql` can fill it from a PostgreSQL array or a JSON array.
- A `sql` action receives an array: `WHERE role = ANY(:roles)`.
- A `request` action sends a JSON array.

### Code fields

`language` is `sql`, `json`, `python` or `text`. `rows` is from 2 to 60, and the default is 10. The value is plain text.

```json
{"type": "code", "name": "sql_query", "label": "SQL", "language": "sql", "rows": 14, "autoPopulateColumn": "sql_query"}
```

### Password fields

A password field always starts empty. It cannot have `autoPopulateColumn` or `defaultValue`. You cannot put its value in an address, a message or a confirmation. Send it in the body of a `request` action, through `json_mapping`, to a route that stores it safely.

### Files

A file reaches the action as an object with `name`, `size` and `content`, where `content` is base64. Pass it to an operation:

```json
{"type": "file", "name": "sheet", "label": "File", "accept": ".xlsx,.csv", "max_size_mb": 10}
```

An operation can also return a file. A result with `"download": {"name": ..., "type": ..., "content": ...}` is saved by the browser.

### Pictures and label previews

- `image` shows the picture whose address is in the field named by `source_field`. Only `http`, `https` and relative addresses are shown. Anything else shows "No image".
- `label_preview` draws the ZPL held in the field named by `source_field`. `media_field` can name a field that holds the label size as JSON, with `width_mm`, `height_mm`, `dpmm`, `dpi` or `orientation`. Missing values come from the ZPL, and then from a 100 × 150 mm label.

## Tables

A table is described under `elements.table`.

| Setting | Meaning |
| --- | --- |
| `sql` | The query that supplies the rows. |
| `source` | A page operation that supplies the rows. Use this or `sql`, not both. |
| `columns` | The columns, by name. |
| `buttons` | The buttons, each under its own key. |
| `search_columns` | Adds one search box over these columns. |
| `refresh` | Reloads the rows every so many seconds. `0` is off. Otherwise use 5 to 86400. |
| `export` | `false` removes the download button and refuses downloads. |

### Columns

| Setting | Meaning |
| --- | --- |
| `title` | The heading. |
| `type` | The data type, such as `text`, `integer` or `date`. It decides which filter is shown. |
| `visible` | `false` hides the column but keeps its value for links and buttons. |
| `sort_order` | The position. |
| `link` | Makes the value a link to another page. |
| `display_type` | `text`, `number`, `percentage`, `date`, `datetime` or `status`. |
| `decimal_places` | 0 to 6, for numbers. |
| `show_progress_bar` | Draws a bar behind a percentage. |
| `date_style` | `short`, `medium`, `long` or `full`. |
| `time_style` | `short`, `medium` or `long`. |
| `sort_by` | Another column to sort on. |

A column that shows a date as words, such as `Mon 04 Jan`, sorts alphabetically. Return the real date as a second, hidden column and name it in `sort_by`:

```json
{
  "day_label": {"title": "Day", "sort_by": "day"},
  "day": {"title": "Day", "visible": false}
}
```

### Status badges

Set `display_type` to `status` and describe each value:

```json
{
  "title": "Status",
  "display_type": "status",
  "status_values": {
    "PROCESSING": {"label": "Processing", "severity": "info"},
    "COMPLETED": {"label": "Completed", "severity": "success"},
    "FAILED": {"label": "Failed", "severity": "danger"}
  }
}
```

The severities are `neutral`, `info`, `success`, `warning` and `danger`. Each has its own colour and icon. Values must match exactly, including capitals. For a yes or no column, use `true` and `false`. A value you have not listed shows its own text with a neutral badge. An empty value shows a dash.

`"icon_only": true` on a value shows only the icon. The label is still available on hover and to screen readers. Filters and actions use the original value.

### Buttons

| Setting | Meaning |
| --- | --- |
| `title` | The text on the button. |
| `display_mode` | When to show it: `ALWAYS`, `LINE_SELECTED` or `LINE_UNSELECTED`. |
| `sort_order` | The position. |
| `colour` | A colour code, such as `#dc2626` for a dangerous action. Leave it out for the standard colour. |
| `link` | Opens another page. |
| `action` | Does something. See [actions](#actions). |
| `visible_when`, `disabled_when`, `disabled_reason` | See [conditional behaviour](#conditional-behaviour). |

A link has a `link_page`, an `open_mode` and `parameters`. The open mode is `direct`, `modal` (over the page) or `side` (a panel at the side).

### Search, selection and reloads

- The search box finds rows where any of the `search_columns` contains the text, in any mixture of capitals. It works together with the column filters.
- Automatic refresh keeps filters, sorting and page number. It stops while the browser tab is hidden.
- After a reload, selected rows stay selected if they are still there. They are matched on the `id` column, so return a unique `id`.
- Changing page, sort order or filter clears the selection.

To open a table with filters already applied, save a global view and mark it as the default. See [working with data](../../user-guide/working-with-data.md).

### Select every row

`"select_all": true` on `elements.table` lets a button with `"selection": "multiple"` act on every row that matches the search and filters, not only the page on screen. Tick the box in the table heading and the table offers **Select all N rows**. The limit is 5,000 rows.

The browser sends the search, the filters and the number shown. The server finds the rows again, and refuses if the number has changed. Turn it on only for buttons whose action can handle that many rows in one go.

### Rows from an operation

```json
"source": {"type": "operation", "operation": "lookups.preview"}
```

The operation receives the page's parameters and returns a list of rows. Filters, sorting, search and paging work as they do for SQL. Operations are Python functions registered in `Web/page_system/admin_operations/` or `Web/page_system/rendering/helpers/page_operations.py`. Adding one needs a developer.

## Actions

A button on a form or table does its work through `action`.

| `type` | What it does | Needs |
| --- | --- | --- |
| `sql` | Runs SQL in one transaction. | `sql` |
| `request` | Calls a route in this application. | `request` |
| `operation` | Runs a registered page operation. | `operation` |
| `navigate` | Goes to another page without saving. | `on_success.navigate` |

| Other setting | Meaning |
| --- | --- |
| `selection` | How many table rows are needed: `none`, `single` or `multiple`. |
| `input` | Extra named values to pass in. |
| `confirm` | A question to ask first. |
| `on_success` | What to do afterwards. |

**Prefer `request` or `operation` for anything that moves stock.** They go through the application's own checks. SQL that changes stock tables directly skips those checks and can leave stock wrong.

An operation can be marked `@recorded` in its Python code. If the answer is lost and the user presses the button again within 10 minutes, they get the first result and the work is not done twice. Operations that commit for themselves cannot be marked.

### Call a route

```json
"action": {
  "type": "request",
  "selection": "single",
  "confirm": "Cancel print job {row.id} for {row.printer_name}?",
  "request": {
    "method": "POST",
    "url": "/api/printing/jobs/{id}/cancel",
    "path_mapping": {"id": {"type": "table_column", "value": "id"}}
  },
  "on_success": {"message": "Print job cancelled", "refresh": "table"}
}
```

| Setting | Meaning |
| --- | --- |
| `method` | `GET`, `POST`, `PUT`, `PATCH` or `DELETE`. The default is `POST`. |
| `url` | A path in this application. |
| `path_mapping` | Values for the names in braces in the path. |
| `query_mapping` | Values for the query string. |
| `json_mapping` | Values for the body. |

The call waits up to 15 seconds.

A `sql` action can also have a `request`. The SQL runs first and its result can supply the request's values. The SQL is saved before the request is sent, so a failed request does not undo it.

### After it works

| Setting in `on_success` | Meaning |
| --- | --- |
| `message` | The text to show. |
| `message_mode` | `toast`, which fades, or `dialog`, which the user must close. |
| `copy` | For a dialog, what its **Copy** button copies. Without it, the whole message is copied. |
| `acknowledge` | For a dialog, a tick box that must be ticked before it closes. |
| `refresh` | `none`, `page`, `table` or `close_and_refresh`. |
| `navigate` | The next page, with `page`, `params` and `open_mode`. |

Use a dialog for something the user must not miss, such as a key that is shown once:

```json
"on_success": {
  "message": "Key created: {result.raw_key}. Copy it now; it is not shown again.",
  "message_mode": "dialog",
  "copy": "{result.raw_key}",
  "acknowledge": "I have stored this key",
  "refresh": "page"
}
```

### Values in messages

| Placeholder | Value |
| --- | --- |
| `{result.key}` | From the result of the action. `{result.key.id}` reaches further in. |
| `{form.field}` | What the user entered. |
| `{row.column}` | From the selected row, or the first of several. |
| `{params.name}` | A page parameter. |
| `{record.column}` | From the record, on a [record page](#record-pages) and in its tabs. |

`message`, `copy` and `confirm` accept them. In `confirm`, nothing has run yet, so `{result...}` is empty. A missing value shows as nothing. Any other prefix is refused when you save.

## Values passed to links and actions

Links, `input` and the request mappings all use the same form, `{"type": ..., "value": ...}`:

| Type | Value |
| --- | --- |
| `literal` | The value itself. |
| `form_field` | A field on the form. |
| `url_param` | A page parameter. |
| `table_column` | A column of the selected row. |
| `record_field` | A column of the record, on a [record page](#record-pages) and in its tabs. |
| `selected_rows` | All the selected rows. |
| `action_result` | A value from the result, for use after the action. |

A link target can be:

- the name of a page, such as `"my_carrier_edit"`
- a screen in the application, starting with `#/`, such as `"#/admin/pages?type=label"`
- one of the values above, when the target differs by row.

```json
"link": {
  "link_page": {"type": "table_column", "value": "page_name"},
  "parameters": {"id": {"type": "table_column", "value": "id"}}
}
```

Links to other websites and to scripts are refused.

## Conditional behaviour

Three rules change a field or button while the user works.

| Rule | Works on | Effect |
| --- | --- | --- |
| `visible_when` | Fields and buttons | Shows it only when the rule is true. |
| `disabled_when` | Fields and buttons | Stops changes to a field, or presses of a button. |
| `required_when` | Input fields | Makes the field compulsory. |

`disabled_reason` explains a disabled button. In the editors, the same settings are under **Conditional behavior**.

```json
{
  "type": "text",
  "name": "damage_reason",
  "label": "Damage reason",
  "visible_when": {"source": "form", "field": "damaged", "op": "eq", "value": true},
  "required_when": {"source": "form", "field": "damaged", "op": "eq", "value": true}
}
```

| Source | Available on | Meaning |
| --- | --- | --- |
| `form` | Forms | A field's current value. |
| `row` | Table buttons | A column of the selected row, when exactly one is selected. |
| `selection` | Table buttons | The field `count`, the number of rows selected. |
| `params` | Both | A page parameter. |
| `record` | Record pages, and the pages in their tabs | A column of the record. |

| Operator | True when |
| --- | --- |
| `eq`, `ne` | The value is, or is not, equal. Capitals matter. |
| `in`, `not_in` | The value is, or is not, in a list. |
| `gt`, `gte`, `lt`, `lte` | The number is greater or less. |
| `empty`, `not_empty` | The value is missing, or present. These take no `value`. |

Apart from `empty` and `not_empty`, a comparison with a missing value is false, including `ne` and `not_in`.

Combine rules with `{"all": [...]}`, `{"any": [...]}` and `{"not": {...}}`. You can nest them five deep, with up to 100 parts for each field or button.

A hidden field keeps its value and still sends it, but it is not checked. The server checks the rules again when a button is pressed. Even so, treat them as help for the user, not as security. The database or service must still refuse work that is not allowed.

## Dashboards and widgets

A widget shows one thing from one query. A dashboard arranges widgets, and each widget is its own page. In this example, the widget page is called `my_carrier_kpi`:

```json
{
  "type": "widget",
  "header": {"title": "Carriers not in use"},
  "parameters": {},
  "widget": {
    "kind": "kpi",
    "sql": "SELECT count(*) AS value FROM wms.carriers WHERE NOT active",
    "value": "value",
    "warning": 1,
    "critical": 5
  }
}
```

| Widget setting | Meaning |
| --- | --- |
| `kind` | `kpi`, `progress`, `bar`, `line`, `donut` or `table`. |
| `sql` | A query that only reads. It may take 2.5 seconds and the widget shows up to 100 rows. |
| `value`, `label`, `target` | The columns to use. |
| `prefix`, `suffix` | Text around the number. |
| `color` | The colour. |
| `warning`, `critical` | Numbers at which the widget changes colour. |
| `link` | The page to open when it is pressed. |
| `linkField`, `linkParam` | The column to pass to that page, and the parameter to pass it as. Set both or neither. |

```json
{
  "type": "dashboard",
  "header": {"title": "Carrier overview"},
  "parameters": {},
  "dashboard": {
    "refresh": 60,
    "widgets": [{"page": "my_carrier_kpi", "width": 3, "height": 1}]
  }
}
```

`width` is 3, 4, 6, 8, 9 or 12 of 12 columns, and the default is 6. `height` is 1, 2 or 3. `refresh` is `0` or 15 to 86400 seconds. A reader sees "Widget unavailable or access denied." for a widget page that their group cannot open, so give the groups access to the widgets as well.

## Record pages

A `record` page shows one thing, such as a wave or an order: its facts, its progress, its buttons, and other pages as tabs. **Manage Wave** is one.

```json
{
  "type": "record",
  "header": {"title": "Order"},
  "parameters": {"order_id": {"type": "string", "required": true}},
  "record": {
    "sql": "SELECT o.id, o.customer, o.status, CASE WHEN o.status <> 'NEW' THEN 'Picking has started' ELSE '' END AS cancel_blocked FROM wms.orders o WHERE o.id = :order_id",
    "title": "Order {record.id}",
    "not_found": "This order does not exist.",
    "refresh": 5,
    "refresh_when": {"source": "record", "field": "status", "op": "in", "value": ["NEW", "PICKING"]},
    "fields": {"customer": {"title": "Customer", "sort_order": 1}, "status": {"title": "Status", "sort_order": 2}},
    "steps": {"field": "status", "items": [{"title": "New", "values": ["NEW"]}, {"title": "Pick", "values": ["PICKING", "PICKED"]}]},
    "buttons": {
      "cancel": {
        "title": "Cancel Order",
        "disabled_when": {"source": "record", "field": "cancel_blocked", "op": "not_empty"},
        "disabled_reason": "{record.cancel_blocked}",
        "action": {"type": "request", "selection": "none", "confirm": "Cancel order {record.id}?", "request": {"method": "POST", "url": "/api/orders/{id}/cancel", "path_mapping": {"id": {"type": "record_field", "value": "id"}}}}
      }
    },
    "sections": [{"title": "Lines", "page": "order_lines", "parameters": {"Order_ID": {"type": "url_param", "value": "order_id"}}}]
  }
}
```

- `sql` returns one row. Use `source` instead to take the row from a page operation, as a table does.
- `fields` are set up like table columns. The row may hold more than `fields` shows.
- `steps` shows progress. A value in no step highlights nothing, so your own statuses are safe.
- `buttons` are table buttons that need no selected row.
- `sections` are Table or Form pages, shown as tabs. Each still works on its own and keeps its own permissions. A tab the user may not open is left out. The open tab is kept in the address.
- `refresh` works as it does for a table. `refresh_when` limits it, so a finished record is left alone.

To say why a button is off, return the reason as a column and use it as above. The server checks the same rule when the button is pressed.

Pages shown as sections can use the record too: `{"source": "record", ...}` in conditions, `{"type": "record_field", "value": "status"}` in links and action inputs, and `{record.status}` in confirm text and reasons. A button that uses the record is hidden when its page is opened on its own. The browser sends only which record page it is; the server loads the record itself.

The settings are listed at the top of `Web/page_system/records.py`. Edit them on the **JSON** tab.

## AI agent pages

An `agent` page is a chat with an AI agent. Its `agent` section sets what the agent is for, which pages it may use and whether it may prepare changes. See [AI agents](../ai-agent/agents.md#page-settings).

## Timelines

A timeline shows a day or a week. The supplied rota is one. It uses two queries that return columns with fixed names.

| Setting | Meaning |
| --- | --- |
| `lanes_sql` | The rows. Returns `id`, `title` and, if you like, `group_title`. |
| `items_sql` | The blocks. Returns `id`, `lane_id`, `start_at`, `end_at` and `title`. It can also return `subtitle`, `status`, `locked` and `link_page`. |
| `lane_heading` | The heading over the rows. |
| `day_start`, `day_end` | The hours shown, as `HH:MM`. The defaults are `06:00` and `18:00`. |
| `default_view` | `day` or `week`. |
| `status_values` | Colours for statuses, as for [status badges](#status-badges). |
| `summary` | A line of totals, with a `title` and a `sql` that returns `start_at` and `value`. |
| `item_link` | What opens when a block is pressed. |
| `create_link` | What opens for an empty space. |
| `move_action` | A `sql` or `operation` action that saves a dragged block. |
| `buttons` | Buttons, as on a table. |

The queries can use `:range_start` and `:range_end` for the period on screen, as well as the page's parameters. A block with no `lane_id` appears in an **Unassigned** row. A block with `locked` set to true cannot be dragged.

Links, buttons and `move_action` can use the block's own columns, or `lane_id`, `start_at` and `end_at` for an empty space. They can also use `start_local`, `end_local`, `date` and `week_start`.

A timeline shows up to 500 rows and 2,000 blocks. Each query may take 5 seconds. The date and view are in the page address, so a link returns to the same place.

## Matrices

A matrix is a grid in which people edit many values and save them together.

| Setting | Meaning |
| --- | --- |
| `sql` | One row for each cell. Returns `row_key`, `row_title`, `col_key`, `col_title` and `value`. It can also return `parent_key` and `editable`. |
| `row_heading` | The heading over the row titles. |
| `cell` | `{"type": "number", "min": 0, "max": 100, "step": 1}`, or `{"type": "select"}` with `options`, a `lookup_source` or both. |
| `show_totals` | Shows totals. Only for number cells. |
| `save_action` | Required. A `sql` or `operation` action. |
| `buttons` | Buttons with a `title` and a `link`. |

Rows and columns appear in the order in which the query first returns them. A row named as the `parent_key` of others is a total. Typing into it spreads the number over its children. `editable` set to false makes a row read-only.

A `sql` save runs once for each changed cell, with `:row_key`, `:col_key` and `:value`. An `operation` runs once with all of them. Either way, one error undoes the whole save. A matrix holds up to 20,000 cells, and one save can change up to 5,000.

## Workbenches

A workbench joins an existing form page and an existing table page:

```json
{
  "type": "workbench",
  "header": {"title": "Carrier and accounts"},
  "parameters": {"code": {"type": "string"}},
  "workbench": {
    "form": {
      "page": "my_carrier_edit",
      "title": "Carrier",
      "parameters": {"code": {"type": "url_param", "value": "code"}}
    },
    "table": {
      "page": "my_carrier_accounts",
      "title": "Accounts",
      "show_actions": true,
      "parameters": {"code": {"type": "url_param", "value": "code"}}
    },
    "validation": {
      "source": "form_load",
      "child": "form",
      "field": "code",
      "matches_parent_parameter": "code",
      "message": "Carrier was not found. Open it from the list."
    },
    "layout": {"desktop": "rows", "form_content_width": "full", "show_section_headers": true}
  }
}
```

- `parameters` for each part take a `url_param` or a `literal`.
- `validation` checks that the form found the right record before it shows the page.
- `layout.desktop` is `rows` or `columns`. On small screens the form is always above the table.
- `layout.section_style` is `card` or `flat`, and `form_content_width` is `contained` or `full`.
- `table.show_actions` shows or hides the table's buttons.

Users need access to all three pages.

## Reports and labels

Both fill a template with data from named queries, called datasets. Templates use Jinja, such as `{{ data.Order.id }}`.

| Report setting | Meaning |
| --- | --- |
| `report.datasets` | Named queries. Each has `sql` and a `mode`: `one` row, `many` rows or a `scalar` value. The default is `many`. |
| `report.template_html` | The HTML of the document. |
| `report.styles_css` | Its styles, including the paper size with `@page`. |

| Label setting | Meaning |
| --- | --- |
| `label.template_zpl` | The ZPL. |
| `label.datasets` | Named queries, as for reports. |
| `label.media` | `width_mm`, `height_mm`, `dpmm` (printer dots for each millimetre) and `orientation`. |
| `label.printing` | The usual `printer_code` and `copies`. |

Page parameters are available as `params`, for example `{{ params.container_id }}`. You can also design labels on screen. See [labels and printers](../../user-guide/admin/labels-and-printers.md).

## Write page SQL

### Use named values

Write `:name` for every value. Never build SQL by joining text. Parameters, fields and columns of the selected row can all be used this way.

### Know who is using the page

`:current_user_id` and `:current_user_email` hold the signed-in user. The server sets them, and no address or field can change them.

```sql
SELECT id, name, (created_by = :current_user_id) AS is_mine
FROM wms.saved_reports
```

Table SQL, `load_sql` and action SQL can use them. Page operations do not receive them. To show a button only to a record's owner, return a column like `is_mine` and use it in `visible_when`.

### Refuse an action with a clear message

Raise an exception with a message for the user:

```sql
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM wms.product_uoms WHERE uom_code = :code) THEN
        RAISE EXCEPTION 'UOM % is used by an item and cannot be deleted.', :code;
    END IF;
    -- Make the change here, after every check has passed.
END $$;
```

The page shows the message and undoes the whole action. It skips the success message, refresh, navigation and any request that would have followed.

An `UPDATE` or `DELETE` that finds no rows still counts as a success. If that means the work was not done, follow it with `IF NOT FOUND THEN RAISE EXCEPTION ...; END IF;`.

A check or exclusion constraint can carry its own message in its comment:

```sql
COMMENT ON CONSTRAINT example_dates_check ON wms.example IS 'The end must be after the start';
```

Forms, tables, matrices and timelines show that text when a save breaks the constraint. Without a comment they show a general message.

## Validation and publishing

Saving a page makes a new version and puts it live at once. Only administrators can save. The server checks the document first and refuses one that is not valid.

| It checks | It does not check |
| --- | --- |
| The page has the parts its type needs | That the SQL is correct |
| Field names and button identifiers are unique | That a linked page or lookup source exists |
| Field, action, layout and refresh settings are allowed | That the user has permission in a service the page calls |
| Mappings name real fields and parameters | That the page does what you meant |

Use the editor's preview for SQL, and try every button on a test system.

Page settings from other sources may use top-level `action_sql`, `action_rest`, `on_success_forward` or `actions`. These are refused. Put the action on its button, under `action`.

If somebody else saved the page after you opened it, your save is refused. Reload it and make your change again. To go back to an earlier version, see [pages](../../user-guide/admin/pages.md#go-back-to-an-earlier-version).

The browser and the server apply the same rules to what users enter. The server uses the user's own time zone to decide what `today` means.

## Move pages between systems

The supplied pages are stored as files in `Web/page_system/catalog/`. Developers use these commands from the root of the source, in an environment that can reach the database:

| Command | What it does |
| --- | --- |
| `python -m Web.page_system.catalog validate` | Checks every page file. |
| `python -m Web.page_system.catalog diff` | Lists what a synchronisation would change. |
| `python -m Web.page_system.catalog sync` | Previews the synchronisation. |
| `python -m Web.page_system.catalog sync --apply` | Applies it to the database. |
| `python -m Web.page_system.catalog export-all` | Writes every live page to the files. |

An installation or upgrade runs the synchronisation for you. If a page was changed on your system and also in the files, it is reported as a conflict and is not overwritten. `sync --apply --force` overwrites your changes, so export or copy them first.

For one page, the simplest way is to copy its **JSON** from one system's editor to the other.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| "Table pages require elements.table" | The table settings are in the wrong place. |
| "form_layout.mode must be 'grid'" | Every form needs a `form_layout`. |
| "use defaultValue and direct field properties" | Replace `default` or `properties`. |
| "unknown form field" or "unknown URL parameter" | A mapping has a name that is not on the page. |
| "status_values requires display_type='status'" | Add the display type to the column. |
| A field is empty when the form opens | Check that `autoPopulateColumn` matches a column in the query, and that the link passes the parameter. |
| A button is missing | Check its `display_mode` and `visible_when`, and select a row. |
| A page works for you but not for others | Assign their group to it, and to every page it opens or contains. |
| An action says it worked but changed nothing | The SQL found no rows. Add a check, as in [write page SQL](#refuse-an-action-with-a-clear-message). |
| A page is slow | Return fewer rows and columns, or add a filter. |

## Related guides

- [Pages](../../user-guide/admin/pages.md)
- [Dashboards and reports](../../user-guide/dashboards-and-reports.md)
- [Labels and printers](../../user-guide/admin/labels-and-printers.md)
- [Browser interface](index.md), for changing the source code
