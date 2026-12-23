"""Allocations are released only through engine.inventory.service.release_allocations."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "Web"
ALLOWED = {ROOT / "engine" / "inventory" / "service.py"}
WRITE = re.compile(
    r"(\b\w*(alloc|hold)\w*\.status\s*=\s*['\"](RELEASED|CANCELLED)['\"])"
    r"|(Allocations\.status\s*:\s*['\"](RELEASED|CANCELLED)['\"])",
    re.IGNORECASE,
)


def test_no_module_releases_allocations_directly():
    offenders = [
        f"{path.relative_to(ROOT.parent)}:{number}: {line.strip()}"
        for path in ROOT.rglob("*.py")
        if path not in ALLOWED and "alembic" not in path.parts and "__pycache__" not in path.parts
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if WRITE.search(line)
    ]
    assert offenders == [], "Use release_allocations():\n" + "\n".join(offenders)
