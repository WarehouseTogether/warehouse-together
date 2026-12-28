# Page Catalog

This directory is the source-controlled catalog for database-backed Warehouse
Together pages. It keeps installable UI content close to the sync code so new
pages can be added without creating a new API or hand-writing page seed
migrations.

## Commands

Run commands from the repository root:

```bash
python -m Web.page_system.catalog diff
python -m Web.page_system.catalog sync --apply
python -m Web.page_system.catalog validate
python -m Web.page_system.catalog export-all --catalog-version 2026.05.29
python -m Web.page_system.catalog bootstrap-fresh-db
python -m pytest tests/web/page_system/catalog/test_core.py
```

`sync --apply` writes to `engine.page_folders`, `engine.pages`,
`engine.page_versions`, `engine.page_permissions`, and the catalog tracking
table `engine.page_catalog_state`.

`validate` rejects missing or unreferenced page files, test-named production
entries, inactive pages, unsupported page types, and empty, malformed,
duplicated, or unsupported persona-role assignments. Sync runs this validation
automatically.

## Built-in permission groups

Fresh installations use five groups, shown with readable labels in the UI:

| Stored name | Label | Access |
| --- | --- | --- |
| `admin` | Admin | All access, including users, permissions, system setup and SQL authoring |
| `superuser` | Superuser | Warehouse operations, stock control and warehouse setup |
| `shift_manager` | Shift Manager | Runs the shift: orders, waves, returns, Planning, work control, stock control and daily work, but no warehouse setup |
| `operative` | Operative | Receive, put away, move, replenish, pick, pack and ship |
| `stock_control` | Stock Control | Daily work plus counts, adjustments, locks and QC |

Page assignments list each permitted group explicitly; Admin retains its
implicit access. Core user-management and SQL-authoring pages always require
Admin, even if a custom page permission was previously granted.

Migration `20261004_120001` merges the old built-in memberships and permission
links into these groups. Receiver, picker, packer, replenisher, shipper, User
and Receiving memberships become Operative; inventory_controller becomes
Stock Control; supervisor and configurator become Superuser. Custom groups
and their grants remain, and catalog sync preserves those custom grants.
Built-in names cannot be renamed or deleted. The upgrade does not assign a
group to previously roleless accounts. Restore the pre-upgrade database backup
to recover the original split memberships if rolling back this data migration.

Migration `20261223_120001` adds Shift Manager. Nobody is moved into it: an
administrator adds people under Users.

## Responsive form layouts

Forms keep the legacy single-flow layout unless they opt into a responsive
grid. The page-level `form_layout` chooses tablet and wide-screen columns,
spacing, and label position. Each `form_structure` element can then override its
width or starting column at either breakpoint. Phones always collapse to one
column, and headers, alerts, and buttons use a full row by default.

```json
{
  "form_layout": {
    "mode": "grid",
    "columns": {"md": 2, "xl": 4},
    "gap": "normal",
    "label_position": "top"
  },
  "form_structure": [
    {
      "type": "text",
      "name": "product_id",
      "layout": {
        "md": {"span": 2},
        "xl": {"span": 2, "start": 2}
      }
    }
  ]
}
```

Column counts are clamped to 1–6. Element `span` accepts a column count or
`"full"`; `start` accepts a column number or `"auto"`. Missing or invalid grid
configuration falls back to the legacy form layout. These controls are also
available in the form builder, whose preview uses the same layout resolver as
the runtime.

## Composite workbench pages

The `workbench` page type composes an existing form page and an existing table
page without adding a new data or action API. Its JSON owns layout, section
labels, parameter mapping, and a fail-closed parent-validation rule. The two
child pages remain the source of truth for permissions, form actions,
validation, SQL, and table data.

```json
{
  "type": "workbench",
  "parameters": {"parent_id": {"type": "string", "required": true}},
  "workbench": {
    "layout": {
      "desktop": "rows",
      "form_width": "medium",
      "section_style": "flat",
      "form_content_width": "full",
      "show_section_headers": true
    },
    "validation": {
      "source": "form_load",
      "child": "form",
      "field": "txt_parent_id",
      "matches_parent_parameter": "parent_id",
      "message": "The parent record is unavailable."
    },
    "form": {
      "page": "existing_form_page",
      "title": "Add an Item",
      "parameters": {"record_id": {"type": "url_param", "value": "parent_id"}}
    },
    "table": {
      "page": "existing_table_page",
      "title": "Items Already Added",
      "parameters": {"Parent_ID": {"type": "url_param", "value": "parent_id"}},
      "show_actions": false
    }
  }
}
```

`rows` places the form above the table, while `columns` places them side by side
on wide screens. The legacy values `stack` and `split` remain supported as
aliases. `section_style` can retain bordered outer `card` sections or use `flat`
section headings around the child surfaces; `form_content_width` can keep the
form `contained` or allow it to fill the section. Set `show_section_headers` to
`false` for dense workflows where the embedded form and table are already
self-explanatory. Compact screens always stack the form before the table. On a successful form
action, the workbench reloads a blank/prefilled form and refreshes the child
table in place. Validation or action errors remain in the form and do not
refresh either child. Before mounting either child, the workbench uses the
existing form `load_sql` contract to confirm that the configured field matches
the parent parameter. A missing, inaccessible, or ineligible parent fails
closed. Supported mapping types are `url_param` and `literal`.

## Table column display types

Table columns keep their SQL `type` for filtering and can independently opt into
a user-facing `display_type`. Existing columns without a display type continue
to show their raw value.

```json
{
  "allocation_percentage": {
    "title": "Allocation %",
    "type": "numeric",
    "display_type": "percentage",
    "decimal_places": 1,
    "show_progress_bar": true,
    "visible": true
  },
  "updated_at": {
    "title": "Updated",
    "type": "timestamp",
    "display_type": "datetime",
    "date_style": "medium",
    "time_style": "short",
    "visible": true
  }
}
```

Supported display types are `text`, `number`, `percentage`, `date`, and
`datetime`. Number and percentage columns can set `decimal_places` from 0 to 6.
Percentage columns show a 0–100 progress bar unless `show_progress_bar` is
false. Date styles use the viewer's locale and accept `short`, `medium`, `long`,
or `full`; datetime time styles accept `short`, `medium`, or `long`. These
settings are also available from the page editor's Columns tab.

## Base page personas

Catalog roles are deliberately limited to eight named, non-admin personas.
Every active catalog page has at least one of them. A non-admin user needs an
intersection between their roles and the page's roles. The application role
`admin` remains special: administrators retain implicit access to every page,
so `admin` is intentionally never copied into catalog page metadata.

| Persona | Responsibility and least-privilege boundary |
| --- | --- |
| `receiver` | Schedule inbound work, receive against shipments and purchase orders, inspect receiving item details, and complete putaway. |
| `inventory_controller` | Maintain item and stock accuracy, inventory views, location locks, counts, domain-owned locations, allocations, and replenishment controls. |
| `replenisher` | Monitor and reprioritise open replenishment work and use the location-level inventory lookup needed to execute it. |
| `picker` | View the picking task queue. Wave creation, allocation, and global task reprioritisation remain supervisor work. |
| `packer` | Use the three packing views: inbound containers, packing bench, and outbound containers. |
| `shipper` | Create, edit, inspect, and ship outbound shipments. Carrier-account configuration is excluded. |
| `supervisor` | Oversee cross-functional warehouse operations and maintain operational configuration. User administration is excluded from this non-admin role. |
| `configurator` | Maintain site/master data and configuration, including user-group/home-page data, without receiving access to day-to-day order, pack, or ship execution. |
| Administrator (`admin`) | Implicit access to every catalog page plus separately protected administration surfaces. This role is not a catalog assignment. |

The manifest is the page-level source of truth. Its area-level policy is:

| Catalog area | Assigned personas |
| --- | --- |
| Items | `configurator`, `inventory_controller`, `supervisor`; read-only item detail pages also include `receiver` |
| Goods In Diary and Receiving | `receiver`, `supervisor` |
| Putaway | `inventory_controller`, `receiver`, `supervisor` |
| Replenishment | Setup pages: `configurator`, `inventory_controller`, `supervisor`; task queue: `inventory_controller`, `replenisher`, `supervisor` |
| Orders | `supervisor` |
| Waves | Operational wave journey: `supervisor`; profile setup: `configurator`, `supervisor` |
| Allocation | Operational investigation/queue pages: `inventory_controller`, `supervisor`; template setup: `configurator`, `supervisor` |
| Picking | `picker`, `supervisor` |
| Pack | `packer`, `supervisor` |
| Load & Ship | `shipper`, `supervisor` |
| Shipping overview | `shipper`, `supervisor`; links the outbound shipment workspace and the shipping handset journey |
| Inventory | `inventory_controller`, `supervisor`; location lookup also includes `replenisher` |
| Containers | `configurator`, `inventory_controller`, `supervisor` |
| Location Locks and Counts | `inventory_controller`, `supervisor` |
| Move Tasks | `inventory_controller`, `supervisor`; the open-replenishment and priority journey also includes `replenisher` |
| Equipment | `configurator`, `supervisor` |
| Users | `configurator` (with implicit administrator access unchanged) |
| Locations | `configurator`, `inventory_controller`, `supervisor` |
| Reason Codes, Carriers, and Business Entities | `configurator`, `supervisor` |

Hidden forms and detail pages carry the same personas as the parent journey
that opens them. This prevents a permitted list or process page from leading to
a permission-denied form halfway through its intended workflow.

## Conflict Model

The first successful sync records the applied config hash for each managed page.
Later syncs compare that hash with the current live page version. If a managed
page was edited locally and the catalog also changed, sync reports a conflict
instead of overwriting the local edit. Use `--force` only when the catalog should
replace the local live version.

To upgrade past a conflict, keep the local page or take the supplied one, as
described in `docs/operations/migration-policy.md`. A kept page also keeps its
page type, permissions and menu place.

To have both, before upgrading:

1. Create a page of the same type with a new name and paste the local
   configuration into its **JSON** tab.
2. On the original page, open **Version Control** and choose **Set Live** on the
   supplied version.
3. Run the upgrade.
4. Move the local changes onto the new version, or link to the copy instead.

## Access to new pages

`access_like` on a manifest entry names an existing page. When the catalog first
creates the new page, permission groups made by the site that can open the
existing page can open the new one too. Later syncs leave those groups alone.
Use it when a supplied page is split, or opens a new pop-up.

## Production installation flow

`./warehouse-together install` runs the lifecycle container, creates or upgrades
the database schema, and then synchronises this catalog together with the
handset-process and engine-setup catalogs. The Compose lifecycle is the only
supported production installation path.

## Page release workflow

1. Add or edit pages through the existing page manager.
2. Review the page in the application.
3. Export the catalog from the repository root:

   ```bash
   python -m Web.page_system.catalog export-all --catalog-version YYYY.MM.DD
   ```

4. Review the generated JSON and manifest diff.
5. Run `python -m Web.page_system.catalog diff` against the intended database.
6. Commit the manifest and page files with any schema or application changes
   required by those pages.
