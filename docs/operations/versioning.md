# Versions and compatibility

This guide is for administrators who plan upgrades and for people who connect other systems. It says what stays the same between versions, and what can change.

## Version numbers

From 1.0.0, Warehouse Together uses [semantic versioning](https://semver.org). A version has three numbers, such as 1.4.2.

| Part | Example | What it means |
| --- | --- | --- |
| Major | 1.4.2 to 2.0.0 | Something in the stable list below may stop working. The changelog says what to change. |
| Minor | 1.4.2 to 1.5.0 | New features and fixes. The stable list keeps working. |
| Patch | 1.4.2 to 1.4.3 | Fixes only. |

Versions before 1.0 did not make these promises. Every version is described in the [changelog](https://github.com/WarehouseTogether/warehouse-together/blob/main/CHANGELOG.md).

## What stays stable in 1.x

| Area | What you can rely on |
| --- | --- |
| HTTP API | The routes, fields and status codes described in the [API conventions](../components/api-conventions.md), the [integration API](../components/integration-api.md) and the guides they link to, and the other routes on **Admin → Integration → API Schema (WMS)**. |
| Commands | The `./warehouse-together` commands and options in these guides, such as `install`, `upgrade`, `backup`, `restore`, `status`, `health` and `doctor`. |
| `.env` settings | The names and meanings of the settings in `.env.example`. A new setting has a default or is optional. |
| Custom pages | The [page format](../components/gui/page-configuration.md). An upgrade does not overwrite a page you changed. If the supplied page changed too, [you choose](migration-policy.md#when-your-changes-and-ours-conflict). |
| Handset process settings | The names and meanings of the settings of supplied processes, and the values you saved. |
| Upgrades | You can go straight to any 1.x version from any earlier public release, from 0.2.0 onwards. |

New API fields, routes, event types and status values can appear in a minor version. Write your integration so that it ignores what it does not know.

A security or data fix may need a change to something in this list. The changelog will say so clearly.

## What can change in any version

- **Python code.** This includes the modules inside the application, and the helpers that your own handset processes or scheduled jobs import. Test your scripts on a copy before each upgrade.
- **Database tables that you query directly.** This includes SQL in your own pages, wave profiles, allocation rules and data automations. An upgrade keeps your SQL, but a table or column that it reads can change. Use the API to connect other systems.
- **Endpoints that are not documented**, and everything on **API Schema (Engine)**. The application's own screens use these.
- **The older `/api/printing` routes.** They belong to the Print Worker. Upgrade it together with the rest.
- **Supplied pages, labels, wording and menu places.** Links to supplied pages can change too.
- **Supplied jobs and rules.** An upgrade sets some of them back. See [settings to check after an upgrade](migration-policy.md#settings-to-check-after-an-upgrade).

## How something is removed

1. A minor version marks it as deprecated. The changelog names it and says what to use instead.
2. It keeps working for the rest of 1.x.
3. The next major version can remove it.

Read the **Deprecated**, **Changed** and **Removed** parts of the changelog before each upgrade.

## Which versions get fixes

Security fixes are made for the latest 1.x minor version only. If the latest version is 1.5, version 1.4 does not get a separate fix, and neither does 0.x. Upgrade to get it. The [security policy](https://github.com/WarehouseTogether/warehouse-together/blob/main/SECURITY.md) explains how to report a problem.

## Before you upgrade

A version number is a promise about design. It does not prove that an upgrade works with your data and changes.

1. Read the changelog for every version between yours and the new one.
2. Upgrade a copy of your system first. See the [migration policy](migration-policy.md#before-you-upgrade).
3. Test your own pages, handset processes, labels and integrations there.
4. Follow the [upgrade steps](deployment.md#upgrade) on the live system.

You cannot go back by running an older version on an upgraded database. To go back, restore the earlier version with the backup made before the upgrade. See [rollback](backup-and-rollback.md#failed-upgrade-rollback).
