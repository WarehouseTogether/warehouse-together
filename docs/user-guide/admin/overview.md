# Administration overview

Administrators look after access, pages, devices and background work. Most of it is in the **Admin** folder of the menu, which only people in the **Admin** permission group can see. Users and permission groups are under **Configuration → Users**, and are also for administrators only.

Warehouse records such as items, locations and carriers are not administration. Superusers maintain those; see [products, locations and containers](../master-data.md).

## Find the right guide

| You want to | Guide |
| --- | --- |
| Add people, reset passwords and decide what each person can open | [Users and roles](users-and-roles.md) |
| Arrange the menu, change a page, or go back to an earlier version | [Pages](pages.md) |
| Connect a printer, change a label or find a failed print | [Labels and printers](labels-and-printers.md) |
| Change what runs in the background and how often | [Scheduled jobs](scheduled-jobs.md) |
| Choose what operators see on the handset menu | [Handset processes](handset-processes.md) |
| See whether the system is healthy, or trace what happened | [Monitoring](monitoring.md) |

## What is in the Admin menu

| Menu | What it is for |
| --- | --- |
| **Page Manager** | Folders, pages, page status and page versions. |
| **Data Automations** | SQL that runs when a database record changes. |
| **Handset Apps** | The buttons on the handset menu, their settings and who sees them. |
| **Handheld Sessions** | Who is using a handset now, and help with a stuck one. |
| **Operations** | Service status, overdue work, stock checks, job history and stock trace. |
| **Scheduler** | Background jobs. |
| **Logs** | Technical messages from each service. |
| **Integration** | API keys and the two API reference pages. |
| **Global Settings** | Parameters, branding, email, sequences, lookups, search and status rules. |
| **Printing** | Printers, print queue, label pages and document pages. |
| **Selection Rules** | How stock is chosen for orders, and where directed moves go. |

## Page Manager

**Admin → Page Manager** organises pages into folders, shows or hides them, turns them on and off, and keeps every saved version. Permissions are not set here. They are on the **Permissions** tab of the page's own editor. See [pages](pages.md).

## Labels & Printing

Add printers under **Admin → Printing → Printers** and follow jobs in **Print Queue**. Label designs are pages, changed in the label page's editor. See [labels and printers](labels-and-printers.md).

## Scheduler & Automations

**Scheduler** runs allocation, clustering and replenishment at a set interval. **Data Automations** runs SQL straight away when a chosen table changes. See [scheduled jobs](scheduled-jobs.md).

## Handset Processes

**Handset Apps** decides which processes operators can start. You can view the screens of a process and change their wording. There is no visual tool for building a new process; those are written in Python. See [handset processes](handset-processes.md).

## Integration & Settings

### API keys

**Admin → Integration → API Keys** creates the keys that other systems use.

1. Press **New** and enter a **Key Name** of at least three characters.
2. Tick the **Capabilities** the other system needs. If you tick none, the key has full access.
3. Enter **Client IDs** or **Owner IDs** to limit what the key can read. A key limited this way can only use the reads that support the limit.
4. Set an **Expiry** if the key should stop working on a date.
5. Copy the key when it is shown. It is not shown again.

**Deactivate** stops a key and can be undone with **Activate**. **Delete** removes it. Use one key for each system, so that you can stop one without affecting the others. **API Schema (WMS)** and **API Schema (Engine)** list the available requests. The [integration API guide](../../components/integration-api.md) explains how to use them.

### Global settings

| Page | What you can change | Take care |
| --- | --- | --- |
| **Parameters** | Named values used by the application. **Add Setting**, **Edit** and **Delete**. | Change a value only when you know what reads it. |
| **Branding** | The logo address, with a preview. | |
| **Email** | The mail server, used for password resets. | See [users and roles](users-and-roles.md#set-up-email). |
| **Sequences** | The counters behind generated numbers. | **Set Value** and **Restart** can cause duplicate numbers. **Test Next** uses up a number. |
| **Lookup Sources** | The lists behind choice fields on forms. | |
| **Search Sources** | The records found by **Smart Search** in the sidebar. | |
| **Lifecycle** | The rules that decide order and wave statuses. | Press **Validate** before **Save**. A wrong rule affects every order. |

### Selection rules

**Allocation Templates** and **Allocation Search Rules** decide which stock is reserved for orders; see [waves and allocation](../../warehouse-processes/outbound/waves-and-allocation.md). **Directed Move Rules** decide where the handset sends goods; see [directed putaway](../../warehouse-processes/putaway/directed-putaway.md).

## Operational setup and handover

Follow [warehouse setup](../warehouse-setup.md) for the configuration order and opening stock. Agree [integration handoffs](../integrations.md) and [supervisor exception procedures](../../warehouse-processes/exceptions.md) before the site starts routine work.

## After an upgrade

An upgrade keeps your users, pages you have changed, handset apps you have changed and global settings. It puts some supplied configuration back to its supplied values:

- the interval, paused state and settings of the [scheduled jobs that come with the system](scheduled-jobs.md#upgrades-reset-the-supplied-jobs);
- supplied lookup sources;
- supplied allocation templates, search rules and directed move rules.

Keep a note of changes you make to these. Better still, make your own copy under a new name and use that. If you changed a page and the upgrade also changes it, the upgrade stops so that someone can review both versions.

## Inspection Profiles

Use **Configuration → Inspections** for questions, inspection types, their default profiles and product overrides. Superusers can open these pages too. See [inspections](../../warehouse-processes/inspections.md) for how they are used.
