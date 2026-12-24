# Usage reports

Warehouse Together can send its maintainers a small report once a week. The
reports show how many systems are running, which versions they use and which
features matter. They are on by default in a release that has a reporting key,
and an administrator can turn them off at any time.

The current source has no key, so nothing is sent.

## Turn them off

- On screen: **Admin → Global Settings → Usage reports → Turn off**, or **Turn off** on the notice that administrators see.
- On the server: set `WT_USAGE_REPORTS=off` in `.env` and recreate the containers. This overrides the choice on screen. Set it before installing if nothing should ever be sent.

An administrator sees a notice before the first report. Nothing is sent until a
day after that notice first appeared. The public demo and servers in debug mode
never report.

## What is sent

The page shows the next report exactly as it stands, and the last one sent.

| Field | Meaning |
| --- | --- |
| Installation ID | A random number made for this purpose. It is not based on the server, company or licence. |
| `version` | The release, or `custom` when the version number has been changed. |
| `last_deployment`, `last_deployment_succeeded` | Whether the latest install, upgrade or restore worked. |
| `database` | `local` for the bundled database, `external` or `unknown`. |
| `active_users`, `orders_last_30_days` | A range such as `6-20`, never the number. |
| `used_last_7_days` | Which of these were used: receiving, waves, picking, shipping, journeys, counts, inspections, work orders, file imports. |
| `failing_jobs` | Built-in scheduler jobs whose latest run failed. Jobs you have added are not named. |

Names, email addresses, web addresses, company or site names, products, order details,
stock, error messages and anything about an individual worker are never sent.

## Where it goes

The scheduler sends the report over HTTPS to PostHog, a hosted analytics
service, in its EU region. As with any web request, PostHog's servers see the
address it comes from. The report asks PostHog not to look up a location and
gives a placeholder in place of the address to be stored.

If the report cannot be sent, the scheduler tries again the next day.
Warehouse work is not affected. To allow it through a firewall, permit
outgoing HTTPS to `eu.i.posthog.com`.

To have past reports deleted, send the maintainers the random ID shown on the
Usage reports page.

## For maintainers

The key is `PROJECT_KEY` in `Web/services/usage_reports.py`. It can only add
events, so it is safe to publish. Before setting it, turn on **Discard client IP
data** in the PostHog project settings.
