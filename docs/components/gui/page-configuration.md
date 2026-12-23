# Dynamic page configuration

Page configurations use one nested action contract. The page-system validator is shared by the page editor save route, internal page tools, catalog validation, and activation/revert of saved versions. Invalid publication returns field/action-specific errors before changing the live version.

## Forms

```json
{
  "type": "Form",
  "header": {"title": "Example"},
  "parameters": {},
  "load_sql": "",
  "form_layout": {
    "mode": "grid",
    "columns": {"md": 1, "xl": 1},
    "gap": "normal",
    "label_position": "side"
  },
  "form_structure": [
    {"type": "number", "name": "quantity", "label": "Quantity", "required": true, "min": 1},
    {
      "type": "button",
      "id": "preview_quantity",
      "button_label": "Preview",
      "action": {
        "type": "sql",
        "sql": "SELECT :quantity AS quantity",
        "confirm": "Preview this quantity?",
        "on_success": {"message": "Preview complete", "refresh": "none"}
      }
    }
  ]
}
```

All forms use the same responsive renderer. One-column grids with side labels retain the earlier vertical arrangement; existing multi-column layouts retain their placement. Phones stack to one column. The layout editor no longer switches to a separate legacy renderer.

Field names must be unique. Button IDs must be stable and unique. Editor-only `_id` values are stripped before saving; explicit button IDs are preserved rather than silently renamed. Select/radio options use `value` and `label`. Field settings are direct properties; defaults use `defaultValue`, not a nested `properties` object or `default`.

## Actions

Forms store actions on button fields; tables store actions on their existing button entries. Both use the same `action` object:

- `type: "sql"` with `sql` runs configured SQL.
- `type: "request"` with `request` calls an existing endpoint. Request settings include `method`, `url`, and optional `json_mapping`, `query_mapping`, and `path_mapping`.
- A SQL action may also contain `request` when its SQL result supplies the request payload. This preserves existing service-backed workflows and their transaction behavior.
- `type: "operation"` with `operation` names an existing whitelisted service operation.
- `type: "navigate"` requires `on_success.navigate` and changes page without pretending to save a record or validating unrelated inputs.

Optional `selection` is `none`, `single`, or `multiple`. `input` contains value mappings. `confirm` contains the confirmation message. `on_success` contains `message`, `refresh`, and/or `navigate`. Navigation uses `page`, `params`, and `open_mode` (`direct`, `modal`, or `side`).

### Success messages with values, and dialogs

`on_success.message` may contain placeholders filled on the server after the action runs:

- `{result.key}`: a value from the action result (the SQL row, the request's JSON, or the operation's return value). Dotted paths reach into objects: `{result.key.id}`.
- `{form.field}`: a submitted form value.
- `{row.column}`: the selected table row (the first one when several are selected).
- `{params.name}`: a page URL parameter.

A missing value renders as empty text and never fails the action. Lists of plain values render as `a, b`; objects as JSON. Other braces are left as written. Publishing rejects placeholders with another prefix (for example `{results.key}`).

`on_success.message_mode: "dialog"` shows the message in a dialog the user must close, instead of a toast. The dialog has a **Copy** button; `on_success.copy` (same placeholders, dialog only) sets what it copies, otherwise it copies the whole message. The form or table waits for the dialog to close before refreshing, closing or navigating.

```json
"on_success": {
  "message": "Key created: {result.raw_key}. Copy it now; it is not shown again.",
  "message_mode": "dialog",
  "copy": "{result.raw_key}",
  "refresh": "page"
}
```

`on_success.acknowledge` (dialog only) adds a tick box with that text, and the dialog cannot be closed until it is ticked. Use it for a value that cannot be shown again, for example `"acknowledge": "I have stored this key"`.

The filled message travels only in the action's response body. It is not put in a URL, browser storage or a log, so it is suitable for a secret shown once, such as a new API key.

Flat `action_sql`, `action_rest`, `on_success_forward`, and `on_success_modal_refresh` properties and top-level action lists are no longer supported. The runtime does not convert old page JSON. Historical versions must be updated before reactivation if they fail the current schema.

### Clear errors from SQL actions

For business rules, use PostgreSQL `RAISE EXCEPTION` with an operator-facing message inside the action SQL:

```sql
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM wms.product_uoms WHERE uom_code = :code) THEN
        RAISE EXCEPTION 'UOM % is used by an item and cannot be deleted.', :code;
    END IF;
    -- Perform the action after all dependency checks pass.
END $$;
```

The shared form/table action handler recognizes the default PostgreSQL `P0001` exception, rolls back the transaction, and returns HTTP 400 with `code: "action_validation_failed"` and the message in `error`. The UI displays that error and skips success messages, refreshes, navigation, and any follow-up request. Include every relevant dependency check; the UOM master checks both item UOM settings and item conversion records. Use bind parameters for values.

Check and exclusion constraints can carry their own message. Write it as the constraint's comment, and forms, tables, matrices and timelines show it when a save breaks that constraint. Without a comment they show a general message.

```sql
COMMENT ON CONSTRAINT labour_shifts_check ON wms.labour_shifts IS 'The end must be after the start';
```

A conditional `DELETE` or `UPDATE` that affects zero rows still executes successfully. If that means the requested action could not be completed, explicitly raise an exception. After a statement, `IF NOT FOUND THEN RAISE EXCEPTION ...; END IF;` can report a missing or no-longer-eligible record. Keep validation and changes in the same SQL action so a failure rolls back the entire SQL transaction. Configure `on_success.message` separately for actual success.

## Sorting a column of words

A column that shows a value as words, such as `Mon 04 Jan`, sorts alphabetically. Return the real value as another column and name it in `sort_by`:

```json
{
  "day_label": {"title": "Day", "sort_by": "day"},
  "day": {"title": "Day", "visible": false}
}
```

## Status and exception badges

Table columns can use `display_type: "status"` with an explicit `status_values` map:

```json
{
  "display_type": "status",
  "status_values": {
    "PROCESSING": {"label": "Processing", "severity": "info"},
    "COMPLETED": {"label": "Completed", "severity": "success"},
    "FAILED": {"label": "Failed", "severity": "danger"}
  }
}
```

In the table editor, select **Status badge** as the column display type, then add the exact data values, readable labels and severities. The five severities are `neutral`, `info`, `success`, `warning` and `danger`; each has a consistent color and icon alongside its text. Mapping is case-sensitive and uses the string representation of the underlying value (including `true` and `false` for booleans). Unmapped values show their original text with neutral styling; missing values show an em dash. Filtering, sorting, links and actions retain the original data values.

An individual mapping may set `icon_only: true` to show just its icon, retaining the label for screen readers and hover text. Success uses a plain tick in this mode. Badge typography inherits the surrounding table cell. The location-lock page uses compact ticks for allowed inbound/outbound movement and keeps blocked states labelled.

Publishing rejects malformed maps, blank labels and unsupported severities. Allocation queue, location lock status and outbound shipments include starter mappings in the catalog.

## Code fields

`type: "code"` is a monospace editor for SQL, JSON, Python or plain text. `language` is `sql`, `json`, `python` or `text` (default `text`); `rows` sets the visible lines (2 to 60, default 10). The value is a plain string: `autoPopulateColumn` fills it from `load_sql` and actions receive it like a text field. The form designer lists it as **Code**.

```json
{"type": "code", "name": "sql_query", "label": "SQL", "language": "sql", "rows": 14, "autoPopulateColumn": "sql_query"}
```

## Multi-selects

`select` (with `options`) and `model_select` (with `lookup_source`) accept `multiple: true`. The field shows a list of tick boxes and its value is an array of option values. Saved values that are not among the loaded options stay listed and ticked. `required` means at least one value.

- `load_sql` may return a Postgres array or a JSON array (as either a native or a text column).
- `sql` actions receive a Python list, which binds as a Postgres array: `WHERE role = ANY(:roles)` or `CAST(:roles AS text[])`.
- `request` actions send it as a JSON array.

```json
{"type": "model_select", "name": "roles", "label": "Roles", "lookup_source": "roles", "multiple": true, "autoPopulateColumn": "roles"}
```

## Table rows from a page operation

A table page may take its rows from a registered page operation instead of SQL:

```json
"elements": {
  "table": {
    "source": {"type": "operation", "operation": "lookups.preview"},
    "columns": {"id": {"title": "ID", "type": "integer"}, "name": {"title": "Name", "type": "text"}},
    "buttons": {}
  }
}
```

The operation (from `PAGE_OPERATIONS` in `page_operations.py` or an `OPERATIONS` dict in `Web/page_system/admin_operations/`) is called with the page's URL parameters, cast by `parameters`, and returns a list of row objects or `{"rows": [...]}`. Column filters, sorting and paging are applied in Python with the same meaning as for SQL (see `Web/page_system/table_rows.py`), and the data endpoint returns the same response, so the table and its saved views work unchanged. Set `sql` or `source`, not both; publishing rejects both. In the table editor, the SQL tab's **Rows from** setting switches between them.

## Password fields

`type: "password"` renders `<input type="password" autocomplete="new-password">` and validates like text (`required`, `minlength`, `pattern`). Its value is never filled: `load_sql` and `load_source` skip it, and publishing rejects `autoPopulateColumn` or `defaultValue` on it. It travels only in the action's request body. Publishing rejects mapping it into `request.query_mapping`, `request.path_mapping` or `on_success.navigate.params` (they end up in URLs), and using `{form.<password>}` in a message or confirm text. Action debug logs mask it. Send it to an endpoint that hashes it, through a `request` action's `json_mapping`.

```json
{"type": "password", "name": "password", "label": "New password", "minlength": 12, "help": "Leave blank to keep the current password."}
```

## Help text

Any form input (and an image preview) may set `help`, a short line shown under the field. The form designer edits it as **Help text**.

## Image previews

`{"type": "image", "label": "Logo", "source_field": "logo_url"}` shows the image whose URL is in another field (`source_field` must name one). It is read-only, not submitted, and needs no `name`. Only `http(s)` and relative URLs are shown; anything else (`javascript:`, `data:`, `//host`) shows "No image".

## File uploads

`{"type": "file", "name": "sheet", "label": "File", "accept": ".xlsx,.csv", "max_size_mb": 10}` sends the chosen file with the form as `{"name", "size", "content"}`, with `content` in base64. Pass it to an operation with a `form_field` input. An operation can answer with a file too: a result holding `"download": {"name", "type", "content"}` is saved by the browser.

## Label previews

`{"type": "label_preview", "label": "Label", "source_field": "zpl", "media_field": "label_media"}` draws the ZPL held in another field. It is read-only and not submitted. `media_field` is optional and names a field holding JSON with any of `width_mm`, `height_mm`, `dpmm`, `dpi` and `orientation`; missing values come from the ZPL's `^PW`/`^LL`, then a 100 × 150 mm label.

## Selected rows and reloads

When a table reloads the same view, after an action or on its `refresh` timer, selected rows stay selected if they are still there. Rows are matched on the `id` column, so select a unique `id`. Changing page, sort order or filter clears the selection.

## Form values from a page operation

Instead of `load_sql`, a form may load its values from a registered page operation (from `PAGE_OPERATIONS` or `Web/page_system/admin_operations/`), as a table's `source` does:

```json
"load_source": {"type": "operation", "operation": "lifecycle.config"}
```

It is called with the page's cast URL parameters and returns an object whose keys fill fields by `autoPopulateColumn`, exactly like a `load_sql` row. A `ValueError` from the operation is shown to the user (HTTP 400). Set `load_sql` or `load_source`, not both. In the form editor, the Load SQL tab's **Values from** setting switches between them.

## Link targets from values and app routes

Wherever a link target is set (a table column or button `link.link_page`, and a button's `on_success.navigate.page`) it may be:

- a page name: `"edit_label"`;
- an app route inside the GUI, starting with `#/`: `"#/admin/pages?type=label"`. Only the app's own hash routes are accepted (letters, digits, `_-./`, a plain query; no `//` or `..`), so `javascript:` and external URLs are refused when publishing and in the browser. App routes always open directly, never in a popover;
- a value, with the same source shapes as link parameters: `{"type": "table_column", "value": "page_name"}`. Links resolve `table_column` and `url_param` in the browser; `on_success.navigate.page` resolves `table_column`, `form_field`, `url_param` and `action_result` on the server after the action runs. The resolved value must be a page that exists or an app route.

```json
"link": {"link_page": {"type": "table_column", "value": "page_name"}, "parameters": {"id": {"type": "table_column", "value": "id"}}}
```

Mapped parameters are added to the target's query in all three cases. An empty `link_page` still means "no link". The link editor's **Target** setting picks a page, an app route, or a page named by a value.

## Confirm text with values

An action's `confirm` text takes the placeholders of `on_success.message`: `{row.column}` (the selected row), `{form.field}` and `{params.name}`. They are filled in the browser just before asking (`{result.x}` is empty, as nothing has run yet). Publishing checks them as it does messages.

```json
"action": {"type": "request", "selection": "single", "confirm": "Cancel print job {row.id} for {row.printer_name}?", "request": {"method": "POST", "url": "/api/printing/jobs/{id}/cancel", "path_mapping": {"id": {"type": "table_column", "value": "id"}}}}
```

## Table auto-refresh

`"refresh": 10` on `elements.table` reloads the rows every 10 seconds, the same name and approach as a dashboard's `refresh`. It is `0` (off, the default) or 5 to 86400 seconds. It pauses while the browser tab is hidden and refreshes once on return; a tick is skipped while a row request is still running, so requests never stack. Timed reloads keep the rows on screen without the loading overlay, and keep filters, sorting and paging. Previews and layout editing do not refresh. Set it in the table editor's General tab.

## Table search box

Every table has a download button. `"export": false` on `elements.table` removes it and refuses the request.

`"search_columns": ["code", "description"]` on `elements.table` adds one search box to the table toolbar. Typing (after a 300 ms pause) returns rows where any of those columns contains the text, case-insensitively, and goes back to page 1. It combines with the column filters. SQL tables apply `CAST(column AS TEXT) ILIKE` (wildcards in the term are escaped); operation sources apply the same match in Python. Names must be table columns. Choose the columns in the table editor's General tab. The term is sent as the `search` data parameter and is not kept in the URL.

## The current user in page SQL

Table SQL, form `load_sql` and action SQL (and their editor previews) can use `:current_user_id` and `:current_user_email`. The server sets them from the signed-in session, after every URL parameter, form value and row value, so none of those can replace them; publishing rejects page `parameters` with those names. Page operations are not given them.

```sql
SELECT id, name, (created_by = :current_user_id) AS is_mine FROM wms.saved_reports
```

Conditions (`visible_when`, `disabled_when`) compare form, row and parameter values with literals, so to depend on the current user, select a value with the bind and condition on it: a table row's `is_mine` column (`{"source": "row", "field": "is_mine", "op": "eq", "value": true}`), or a hidden form field filled by `load_sql`. The server re-checks button conditions with the same values.

## Page filters and dates

A page parameter with a `label` appears as a filter above a table, matrix, timeline or dashboard. Changing it reloads the page's data, and its value reaches the page SQL, buttons and links. A `date` parameter also gets previous and next day buttons.

```json
"parameters": {
  "day": {"type": "date", "label": "Day", "default": "today"},
  "team": {"type": "string", "label": "Team", "lookup_source": "planning_teams"}
}
```

`today`, `tomorrow`, `monday` (this week's) and `next_monday` work as the `default` of a date parameter and the `defaultValue` of a date or datetime field. SQL always receives the actual date.

## Timeline pages

A `timeline` page shows people or places down the side and time across, for a day or a week. The agreed column names, and the values that links, buttons and `move_action` can read, are listed at the top of `Web/page_system/timelines.py`. Items may be marked `locked` so they cannot be dragged. The URL holds the date and view, so Back, refresh and links keep the reader's place.

## Default table filters

There is no separate page setting. A **global saved view** marked default already applies its filters (and sorting and hidden columns) whenever the URL has no filters or view; a user's own default view takes precedence. Admins create it from the table's view menu. Saved views are stored per installation, not in the catalog.

## Validation

Browser and server run a shared set of expected input/output fixtures covering required values, length limits, patterns, finite decimal numbers, numeric boundaries, real calendar dates, and minimum/maximum date boundaries. `today` uses the submitting browser's IANA timezone on the server. Required means a value is present: `0` and checkbox `false` count as values; whitespace-only strings do not. Structural headings and alerts are not submitted inputs.

Publishing checks configuration shape, field/button uniqueness, constraints, grid bounds, action types, request settings, and form/URL parameter references in action mappings. Existing catalog checks additionally enforce page hashes, roles and supported composition references. These checks do not attempt to parse SQL or replace domain-service authorization, concurrency or business rules. Use SQL previews and workflow tests for those.

## September 2026 cleanup

The source catalog and stored development pages were migrated before removing adapters. A temporary export retained the original live configs; 113 stored pages changed and every saved config was read back for equality. Concurrent changes were checked before each save.

The audit also corrected dropdown option labels and empty homepage request mappings. The location menu's navigation-only buttons are now executable. The bulk-location page had no creation implementation; its inert submit control was replaced by an explanatory message and navigation to single-location creation.

## Conditional behavior

Fields and buttons support `visible_when` and `disabled_when`; form inputs also support `required_when`. Permanent `required` and `readOnly` settings still apply. `disabled_reason` supplies a short explanation on disabled buttons. Both editors provide a **Conditional behavior** section with value selectors, comparisons and nested All/Any/Not groups.

```json
{
  "type": "text",
  "name": "damage_reason",
  "label": "Damage reason",
  "visible_when": {"source": "form", "field": "damaged", "op": "eq", "value": true},
  "required_when": {"source": "form", "field": "damaged", "op": "eq", "value": true}
}
```

Each comparison names one source and a literal value. Forms use `form` (named inputs, including loaded hidden values) and `params` (URL parameters). Table buttons use `row` (exactly one selected row), `selection` with field `count`, and `params`. A row reference is missing when zero or multiple rows are selected; use selection-count comparisons for batch actions. Parameter conditions use the supplied URL values, not database lookups.

Operators are `eq`, `ne`, `in`, `not_in`, `gt`, `gte`, `lt`, `lte`, `empty` and `not_empty`. Equality is case-sensitive using scalar text, so a checkbox boolean matches `true` and an HTML input matches its numeric string. Numeric ordering accepts finite decimal numbers and numeric input strings; booleans are not numbers. Membership takes an array of literal values. Empty checks omit `value` and match null, missing or whitespace-only strings; zero and false are present. Other comparisons return false for missing/blank values. Use an explicit `not` group to invert an entire rule, including missing-value results.

Combine predicates as `{"all": [...]}`, `{"any": [...]}` or `{"not": {...}}`. Groups must be nonempty, nesting is limited to five levels, and publication validates references, operators, value types and a maximum of 100 nodes per element. There are no expressions, scripts, asynchronous lookups or cascading value assignments.

Hidden fields retain their values and remain in the action payload, but skip input validation while hidden. Disable makes inputs read-only; their values still validate and submit. Conditions always read the current values directly, avoiding a dependency-evaluation loop. Form validation and action availability are checked again by the existing server action handler. These are presentation and workflow conveniences: client-provided field and row values do not replace domain-service authorization, database state checks or transaction guards.

Starter configurations disable Apply Location Lock until a direction is selected, hide an empty current-lock reason, and disable shipment actions whose existing prerequisites cannot be met. Existing SQL/service validation remains authoritative.
