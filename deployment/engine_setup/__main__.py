from __future__ import annotations

import argparse
import json
from pathlib import Path

from .core import CatalogConflictError, MANIFEST_PATH, sync_engine_setup


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sync source-controlled engine setup data.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    diff = subparsers.add_parser("diff", help="Show pending engine setup changes without applying them")
    diff.add_argument("--manifest", type=Path, default=MANIFEST_PATH)

    sync = subparsers.add_parser("sync", help="Apply the engine setup catalog to the current database")
    sync.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    sync.add_argument("--apply", action="store_true", help="Persist changes. Omit for dry-run.")
    sync.add_argument("--quiet", action="store_true", help="Print only summary counts.")

    return parser


def main() -> None:
    args = _parser().parse_args()

    if args.command == "diff":
        result = sync_engine_setup(args.manifest, apply=False)
        print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
        return

    if args.command == "sync":
        try:
            result = sync_engine_setup(args.manifest, apply=args.apply)
        except CatalogConflictError as exc:
            print(str(exc))
            raise SystemExit(2) from exc
        payload = result.to_dict()
        if args.quiet:
            payload = {
                "apply": payload["apply"],
                "counts": payload["counts"],
            }
        print(json.dumps(payload, indent=2, sort_keys=True))
        return


if __name__ == "__main__":
    main()
