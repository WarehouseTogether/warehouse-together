# GUI (React + Vite)

The modern UI for Warehouse Together is built with React and Vite.

See [Dynamic page configuration](page-configuration.md) for the canonical JSON format, action types, validation rules, and publishing checks.

## Development

1. Navigate to the `gui/` directory.
2. Install dependencies: `npm install`.
3. Run dev server: `npm run dev`.
4. In your Flask environment, set `NEO_DEV=1` to proxy requests.

For build verification, run `npm run build:check`. This writes the complete build,
including label-renderer assets, to the ignored `output/build-check/neo/` directory.
It leaves the running Flask UI untouched. Pair this with `npm run check` for tests,
lint and TypeScript validation.

## Production Build

To build the static files for the Flask server:
```bash
npm run build
```
The output is automatically placed in `Web/static/neo/`.
This immediately replaces assets served by a running local Flask process. Apply
the matching backend migrations and catalog changes and restart the backend as
part of the same upgrade; publishing only the UI can produce missing-route errors.
