#!/usr/bin/env python3
"""Internal CLI for Warehouse Together dynamic page operations.

This tool is intentionally thin: it reuses the app's existing page-manager
models, versioned config storage, SQL preview, and column regeneration logic
instead of introducing new APIs or a second page runtime.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import quote, urlencode


REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from Web.page_system.operations import (  # noqa: E402
    PageOpsError,
    create_folder,
    create_page,
    create_table_page,
    duplicate_page,
    export_page_config,
    inspect_page,
    json_safe,
    list_folders_with_pages,
    list_page_versions,
    preview_table_for_page,
    regenerate_columns_for_page,
    save_page_config,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Operate on dynamic pages using the existing Warehouse Together page system.",
        epilog=(
            "Examples:\n"
            "  page_ops.py search stock\n"
            "  page_ops.py inspect location_lock_status\n"
            "  page_ops.py create-folder stock --if-missing\n"
            "  page_ops.py create-page --folder stock --name location_lock_status --alias 'Location Lock Status' --type Table\n"
            "  page_ops.py create-table-page --folder stock --create-folder-if-missing --name location_lock_status --alias 'Location Lock Status' --sql-file /tmp/query.sql\n"
            "  page_ops.py regenerate-columns location_lock_status --apply-live --version-name 'Regenerate columns'\n"
            "  page_ops.py page-url location_lock_status --base http://127.0.0.1:5000\n"
        ),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    search = subparsers.add_parser("search", help="List folders and matching pages")
    search.add_argument("query", nargs="?", default=None)
    search.add_argument("--json", action="store_true")

    inspect = subparsers.add_parser("inspect", help="Inspect page metadata and config summary")
    inspect.add_argument("page")
    inspect.add_argument("--json", action="store_true")
    inspect.add_argument("--show-config", action="store_true", help="Include the full config in text output")

    config = subparsers.add_parser("config", help="Export the current live page config as JSON")
    config.add_argument("page")
    config.add_argument("--output", type=Path)

    versions = subparsers.add_parser("versions", help="List versions for a page")
    versions.add_argument("page")
    versions.add_argument("--json", action="store_true")

    create_folder_cmd = subparsers.add_parser("create-folder", help="Create a page folder")
    create_folder_cmd.add_argument("name")
    create_folder_cmd.add_argument("--icon", default="package")
    create_folder_cmd.add_argument("--weight", type=int)
    create_folder_cmd.add_argument("--if-missing", action="store_true")
    create_folder_cmd.add_argument("--json", action="store_true")

    create_page_cmd = subparsers.add_parser("create-page", help="Create a new page with the built-in initial template")
    create_page_cmd.add_argument("--folder", required=True)
    create_page_cmd.add_argument("--name", required=True)
    create_page_cmd.add_argument("--alias", required=True)
    create_page_cmd.add_argument("--type", default="Table")
    create_page_cmd.add_argument("--if-missing", action="store_true")
    create_page_cmd.add_argument("--json", action="store_true")

    duplicate = subparsers.add_parser("duplicate-page", help="Duplicate a page and all of its versions")
    duplicate.add_argument("source")
    duplicate.add_argument("--name", required=True)
    duplicate.add_argument("--alias")
    duplicate.add_argument("--folder")
    duplicate.add_argument("--json", action="store_true")

    save = subparsers.add_parser("save-config", help="Save a JSON config file as a new live page version")
    save.add_argument("page")
    save.add_argument("--config", required=True, type=Path)
    save.add_argument("--version-name")
    save.add_argument("--json", action="store_true")

    preview = subparsers.add_parser("preview-table", help="Preview the SQL backing a table page")
    preview.add_argument("page")
    preview.add_argument("--config", type=Path, help="Optional unsaved config JSON to preview instead of the live version")
    preview.add_argument("--limit", type=int, default=5)
    preview.add_argument("--json", action="store_true")

    regen = subparsers.add_parser("regenerate-columns", help="Regenerate table columns from the preview SQL shape")
    regen.add_argument("page")
    regen.add_argument("--config", type=Path, help="Optional unsaved config JSON to mutate instead of the live version")
    regen.add_argument("--write-config", type=Path, help="Write the updated config to disk")
    regen.add_argument("--limit", type=int, default=5)
    regen.add_argument("--apply-live", action="store_true")
    regen.add_argument("--version-name")
    regen.add_argument("--json", action="store_true")

    create_table = subparsers.add_parser(
        "create-table-page",
        help="High-level flow: ensure folder/page exist, apply SQL, regenerate columns, and save a live version",
    )
    create_table.add_argument("--folder", required=True)
    create_table.add_argument("--create-folder-if-missing", action="store_true")
    create_table.add_argument("--name", required=True)
    create_table.add_argument("--alias", required=True)
    sql_group = create_table.add_mutually_exclusive_group(required=True)
    sql_group.add_argument("--sql")
    sql_group.add_argument("--sql-file", type=Path)
    create_table.add_argument(
        "--param",
        action="append",
        default=[],
        help="Parameter spec like client_id, owner_id:string, or limit:int=50",
    )
    create_table.add_argument("--page-if-missing", action="store_true")
    create_table.add_argument("--version-name")
    create_table.add_argument("--preview-limit", type=int, default=5)
    create_table.add_argument("--json", action="store_true")

    page_url = subparsers.add_parser(
        "page-url",
        help="Print the SPA hash URL to open a dynamic page in the browser (matches gui/src/lib/linkBuilder.ts)",
    )
    page_url.add_argument("page", help="Page name as in page manager")
    page_url.add_argument(
        "--base",
        default="http://127.0.0.1:5000",
        help="Origin serving the React app (default: %(default)s)",
    )
    page_url.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Query parameter (repeatable), e.g. --param order_id=123",
    )

    return parser


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload):
    path.write_text(json.dumps(json_safe(payload), indent=2) + "\n", encoding="utf-8")


def _print_json(payload):
    print(json.dumps(json_safe(payload), indent=2))


def _print_search(payload):
    for folder in payload:
        print(f"{folder['name']} [{folder['id']}]")
        for page in folder["pages"]:
            print(
                f"  - {page['name']} [{page['id']}] | alias={page['alias']} | type={page['type']} | "
                f"active={page['active']} | visible={page['visible_on_menu']} | live={page['live_version']}"
            )


def _print_inspect(payload, show_config: bool):
    page = payload["page"]
    live_version = payload["live_version"]
    summary = payload["summary"]
    print(f"{page['alias']} ({page['name']})")
    print(f"  id: {page['id']}")
    print(f"  folder: {page['folder_name']} [{page['folder_id']}]")
    print(f"  type: {page['type']}")
    print(f"  live version: {live_version['version']} [{live_version['id']}]")
    print(f"  active: {page['active']} | visible_on_menu: {page['visible_on_menu']}")
    print(f"  parameters: {', '.join(summary['parameter_names']) if summary['parameter_names'] else '(none)'}")
    print(
        f"  table: has_sql={summary['table']['has_sql']} | columns={summary['table']['column_count']} | "
        f"buttons={summary['table']['button_count']}"
    )
    print(
        f"  report datasets: {summary['report']['dataset_count']} | "
        f"label datasets: {summary['label']['dataset_count']}"
    )
    if show_config:
        print(json.dumps(payload["config"], indent=2))


def _print_versions(payload):
    for version in payload:
        marker = "*" if version["live"] else " "
        print(f"{marker} {version['version']} [{version['id']}]")


def _dynamic_page_browser_url(base_url: str, page_name: str, param_pairs: list[str]) -> str:
    """Build `origin/#/pages/<page>?query` the same way as gui buildPageHash."""
    base = base_url.rstrip("/")
    encoded = quote(page_name, safe="").replace("%2F", "/")
    query: dict[str, str] = {}
    for raw in param_pairs:
        if "=" not in raw:
            raise PageOpsError(f"Invalid --param {raw!r}; expected KEY=VALUE")
        key, _, value = raw.partition("=")
        key = key.strip()
        if not key:
            raise PageOpsError(f"Invalid --param {raw!r}; expected KEY=VALUE")
        query[key] = value
    tail = f"/#/pages/{encoded}"
    if query:
        tail += "?" + urlencode(query)
    return f"{base}{tail}"


def _print_preview(payload):
    if payload.get("error"):
        print(f"Preview error: {payload['error']}")
        return
    print(", ".join(payload["headers"]) if payload["headers"] else "(no headers)")
    for row in payload["rows"]:
        print(" | ".join(str(cell) for cell in row))
    if not payload["rows"]:
        print("(no rows)")


def main():
    args = _parser().parse_args()

    try:
        if args.command == "search":
            payload = list_folders_with_pages(args.query)
            if args.json:
                _print_json(payload)
            else:
                _print_search(payload)
            return

        if args.command == "inspect":
            payload = inspect_page(args.page)
            if args.json:
                _print_json(payload)
            else:
                _print_inspect(payload, show_config=args.show_config)
            return

        if args.command == "config":
            payload = export_page_config(args.page)
            if args.output:
                _write_json(args.output, payload)
                print(str(args.output))
            else:
                _print_json(payload)
            return

        if args.command == "versions":
            payload = list_page_versions(args.page)
            if args.json:
                _print_json(payload)
            else:
                _print_versions(payload)
            return

        if args.command == "create-folder":
            payload = create_folder(args.name, icon=args.icon, weight=args.weight, if_missing=args.if_missing)
            if args.json:
                _print_json(payload)
            else:
                print(f"{payload['name']} [{payload['id']}] created={payload['created']}")
            return

        if args.command == "create-page":
            payload = create_page(args.folder, args.name, args.alias, page_type=args.type, if_missing=args.if_missing)
            if args.json:
                _print_json(payload)
            else:
                print(f"{payload['name']} [{payload['id']}] type={payload['type']} created={payload['created']}")
            return

        if args.command == "duplicate-page":
            payload = duplicate_page(args.source, name=args.name, alias=args.alias, folder_selector=args.folder)
            if args.json:
                _print_json(payload)
            else:
                print(f"{payload['name']} [{payload['id']}] duplicated from {args.source}")
            return

        if args.command == "save-config":
            payload = save_page_config(args.page, _load_json(args.config), version_name=args.version_name)
            if args.json:
                _print_json(payload)
            else:
                print(f"{payload['page_name']} saved as {payload['version']} [{payload['version_id']}]")
            return

        if args.command == "preview-table":
            config_override = _load_json(args.config) if args.config else None
            payload = preview_table_for_page(args.page, config_override=config_override, limit=args.limit)
            if args.json:
                _print_json(payload)
            else:
                _print_preview(payload)
            return

        if args.command == "regenerate-columns":
            config_override = _load_json(args.config) if args.config else None
            payload = regenerate_columns_for_page(
                args.page,
                config_override=config_override,
                limit=args.limit,
                apply_live=args.apply_live,
                version_name=args.version_name,
            )
            if args.write_config:
                _write_json(args.write_config, payload["config"])
            if args.json:
                _print_json(payload)
            else:
                print(f"{payload['page_name']} columns={payload['column_count']}")
                if payload.get("saved_version"):
                    saved = payload["saved_version"]
                    print(f"saved live version: {saved['version']} [{saved['version_id']}]")
            return

        if args.command == "page-url":
            url = _dynamic_page_browser_url(args.base, args.page, args.param)
            print(url)
            return

        if args.command == "create-table-page":
            sql = args.sql_file.read_text(encoding="utf-8") if args.sql_file else args.sql
            payload = create_table_page(
                folder_name=args.folder,
                page_name=args.name,
                alias=args.alias,
                sql=sql,
                parameter_specs=args.param,
                create_folder_if_missing=args.create_folder_if_missing,
                page_if_missing=args.page_if_missing,
                version_name=args.version_name,
                preview_limit=args.preview_limit,
            )
            if args.json:
                _print_json(payload)
            else:
                page = payload["page"]
                saved = payload["saved_version"]
                preview = payload["preview"]
                print(f"{page['name']} [{page['id']}]")
                print(f"saved live version: {saved['version']} [{saved['version_id']}]")
                if preview.get("error"):
                    print(f"preview error: {preview['error']}")
                else:
                    print(f"preview columns: {', '.join(preview['headers']) if preview['headers'] else '(none)'}")
            return

        raise PageOpsError(f"Unhandled command '{args.command}'")

    except PageOpsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
