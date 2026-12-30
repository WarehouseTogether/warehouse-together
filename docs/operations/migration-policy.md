# Database migration policy

A migration changes the structure of the database when a new version needs it, such as adding a table or a column. The first part of this guide tells administrators what an upgrade does to their data. The second part gives the rules for developers.

## What happens in an upgrade

`./warehouse-together upgrade` runs the migrations for you. Do not run them by hand on a working system.

1. It builds the new version and checks the database, disk space and your changed pages. If a check fails here, the services keep running.
2. It stops the services and turns on maintenance mode.
3. It makes a backup and checks it.
4. It runs any migrations your database has not had yet, in order.
5. It updates the supplied pages, handset processes and settings.
6. It starts the new version. Maintenance mode ends when the health checks pass.

Nobody can use the system from step 2 to step 6. The time depends on your data and the changes, so try each upgrade on a copy first.

## Before you upgrade

1. Read the changelog for every version between yours and the new one. [Versions and compatibility](versioning.md) says what an upgrade may change.
2. Restore a recent backup to a separate test system. Upgrade that, and time it.
3. Test your main process there, with your own pages, labels and integrations.
4. Choose a quiet time. Finish or note open work, and stop integrations.
5. Check out the new version, then run:

   ```bash
   ./warehouse-together upgrade --dry-run
   ```

6. If it passes, run the upgrade as described in [deployment](deployment.md#upgrade).

## When your changes and ours conflict

The upgrade compares supplied pages and handset processes with your copies.

| Your copy | New version | Result |
| --- | --- | --- |
| Not changed | Changed | Updated |
| Changed | Not changed | Your copy is kept |
| Changed | Changed | The upgrade stops and lists the conflict |

A handset process that keeps your copy still gets any settings it lacks, with their default values. The values you saved do not change.

A dry run finds conflicts before anything is stopped or changed. To resolve them, compare both versions of each listed page or process, on the test system first. Then choose:

- **Keep yours.** Copy across any part of the new version that you want, then run the upgrade with `--keep-local-changes`:

  ```bash
  ./warehouse-together upgrade --dry-run --keep-local-changes
  ./warehouse-together upgrade --keep-local-changes
  ```

  This keeps your version of everything on the list. Later upgrades keep it too, and stop again only if the supplied version changes again. You do not get the fixes in the supplied version unless you copy them, so test those pages afterwards.
- **Take ours.** Make your copy the same as the new version. For a page, open **Version Control** in the page editor and choose **Set Live** on the last supplied version, or paste the new version's **JSON** into the page editor and publish it. Then run the normal upgrade. If the new version has another page type, use **Set Live**: the page cannot show the new JSON until the upgrade changes its type.

Do not force a sync, because that overwrites all your changed pages.

## Settings to check after an upgrade

Some supplied records are set back to their supplied values in every upgrade, even if you changed them:

| Record | What is set back |
| --- | --- |
| Supplied background jobs | Interval, settings, and whether the job is paused |
| Supplied allocation templates, allocation search rules and directed move rules | The rule, its steps and whether it is active |
| Supplied lookup sources | The query and limits |
| Supplied number sequences | The registered prefix, padding and other options |

Keep a list of your own values. To avoid the problem, create your own rule, template or lookup source with a new code instead of changing the supplied one. Check the supplied jobs in **Admin → Scheduler** before you reopen the warehouse. Records in **Admin → Global Settings → Parameters** are kept.

## If a migration fails

Maintenance mode stays on and the backup is kept. Do not start the old version on the changed database. Follow [rollback](backup-and-rollback.md#failed-upgrade-rollback), which restores the earlier version together with its backup.

## Rules for developers

Warehouse Together keeps exactly one Alembic head, in one line of changes. The project's checks confirm that there is one head and that `alembic check` finds no difference between the models and a freshly installed database.

- The name and docstring of each revision describe the business change. Do not use placeholder names, such as `your_message_here`.
- Never change a revision that has been released. Add a new one.
- A fresh installation creates the current tables directly and does not replay old migrations. If a migration adds something the models cannot create, such as a trigger or starting rows, add it to `Web/page_system/catalog/bootstrap.py` too. A test checks that this has been considered.

Prefer changes in stages:

1. Add nullable columns, new tables, or compatible indexes.
2. Release code that can read the old and new forms.
3. Fill in existing rows in small batches that can be watched, outside user requests.
4. Add constraints or remove the old structure in a later release, once it is proven.

For large tables, estimate the number of rows and the locks taken. Create indexes concurrently where PostgreSQL allows it, set a time limit and test with realistic data. A long backfill must be able to resume, and must not run inside one blocking migration.

Each pull request that adds a migration explains:

- what changes, and how old data is converted
- what happens if it stops halfway
- the expected time and locks
- how to recover from a backup

Write `downgrade()` when it is truly safe. Production rollback does not use it. It always uses the earlier version with a verified backup from before the upgrade.
