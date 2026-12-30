# Changelog

All notable changes are documented here. Versions follow Semantic Versioning.

The public releases start at 0.2.0. Earlier versions were private, and most were numbered afterwards, in December 2026, from the project's Git history. Their dates are when the work was saved.

## [Unreleased]

### Fixed

- Handset apps are installed with all their settings, including the choices for each one. Until now most settings were missing until you pressed **Refresh From Script**. Upgrading adds the missing settings to supplied apps and keeps the values you saved.
- **Location Count** showed settings that did nothing, including one that said counts correct stock when they only record differences. It now shows the settings it uses: `count_mode`, `work_mode` and `task_subtype`. The app works as before: it checks only, until you set `count_mode` to `COUNT`.
- Upgrading removes settings that a supplied app no longer uses. If you changed one, it is kept.

### Upgrading

- If you changed the settings of **Location Count**, the dry run lists it as a conflict. Run the upgrade with `--keep-local-changes` to keep your values. See [when your changes and ours conflict](docs/operations/migration-policy.md#when-your-changes-and-ours-conflict).

## [1.1.0] - 2026-12-28

Talk to your warehouse with AI agents, and shape Manage Wave and pages like it in the page editor.

### Added

- AI agents, a new page type: you talk to the page, and it finds and reads your other pages and prepares changes for you to approve. Page permissions decide who can use each one. Agents send the data they read to your AI provider.
- Headless WMS, a supplied agent that can use every page its user can. Only administrators see it until you change its permissions.
- Agents can ask each other for help. Every change still comes to you for approval.
- When an agent asks to make a change, you can allow it once, or always allow that kind of change for the rest of the chat.
- Agents can use the published API. For administrators, they can also run read-only SQL, look up the database structure and read the application's source. Each has its own page setting, and Headless WMS has them all.
- Agents can do the work of purpose-built screens, such as the packing bench, through the API operations those screens use. They look for one before saying something cannot be done.
- Agent chats are saved for the person who had them, and administrators can see what each agent did on the Agent Conversations page. Both are kept for 30 days; change it with the global setting `agent_log_days`.
- Each AI page designer run has a token limit, shown in the panel. The default is 1,000,000; change it with the global setting `ai_run_token_limit`. Older lookups are shortened as a run goes on.
- Record pages, a new page type: one thing, such as a wave or an order, with its facts, progress, buttons and lists on one page. You set it up like any other page. See [record pages](docs/components/gui/page-configuration.md#record-pages).
- Tables can offer **Select all** for every row that matches the search and filters, up to 5,000, with `select_all`.

### Changed

- Manage Wave is now a record page that you can change in the page editor. It shows the wave's progress, orders and lines, updates by itself while the wave is being worked on, and says why a button cannot be used yet. Add Orders is an ordinary list with search and filters. Everyone who could use Manage Wave can use its lists and pop-ups.
- Manage Wave no longer allocates, clusters or releases from the browser. If you had set that on the page, tick the steps on the wave profile instead.
- Orders can be added to a wave until clustering starts, not only before allocation.
- Create Wave opens the new wave, ready for its orders.
- Pressing a wave button again after a lost connection no longer repeats the work.
- The AI model list offers GPT-6 Luna, which uses your OpenAI key. Gemini 3.8 Flash has been removed.
- AI provider keys are encrypted in the database and are not shown again after you save them. Upgrading encrypts existing keys. We recommend replacing them, because older backups hold them as ordinary text.
- The AI page designer tells the provider whether form fields are filled or empty, not what they contain, and its SQL checks no longer pass on database messages that can include record values.

### Deprecated

- The page type `wave_order_selection`, the earlier Manage Wave screen. Pages that use it keep working in 1.x. Use a record page instead.

### Fixed

- Cancelling a wave left its reserved stock reserved and its orders unable to join another wave. The cancelled wave could also show as Complete.
- Adding or removing more than 500 orders at once on Manage Wave failed.
- Finding orders for a wave took up to a minute on large databases.
- Orders taken off a wave stayed in its order and line lists.
- A form in a pop-up stayed open on top of the page it had just opened.
- **Return To Queue**, **Cancel Count** and **Take Off Hold** did not work, because the selected row did not reach the request.
- Signing in could fail with "CSRF token missing or invalid" when the browser still held a session that had ended.
- The AI page designer stopped with INVALID_JSON when an OpenAI model's reply held working notes or more than one answer.

### Upgrading

- If you changed Manage Wave, Waves, Wave Orders, Wave Lines or Create Wave, the dry run lists it. See [when your changes and ours conflict](docs/operations/migration-policy.md#when-your-changes-and-ours-conflict). If you keep your own Wave Orders page, the new Manage Wave shows it without the buttons to add and remove orders.
- Apply migrations `20261225_120001` and `20261227_120001` before restarting the web server. `./warehouse-together upgrade` does this for you.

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

## [0.1.3] - 2026-11-15

Follow single units by serial number.

### Added

- Serial number tracking, with serials scanned as stock is received and picked.
- Orders that could not be allocated are tried again.

### Fixed

- Faults in stock counts, stock adjustments and stock moves.

## [0.1.2] - 2026-10-17

Check stock on arrival, build products, and load in the right order.

### Added

- Inspections, with their own setup pages and a handset screen.
- Stock conditions, which say whether stock can be used.
- Kitting and manufacturing: product recipes and production orders.
- Journeys, and a handset screen that directs the loading of a vehicle.
- Stock Enquiry, Inbound Arrival, Print Label and Close Purchase Order on the handset.
- Agreed formats for connecting other systems.

### Changed

- The built-in permission groups were combined into a smaller set.

## [0.1.1] - 2026-08-26

Handle returns, and keep tasks and stock in step.

### Added

- Returns: create, receive and close them, and look back at past returns.
- Suspense Workbench, for stock that needs a decision.
- Workbench pages, which keep the actions for one job together.

### Changed

- Wave names must be unique.
- An order line can be split into quantities, and each quantity followed separately.

### Fixed

- The same stock could be allocated twice, or a task finished without all its work.

## [0.1.0] - 2026-07-19

### Added

- Supported single-server Docker Compose deployment for PostgreSQL, Web, Scheduler, and Handset.
- One `warehouse-together` lifecycle command for install, upgrade, backup, restore, status, and health checks.
- Upgrade locking, maintenance mode, catalog conflict previews, verified backups, and deployment history.
- Reproducible frontend build and CI release checks.

## [0.0.15] - 2026-05-13

Ship orders, and trace where stock came from.

### Added

- Outbound shipments: create one, add containers and ship it from the handset.
- Carrier accounts and services.
- A schedule of delivery slots for goods in.
- Clients and stock owners, so one warehouse can hold stock for several businesses.
- Units of measure, such as each and case.
- Stock traceability from receipt to shipment.
- Bulk Picking, stock adjustments and location counts on the handset, with reason codes.
- Location locks.

## [0.0.14] - 2026-03-08

Suggest where stock should go, and print labels.

### Added

- Directed putaway: rules suggest a location for each pallet.
- Allocation search rules, which choose where stock is picked from.
- Label and report designers.
- Label printing in ZPL, the language most label printers use.
- Inventory transaction log, which records every change to stock.

## [0.0.13] - 2026-02-16

Group picking work, and pack orders at a bench.

### Added

- Clustering, which groups the orders in a wave into pick tasks.
- Container Picking, trolley picking and Move Loose Stock on the handset.
- Packing bench.
- The first user guide, which can be read inside the application.

### Removed

- The first AI assistant.

## [0.0.12] - 2025-09-28

A new web interface.

### Added

- Web interface rebuilt in React, with new tables, forms and page editors.
- A handset that runs in the browser.
- Wave profiles, an allocation queue and API keys.
- User settings, including the page to open first.

## [0.0.11] - 2025-05-17

Run jobs automatically.

### Added

- Scheduler, with jobs that allocate orders, create pick tasks and create replenishments.
- The first dashboards.

## [0.0.10] - 2025-04-30

Pick orders on the handset.

### Added

- Picking an order into a container.
- Receiving a purchase order on the handset.
- A new form editor.
- Automations, which run when something changes.
- Tools that copy settings from one installation to another.
- An install script.

## [0.0.9] - 2024-12-23

Find things faster, and control how stock is allocated.

### Added

- Table filters.
- Allocation templates.

### Fixed

- Receiving a delivery now updates the right purchase order line.

## [0.0.8] - 2024-07-28

Move stock around the warehouse.

### Added

- Pallet moves and bin-to-bin moves on the handset.
- Replenishment of pick locations.
- Areas and zones.
- Purchase orders.

## [0.0.7] - 2024-01-07

Edit pages in the browser.

### Added

- Pages are kept in the database and changed with an editor.
- Inbound shipments, with receiving by delivery on the handset.
- User and role management.

## [0.0.6] - 2023-11-05

Work with large amounts of data.

### Added

- Tables that load rows as they are needed.
- APIs for orders, products and allocation.
- Sample data.

## [0.0.5] - 2023-09-26

The web application, rebuilt on Flask.

### Added

- Pages built from configuration files, with buttons and actions.
- Pages for stock, items, orders and waves.
- Sign-in.
- A handset session continues after the connection is lost.

## [0.0.4] - 2023-04-24

The first handset.

### Added

- Handset server.
- Blind receiving, which records a delivery without a purchase order.
- Stock moves and stock counts.

## [0.0.3] - 2022-08-28

A fresh start as a warehouse management system. Today's version grew from this one.

### Added

- The first records of products and locations.
- An API to create a product, read one and list them all.

## [0.0.2] - 2021-08-29

Teams share their work. This was the last version of the Django application.

### Added

- Task lists for teams.
- Administrators choose which depots each person can use.

### Changed

- Sign-in was rebuilt to be more reliable.

## [0.0.1] - 2020-11-01

The first commit: a web application written in Django. None of its code is used today.

### Added

- Accounts for organisations, with depots and teams.
- Docker setup.
