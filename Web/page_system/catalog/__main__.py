from __future__ import annotations

import argparse
import json
from pathlib import Path

from .bootstrap import bootstrap_fresh_database
from .core import CATALOG_DIR, MANIFEST_PATH, CatalogConflictError, export_catalog, sync_catalog, validate_catalog


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Warehouse Together page catalog and install bootstrap tools.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    export = subparsers.add_parser("export-all", help="Export all live database pages into the source catalog")
    export.add_argument("--output", type=Path, default=CATALOG_DIR)
    export.add_argument("--catalog-version")

    diff = subparsers.add_parser("diff", help="Show pending page catalog changes without applying them")
    diff.add_argument("--manifest", type=Path, default=MANIFEST_PATH)

    sync = subparsers.add_parser("sync", help="Apply the page catalog to the current database")
    sync.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    sync.add_argument("--apply", action="store_true", help="Persist changes. Omit for dry-run.")
    sync.add_argument("--force", action="store_true", help="Overwrite locally changed catalog-managed pages.")
    sync.add_argument("--quiet", action="store_true", help="Print only summary counts.")

    subparsers.add_parser(
        "bootstrap-fresh-db", help="Create current schema in an empty database and stamp Alembic head"
    )
    validate = subparsers.add_parser("validate", help="Validate production page catalog structure and contents")
    validate.add_argument("--manifest", type=Path, default=MANIFEST_PATH)

    return parser


def main() -> None:
    args = _parser().parse_args()

    if args.command == "export-all":
        manifest = export_catalog(args.output, catalog_version=args.catalog_version)
        page_count = sum(len(folder.get("pages", [])) for folder in manifest.get("folders", []))
        print(json.dumps({"folders": len(manifest.get("folders", [])), "pages": page_count}, indent=2))
        return

    if args.command == "diff":
        result = sync_catalog(args.manifest, apply=False)
        print(json.dumps(result.to_dict(), indent=2))
        return

    if args.command == "sync":
        try:
            result = sync_catalog(args.manifest, apply=args.apply, force=args.force)
        except CatalogConflictError as exc:
            print(str(exc))
            raise SystemExit(2) from exc
        payload = result.to_dict()
        if payload["conflicts"]:
            print(json.dumps(payload, indent=2))
            raise SystemExit(2)
        if args.quiet:
            payload = {
                "apply": payload["apply"],
                "counts": payload["counts"],
                "conflict_count": len(payload["conflicts"]),
            }
        print(json.dumps(payload, indent=2))
        return

    if args.command == "bootstrap-fresh-db":
        bootstrap_fresh_database()
        print("Fresh database schema created and Alembic stamped at head.")
        return

    if args.command == "validate":
        manifest = validate_catalog(args.manifest)
        page_count = sum(len(folder.get("pages", [])) for folder in manifest.get("folders", []))
        print(json.dumps({"status": "ok", "folders": len(manifest.get("folders", [])), "pages": page_count}, indent=2))
        return


if __name__ == "__main__":
    main()
