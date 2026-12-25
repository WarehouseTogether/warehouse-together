"""Print the release tag that CI upgrades from.

This is the newest release tag behind the current commit and no newer than VERSION. The
commit's own tag does not count, so 1.0.0 is tested from the release before it while it is
being published, and later changes are tested from 1.0.0 itself.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RELEASE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def number(version):
    """1.10.0 is newer than 1.9.0. Test releases such as 1.0.0-rc.1 do not count."""
    match = RELEASE.fullmatch(version)
    return tuple(map(int, match.groups())) if match else None


def previous_release(root):
    current = number((root / "VERSION").read_text().strip())
    if current is None:
        raise SystemExit("VERSION must look like 1.2.3")
    command = ["git", "tag", "--merged", "HEAD", "--no-contains", "HEAD"]
    tags = subprocess.check_output(command, cwd=root, text=True).split()
    earlier = [tag for tag in tags if number(tag) and number(tag) <= current]
    if not earlier:
        raise SystemExit("No earlier release tag found. Fetch the full history and tags.")
    return max(earlier, key=number)


if __name__ == "__main__":
    print(previous_release(ROOT))
