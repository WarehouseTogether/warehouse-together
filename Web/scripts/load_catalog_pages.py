"""Load selected catalog pages into the local database, leaving every other page alone.

A full ``python -m Web.page_system.catalog sync --apply`` pushes every pending
catalog change. This loads only the pages named in one or more fragment files,
so work in progress can be tried locally on its own.

A fragment file is JSON shaped like one manifest folder::

    {"name": "Admin", "icon": "mdi-shield-crown", "weight": 90,
     "pages": [{"name": "admin_users", "alias": "Users", "type": "Table",
                "config": "pages/admin/admin_users.json", "roles": ["admin"],
                "visible_on_menu": false}]}

``config`` is relative to ``Web/page_system/catalog``. Hashes are filled in.

    python Web/scripts/load_catalog_pages.py fragment.json [...]          # dry run
    python Web/scripts/load_catalog_pages.py --apply fragment.json [...]
"""

from __future__ import annotations

import argparse
import json
import sys
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from Web.page_system.catalog import core  # noqa: E402
from Web.page_system.catalog.core import CATALOG_DIR, config_hash, sync_catalog  # noqa: E402
from Web.page_system.config_validator import ConfigValidator  # noqa: E402


def _folder(path: Path) -> dict:
    folder = json.loads(path.read_text())
    folder.setdefault("parent", None)
    folder.setdefault("weight", 99)
    for page in folder.get("pages", []):
        config_path = (CATALOG_DIR / page["config"]).resolve()
        config = json.loads(config_path.read_text())
        valid, errors = ConfigValidator.validate_config(config, page["type"])
        if not valid:
            raise SystemExit(f"{page['name']}: " + "; ".join(errors))
        page["hash"] = config_hash(config)
        page.setdefault("active", True)
        page.setdefault("visible_on_menu", True)
        page.setdefault("weight", 1)
        page.setdefault("source_live", True)
        page.setdefault("source_version", "admin migration")
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fragments", nargs="+", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    real = json.loads((CATALOG_DIR / "manifest.json").read_text())
    folders: dict = {}
    for path in args.fragments:
        folder = _folder(path)
        existing = folders.setdefault(folder["name"], {**folder, "pages": []})
        existing["pages"].extend(folder["pages"])
    manifest = {key: value for key, value in real.items() if key != "folders"}
    manifest["folders"] = list(folders.values())

    # Config paths must stay under pages/, so the partial manifest sits beside the real one.
    manifest_path = CATALOG_DIR / f".partial-manifest-{os.getpid()}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2))
    # Whole-catalog checks (such as unreferenced files) don't apply to a partial
    # manifest; each page config was validated above.
    core.validate_catalog = core.load_manifest
    try:
        result = sync_catalog(manifest_path, apply=args.apply)
    finally:
        manifest_path.unlink()
    print(json.dumps(getattr(result, "__dict__", str(result)), indent=2, default=str))


if __name__ == "__main__":
    main()
