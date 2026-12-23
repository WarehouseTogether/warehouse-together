from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[2]
MARKDOWN_LINK = re.compile(r"\[[^\]]*]\(([^)]+)\)")
ROOT_DOCUMENTS = (
    ROOT / "README.md",
    ROOT / "CONTRIBUTING.md",
    ROOT / "SECURITY.md",
)
TOOLING_DOCUMENTATION_ROOTS = (
    ROOT / ".claude" / "commands",
    ROOT / ".codex" / "skills",
)


def _markdown_files() -> list[Path]:
    tooling_documents = [
        document
        for documentation_root in TOOLING_DOCUMENTATION_ROOTS
        if documentation_root.is_dir()
        for document in documentation_root.rglob("*.md")
    ]
    return [
        *ROOT_DOCUMENTS,
        *sorted((ROOT / "docs").rglob("*.md")),
        *sorted(tooling_documents),
    ]


def test_local_documentation_links_resolve() -> None:
    broken: list[str] = []

    for document in _markdown_files():
        for line_number, line in enumerate(document.read_text(encoding="utf-8").splitlines(), start=1):
            for match in MARKDOWN_LINK.finditer(line):
                raw_target = match.group(1).strip().removeprefix("<").removesuffix(">")
                parsed = urlsplit(raw_target)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue

                target = (document.parent / unquote(parsed.path)).resolve()
                if not target.exists():
                    broken.append(f"{document.relative_to(ROOT)}:{line_number} -> {raw_target}")

    assert not broken, "Broken local documentation links:\n" + "\n".join(broken)


def test_legacy_documentation_roots_are_absent() -> None:
    legacy_paths = (
        ROOT / "docs" / "docs",
        ROOT / "docs" / "Deployment",
        ROOT / "docs" / "Warehouse Process",
        ROOT / "gui" / "content" / "docs",
        ROOT / "gui" / ".source",
    )

    present = [str(path.relative_to(ROOT)) for path in legacy_paths if path.exists()]
    assert not present, "Legacy documentation roots returned: " + ", ".join(present)
