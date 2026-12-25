# Changelog

All notable changes are documented here. Versions follow Semantic Versioning.

## [Unreleased]

### Fixed

- Upgrades no longer report handset processes as changed by you when only our own setup had changed them. A conflict now means that you changed the process or one of its supplied menu entries. This also corrects installs of 0.2.0 to 1.0.0.
- Giving your own group access to a handset process no longer makes a later upgrade report a conflict. The access is kept.
- A new handset process that comes with its own menu entry can no longer stop an upgrade partway through.

### Changed

- If you have not changed a handset process, an upgrade now also gives it the new default values of its settings. Before, it kept the old values and could report a conflict in the next release.

## [1.0.0] - 2026-12-25

The first stable release. From now on, [versions and compatibility](docs/operations/versioning.md) says what stays the same between releases.

### Added

- Wave profiles can allocate, cluster and release their waves automatically. Each step has its own tick box, and all are off until you tick them.
- Full Pallet Picking on the handset: take whole pallets from reserve straight to a marshalling lane.
- Clustering by order can give each full pallet its own pick task, and can set a task subtype.
- Each wave strategy can use its own allocation template, with the global setting `wave_allocation_templates`.
- Bulk Picking has a `screen_title` setting, so it can be installed again under another name, such as Store Picking.
- Delete a unit of measure from an item.
- `./warehouse-together upgrade --keep-local-changes` keeps your version of any page or handset process that both you and the new release changed. Until now the upgrade stopped there, and the only way on was to overwrite your changes.
- 25 new guides, including staff planning, administration, an API quick start, writing a handset process, a rollout plan, acceptance tests and a go-live checklist. The existing guides have more detail and worked examples.
- A compatibility promise for the API, commands, settings, custom pages and upgrades.

### Changed

- The built-in clustering jobs look for work every 5 seconds instead of every minute, and one wave that cannot be clustered no longer holds up the other bulk waves. Jobs you added yourself keep their own interval.
- The release package includes the README and all the guides.
- Every change is now tested by upgrading the previous release with sample data.
- Clearer page titles and column names, and browser tabs that show the page and Warehouse Together.
- Page descriptions are hidden until you turn them on in the account menu.
- The Outbound and Stock dashboards no longer have a client dropdown.
- The demo warehouse has order profiles for eCom Singles, eCom Multi Line, Store Picks and Transfer Orders, and the Order Flow page shows them. Their waves run from allocation to release automatically.

### Fixed

- The Allocation Queue Manager job used the replenishment template on a new install, so it could allocate eCom orders from reserve. It now allocates the same way as the Queue Allocation button. Upgrading corrects existing installs.
- Database errors showed SQL and its values to people who are not administrators. They now see a plain message, and the detail goes to the server log.
- A link to the API description page could make it load another site's description.
- Filtering Locations by zone failed.
- Order Flow cut off part of the diagram.
- Planning: deleting a skill failed on new installations.
- The backup made before an upgrade was named after the new release. It now carries the name of the release that can restore it.

### Upgrading

- Many supplied pages have new titles and column names. If you changed one of them, the dry run lists it. See [when your changes and ours conflict](docs/operations/migration-policy.md#when-your-changes-and-ours-conflict).
- Apply migration `20261224_120001` before restarting the web server. `./warehouse-together upgrade` does this for you.
- If you turn on store or full pallet pick tasks and have saved `excluded_task_subtype` on Container Picking, add `STORE_PICK,FULL_PALLET` to it.

## [0.3.1] - 2026-12-25

### Changed

- Public demo: the tour now explains the menu, the search bar, filters, the receiving worksheet, the desktop and the handset, and Putaway Rules. It follows one purchase order from the list to the rack.
- Public demo: on a small screen, the welcome page and the guide panel recommend a desktop instead of offering to email a link.

### Fixed

- Public demo: the tour stopped if an earlier visitor had closed or used up its purchase order. Each visitor now gets their own, and the order in the getting started guide is made ready again for every new visit.
- Public demo: on a small screen, the text of **Open the demo** vanished under the pointer.
- **Purchase Order Lines** showed the placeholder "heading text" above the table.

## [0.3.0] - 2026-12-24

### Added

- Public demo: the welcome page and a panel inside the demo point first-time visitors to the getting started guide, and recommend a computer to anyone on a small screen.
- Public demo: a click-by-click tour. It dims the screen and points at each button while the visitor opens an order, receives a delivery on the handset, puts it away and finds both movements in the stock history.

### Fixed

- Public demo: receiving stopped at **Print New Container Label** because the sample warehouse had no printer. It now has `PRINTER-1`.
- Public demo: once one visitor had received a purchase order, nobody else could. `PO-10490` now has enough for about 200 visitors a day.

## [0.2.1] - 2026-12-23

### Fixed

- Upgrading from one release package to another could leave old files in the Docker image, because every file had the same date.
- After being signed out, dashboards crashed and a save could look as if it had worked. Pages now say that you have been signed out.

## [0.2.0] - 2026-12-23

### Added

- Import and export: check and load Excel or CSV files of items, barcodes, pack sizes, locations, suppliers, orders, purchase orders and stock, with layouts users set up themselves. Download any table page as Excel or CSV.
- Orders hold a delivery address, contact, customer reference, instructions and carrier service. Delivery notes print from the order and the packing bench.
- Put orders on hold, and cancel them after release as long as nothing has been picked.
- Open Work page to give work to someone, return it to the queue and change its priority.
- Request and cancel counts from the Count Task Queue.
- Shift Manager permission group.
- A setup list on the start screen of a new system, for administrators: locations, items, email and users.
- Email page under Admin → Global Settings: set up the mail server used for password reset links, and send a test. The mail password is stored encrypted.
- `file` form fields, and page operations that answer with a file.
- Public demo server: sample warehouse data, entry without a password, automatic HTTPS and a nightly reset. See `docs/operations/demo-server.md`.
- Release pipeline: pushing a version tag runs every check, publishes the package and updates the demo server.

### Changed

- First sign-in: a person given a temporary password goes straight to choosing their own, without typing the temporary one again. New users and password resets ask for this unless it is turned off.
- The API description now needs sign-in.
- Password reset links work for 2 hours, requests are limited, and the answer no longer shows whether an address has an account.
- User and permission group pages now sit together under Configuration → Users. The older pages they replaced are hidden from the menu but still open from existing links.

### Removed

- Unused stock photos, logos, styles, page code, and Python and JavaScript packages.
- The unfinished getting-started page and a debug page that showed the signed-in user's settings.
- Two hidden staff planning pages, replaced by the Planning pages.

### Fixed

- The Docker image could not be built, because a package needed on Linux was missing from the locked list.
- The scheduler could not start in Docker, because its port check needed a tool the image does not have.
- Finishing a production order was refused by the database on systems that had been upgraded.
- New installations were missing shift patterns, time recording, stock reason codes, standard import layouts and some database defaults.
- The release package left out the planning migration files, so a new installation from it stopped part way.
- A temporary password could be "changed" to itself, and Enter did not save a new password.
- Signing in failed when the email address was typed with capital letters.
- "Forgot password?" on the sign-in screen did nothing, and asking for a reset link failed because no mail server could be set up.
- The packing bench's packing slip setting only showed a message. It now prints a delivery note.
- The virtual handset was wider than a phone screen, which cut off its close button.

### Upgrading

- Apply migrations `20261223_120001`, `20261223_130001` and `20261223_140001` before restarting the web server, and install the new `openpyxl` requirement.

## [0.1.0] - 2026-07-19

### Added

- Supported single-server Docker Compose deployment for PostgreSQL, Web, Scheduler, and Handset.
- One `warehouse-together` lifecycle command for install, upgrade, backup, restore, status, and health checks.
- Upgrade locking, maintenance mode, catalog conflict previews, verified backups, and deployment history.
- Reproducible frontend build and CI release checks.

