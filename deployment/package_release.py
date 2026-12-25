"""Build a candidate from the current working tree, including pending runtime files.

The same commit always gives the same package.
"""

import gzip
import hashlib
import io
import subprocess
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTRAS = {
    "Dockerfile",
    ".dockerignore",
    ".env.example",
    "compose.yaml",
    "deployment/nginx.conf.example",
    "print_worker/config.example.yaml",
    "README.md",
    "CHANGELOG.md",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "deployment/backup-offsite",
    "deployment/demo/Caddyfile",
    "deployment/demo/compose.yaml",
    "deployment/demo/demo.sh",
    "deployment/demo/receive-release.sh",
}


def release_files(root):
    # Use the same inclusion list as Docker. Only Git-visible inputs are eligible.
    paths = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root)
    visible = set(paths.decode().split("\0"))
    files = EXTRAS | {name for name in visible if name.startswith("docs/") and name.endswith(".md")}
    for rule in (root / ".dockerignore").read_text().splitlines():
        if rule.startswith("!"):
            pattern = rule[1:]
            if pattern.endswith("/**"):
                pattern += "/*"
            files.update(p.relative_to(root).as_posix() for p in root.glob(pattern) if p.is_file())
    for name in sorted(files & visible):
        path = root / name
        if name.startswith("Web/static/neo/") or path.suffix in {".pem", ".key", ".log", ".pyc"}:
            continue
        if any(part.startswith(".") for part in path.relative_to(root).parts) and name not in EXTRAS:
            continue
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Unsafe release input: {name}")
        yield name


def release_time(root):
    """The date to stamp on every file, which must differ from one release to the next.

    Docker keeps its cached copy of a file whose date and size have not changed, so with a
    fixed date an upgrade could go on running old code.
    """
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=root):
        return int(time.time())
    return int(subprocess.check_output(["git", "log", "-1", "--format=%ct"], cwd=root))


def main():
    version = (ROOT / "VERSION").read_text().strip()
    output = ROOT / "output" / f"warehouse-together-{version}-candidate.tar.gz"
    output.parent.mkdir(exist_ok=True)
    files = list(release_files(ROOT))
    mtime = release_time(ROOT)
    required = EXTRAS | {"warehouse-together", "Web/engine/allocation/opportunities.py", "gui/package-lock.json"}
    if missing := required.difference(files):
        raise ValueError(f"Missing release inputs: {sorted(missing)}")
    with output.open("wb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w|") as archive:
            for name in files:
                data = (ROOT / name).read_bytes()
                info = tarfile.TarInfo(f"warehouse-together/{name}")
                info.size = len(data)
                info.mtime = mtime
                info.mode = (
                    0o755
                    if name in {"warehouse-together", "deployment/backup-offsite"}
                    or name.startswith("scripts/")
                    or name.endswith(".sh")
                    else 0o644
                )
                archive.addfile(info, io.BytesIO(data))
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".gz.sha256").write_text(f"{digest}  {output.name}\n")
    print(f"{len(files)} files in {output} (SHA-256 {digest})")


if __name__ == "__main__":
    main()
