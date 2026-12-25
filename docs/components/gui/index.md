# Browser interface

The browser interface is a React application. This page is for developers who change it. Most screens are page configurations, not code. You can change those without a build, so start with the [page configuration reference](page-configuration.md).

| You want to | Use |
| --- | --- |
| Change a column, field, button, query or layout | [Page configuration](page-configuration.md) |
| Add a list, form, dashboard, report or label | [Page configuration](page-configuration.md) |
| Add a kind of field or page that does not exist | The source code, described here |

## What you need

- Node.js 20.19
- npm 10
- a running web application to supply the data.

The application uses React 18, TypeScript, Vite and Tailwind CSS.

## Where things are

| Folder | Contents |
| --- | --- |
| `gui/src/modules/` | One component for each page type and built-in screen |
| `gui/src/components/` | Shared parts, such as buttons and dialogs |
| `gui/src/hooks/` | Shared behaviour |
| `gui/src/lib/` | API calls and helpers |
| `gui/src/providers/` | Settings shared across the application |
| `tests/frontend/` | Tests |

The interface is served at `/ui`. Addresses after that use a hash, such as `/ui#/admin/scheduler`.

## Run it while you develop

1. Open a terminal in `gui/`.
2. Run `npm ci` to install the exact dependency versions.
3. Run `npm run dev`. The development server starts at `http://127.0.0.1:5173`.
4. Set `NEO_DEV=1` in the web application's environment and restart it.
5. Open the web application as usual. Its pages now load from the development server, and your changes appear as you save.

If the development server runs elsewhere, set `NEO_DEV_SERVER` to its address.

## Check your changes

| Command | What it does |
| --- | --- |
| `npm run check` | Runs all the checks: format, lint, types and tests. |
| `npm run test` | Runs the tests once. |
| `npm run test:watch` | Runs tests again as you edit. |
| `npm run lint` | Checks code style rules. |
| `npm run typecheck` | Checks TypeScript types. |
| `npm run format` | Formats the source. |
| `npm run format:check` | Reports files that need formatting. |
| `npm run build:check` | Makes a full build in `output/build-check/neo/`. The running interface is not touched. |

Run `npm run check` and `npm run build:check` before you send a change for review.

## Build for production

The Docker image builds the interface for you. You do not need to run a build on the server.

To build by hand, for example in a checkout that runs without Docker:

```bash
npm run build
```

This writes to `Web/static/neo/` and replaces the interface that is running there. Deploy the interface, server code, database changes and page catalog from the same release. If you update only the interface, some screens may call routes that the server does not have.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| You still see the old interface | Check that `NEO_DEV=1` is set and that you restarted the web application. |
| The page is blank in development | Check that `npm run dev` is running and `NEO_DEV_SERVER` matches its address. |
| `npm ci` fails | Check your Node.js and npm versions. |
| "Not found" errors after a deployment | The interface and server are from different releases. Deploy them together. |

## Related guides

- [Page configuration reference](page-configuration.md)
- [Pages](../../user-guide/admin/pages.md), for administrators
- [Architecture](../../getting-started/architecture.md)
