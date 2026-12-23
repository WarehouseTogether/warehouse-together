"""Build a deterministic candidate from the current working tree, including pending runtime files."""

import gzip
import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTRAS = {
    "Dockerfile",
    ".dockerignore",
    ".env.example",
    "compose.yaml",
    "deployment/nginx.conf.example",
    "print_worker/config.example.yaml",
    "docs/operations/production-readiness.md",
    "docs/operations/deployment.md",
    "docs/operations/backup-and-rollback.md",
    "docs/operations/demo-server.md",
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
    files = set(EXTRAS)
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


def main():
    version = (ROOT / "VERSION").read_text().strip()
    output = ROOT / "output" / f"warehouse-together-{version}-candidate.tar.gz"
    output.parent.mkdir(exist_ok=True)
    files = list(release_files(ROOT))
    required = EXTRAS | {"warehouse-together", "Web/engine/allocation/opportunities.py", "gui/package-lock.json"}
    if missing := required.difference(files):
        raise ValueError(f"Missing release inputs: {sorted(missing)}")
    with output.open("wb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w|") as archive:
            for name in files:
                data = (ROOT / name).read_bytes()
                info = tarfile.TarInfo(f"warehouse-together/{name}")
                info.size = len(data)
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
