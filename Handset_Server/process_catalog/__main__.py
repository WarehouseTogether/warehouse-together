from __future__ import annotations

import argparse
import json

from .core import CatalogConflictError, discover_processes, sync_catalog


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync source-controlled handset process metadata.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    discover_parser = subparsers.add_parser("discover", help="List discovered handset process metadata.")
    discover_parser.add_argument("--quiet", action="store_true", help="Only print JSON.")

    sync_parser = subparsers.add_parser("sync", help="Preview or apply handset process catalog changes.")
    sync_parser.add_argument("--apply", action="store_true", help="Write changes to the database.")
    sync_parser.add_argument("--quiet", action="store_true", help="Only print JSON.")

    flow_parser = subparsers.add_parser("flow", help="Show the screens and flow derived from process source.")
    flow_parser.add_argument("script", nargs="?", help="One source file, e.g. Move/bin_to_bin_move.py.")
    flow_parser.add_argument("--mermaid", action="store_true", help="Print a Mermaid flowchart (needs a script).")
    flow_parser.add_argument("--summary", action="store_true", help="Print one line per process instead of JSON.")

    args = parser.parse_args()

    if args.command == "flow":
        from .flow import discover_flows, extract_flow, resolve_script, to_mermaid

        if args.mermaid and not args.script:
            parser.error("--mermaid needs a script")
        flows = [extract_flow(resolve_script(args.script))] if args.script else discover_flows()
        if args.mermaid:
            print(to_mermaid(flows[0]))
        elif args.summary:
            for flow in flows:
                summary = flow["summary"]
                print(
                    f"{flow['script_location']:<52} {flow['style']:<9} screens={summary['screens']:<3} "
                    f"editable={summary['editable']:<3} stages={summary['stages']:<3} "
                    f"functions={summary['functions']:<3} shared_flows={summary['shared_flows']}"
                )
        else:
            print(json.dumps(flows[0] if args.script else flows, indent=2))
        return

    if args.command == "discover":
        processes = [process.to_dict() for process in discover_processes()]
        if not args.quiet:
            print(f"Discovered {len(processes)} handset processes")
        print(json.dumps(processes, indent=2, sort_keys=True))
        return

    try:
        result = sync_catalog(apply=args.apply)
    except CatalogConflictError as exc:
        print(str(exc))
        raise SystemExit(2) from exc
    if not args.quiet:
        mode = "Applied" if args.apply else "Previewed"
        print(f"{mode} handset process catalog sync")
    print(json.dumps(result.to_dict(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
