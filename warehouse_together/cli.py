from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Sequence
from urllib.parse import urlsplit
from urllib.request import urlopen

import psycopg2


ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION"
MAINTENANCE_FILE = Path(os.getenv("WT_MAINTENANCE_FILE", "/var/lib/warehouse-together/maintenance"))
BACKUP_DIR = Path(os.getenv("WT_BACKUP_DIR", "/backups"))
LOCK_KEY = 8_917_420_026
MIN_FREE_BYTES = int(os.getenv("WT_MIN_UPGRADE_FREE_BYTES", str(2 * 1024**3)))


class LifecycleError(RuntimeError):
    pass


@dataclass(frozen=True)
class DatabaseConfig:
    host: str
    port: int
    name: str
    user: str
    password: str

    @classmethod
    def from_env(cls) -> "DatabaseConfig":
        required = ("DATABASE_HOST", "DATABASE_PORT", "DATABASE_NAME", "DATABASE_USER")
        missing = [name for name in required if not os.getenv(name, "").strip()]
        if missing:
            raise LifecycleError("Missing required environment variables: " + ", ".join(missing))
        return cls(
            host=os.environ["DATABASE_HOST"],
            port=int(os.environ["DATABASE_PORT"]),
            name=os.environ["DATABASE_NAME"],
            user=os.environ["DATABASE_USER"],
            password=os.getenv("DATABASE_PASSWORD", ""),
        )

    def connect(self, database: str | None = None):
        return psycopg2.connect(
            host=self.host,
            port=self.port,
            dbname=database or self.name,
            user=self.user,
            password=self.password,
            connect_timeout=5,
            application_name="warehouse_together_lifecycle",
        )

    def pg_args(self, database: str | None = None) -> list[str]:
        return [
            "--host",
            self.host,
            "--port",
            str(self.port),
            "--username",
            self.user,
            "--dbname",
            database or self.name,
        ]

    def process_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["PGPASSWORD"] = self.password
        return env


def release_version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise LifecycleError(f"Cannot read release version from {VERSION_FILE}") from exc


def log(message: str) -> None:
    print(f"[warehouse-together] {message}", flush=True)


def run(
    command: Sequence[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None, capture: bool = False
) -> subprocess.CompletedProcess[str]:
    rendered = " ".join(command)
    log(f"Running: {rendered}")
    result = subprocess.run(
        list(command),
        cwd=cwd,
        env=env,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        check=False,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        raise LifecycleError(f"Command failed ({result.returncode}): {rendered}" + (f"\n{detail}" if detail else ""))
    return result


def wait_for_database(config: DatabaseConfig, timeout: int = 60) -> None:
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            with config.connect() as connection, connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
                log("PostgreSQL connection verified")
                return
        except psycopg2.Error as exc:
            last_error = str(exc).strip()
            time.sleep(2)
    raise LifecycleError(f"PostgreSQL was not ready within {timeout}s: {last_error}")


@contextlib.contextmanager
def upgrade_lock(config: DatabaseConfig) -> Iterator[object]:
    connection = config.connect()
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,))
            if not cursor.fetchone()[0]:
                raise LifecycleError("Another install, upgrade, backup, or restore is already running")
        yield connection
    finally:
        with contextlib.suppress(Exception):
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
        connection.close()


def database_identity(connection) -> tuple[int, bool]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT count(*)
              FROM information_schema.tables
             WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
            """
        )
        table_count = int(cursor.fetchone()[0])
        cursor.execute(
            """
            SELECT to_regclass('public.alembic_version') IS NOT NULL
               AND to_regclass('public.user') IS NOT NULL
            """
        )
        known_install = bool(cursor.fetchone()[0])
    return table_count, known_install


def migration(command: str, *args: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return run([sys.executable, "-m", "alembic", command, *args], cwd=ROOT / "Web", capture=capture)


def catalog_commands(apply: bool) -> list[tuple[list[str], Path]]:
    apply_args = ["--apply"] if apply else []
    return [
        ([sys.executable, "-m", "Web.page_system.catalog", "sync", *apply_args, "--quiet"], ROOT),
        ([sys.executable, "-m", "process_catalog", "sync", *apply_args, "--quiet"], ROOT / "Handset_Server"),
        ([sys.executable, "-m", "deployment.engine_setup", "sync", *apply_args, "--quiet"], ROOT),
    ]


def sync_catalogs(*, apply: bool, bootstrap: bool = False, keep_local: bool = False) -> None:
    for command, cwd in catalog_commands(apply):
        env = dict(os.environ)
        if bootstrap:
            env["WT_CATALOG_BOOTSTRAP"] = "1"
        env.pop("WT_KEEP_LOCAL_CHANGES", None)
        if keep_local:
            env["WT_KEEP_LOCAL_CHANGES"] = "1"
        try:
            run(command, cwd=cwd, env=env)
        except LifecycleError as exc:
            if "failed (2)" in str(exc) and not keep_local:
                raise LifecycleError(
                    f"{exc}\nIf conflicts are listed above, both you and this release changed those pages or processes. "
                    "To keep your versions, run the upgrade with --keep-local-changes. "
                    "See docs/operations/migration-policy.md."
                ) from exc
            raise


def provision_admin(email: str | None, password: str | None) -> None:
    command = [sys.executable, "-m", "provision_admin"]
    if email:
        command.extend(["--email", email])
    if password:
        command.append("--password-stdin")
    result = subprocess.run(
        command, cwd=ROOT / "Web", text=True, input=(password + "\n") if password else None, check=False
    )
    if result.returncode:
        raise LifecycleError("Initial administrator provisioning failed")


def ensure_history_table(connection) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('engine.deployment_history')")
        if cursor.fetchone()[0] is None:
            raise LifecycleError("Deployment history table is missing after migrations")


def record_history(
    connection,
    operation: str,
    status: str,
    *,
    from_version: str | None = None,
    detail: str | None = None,
    backup_file: str | None = None,
) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO engine.deployment_history
                (operation, status, from_version, target_version, schema_version, page_catalog_version,
                 process_catalog_version, engine_catalog_version, backup_file, detail)
            VALUES (%s, %s, %s, %s,
                    (SELECT version_num FROM public.alembic_version LIMIT 1),
                    %s, %s, %s, %s, %s)
            """,
            (
                operation,
                status,
                from_version,
                release_version(),
                manifest_version(ROOT / "Web/page_system/catalog/manifest.json"),
                manifest_version(ROOT / "Handset_Server/process_catalog/manifest.json"),
                manifest_version(ROOT / "deployment/engine_setup/manifest.json"),
                backup_file,
                detail,
            ),
        )
    connection.commit()


def manifest_version(path: Path) -> str:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "unknown"
    for key in ("catalog_version", "version"):
        if payload.get(key) is not None:
            return str(payload[key])
    return "unknown"


def current_status(config: DatabaseConfig) -> dict[str, object]:
    status: dict[str, object] = {
        "release_available": release_version(),
        "maintenance_mode": MAINTENANCE_FILE.exists(),
        "database": config.name,
    }
    with config.connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('public.alembic_version')")
        if cursor.fetchone()[0]:
            cursor.execute("SELECT version_num FROM public.alembic_version LIMIT 1")
            row = cursor.fetchone()
            status["schema_version"] = row[0] if row else None
        cursor.execute("SELECT to_regclass('engine.deployment_history')")
        if cursor.fetchone()[0]:
            cursor.execute(
                """
                SELECT target_version, operation, status, finished_at, backup_file
                  FROM engine.deployment_history
                 ORDER BY id DESC LIMIT 1
                """
            )
            row = cursor.fetchone()
            if row:
                status.update(
                    last_attempted_version=row[0],
                    last_operation=row[1],
                    last_status=row[2],
                    last_finished_at=row[3].isoformat() if row[3] else None,
                    last_backup=row[4],
                )
            cursor.execute(
                """
                SELECT target_version
                  FROM engine.deployment_history
                 WHERE status = 'success'
                 ORDER BY id DESC LIMIT 1
                """
            )
            successful_row = cursor.fetchone()
            if successful_row:
                status["current_version"] = successful_row[0]
                status["last_successful_version"] = successful_row[0]
    return status


def set_maintenance(enabled: bool, reason: str = "Upgrade in progress") -> None:
    if enabled:
        MAINTENANCE_FILE.parent.mkdir(parents=True, exist_ok=True)
        MAINTENANCE_FILE.write_text(reason + "\n", encoding="utf-8")
        log("Maintenance mode enabled")
    else:
        MAINTENANCE_FILE.unlink(missing_ok=True)
        log("Maintenance mode disabled")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_backup(path: Path, config: DatabaseConfig | None = None) -> dict[str, object]:
    if not path.is_file() or path.stat().st_size == 0:
        raise LifecycleError(f"Backup does not exist or is empty: {path}")
    env = config.process_env() if config else dict(os.environ)
    metadata_path = Path(str(path) + ".json")
    if not metadata_path.is_file():
        raise LifecycleError(f"Backup metadata is missing: {metadata_path}")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict) or metadata.get("format") != 1 or not metadata.get("database_name"):
        raise LifecycleError("Invalid Warehouse Together backup metadata")
    if metadata.get("size_bytes") != path.stat().st_size:
        raise LifecycleError("Backup size does not match its metadata")
    if metadata.get("sha256") != sha256(path):
        raise LifecycleError("Backup checksum does not match its metadata")
    # Read all compressed data without executing SQL. Listing the archive only checks its directory.
    run(["pg_restore", "--file", os.devnull, str(path)], env=env, capture=True)
    return metadata


def release_schema():
    from alembic.script import ScriptDirectory

    return ScriptDirectory(str(ROOT / "Web/alembic")).get_current_head()


def check_no_active_transactions(connection):
    # Call only after the wrapper has stopped writers. Never terminate customer sessions.
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT count(*) FROM pg_stat_activity
             WHERE datname = current_database() AND pid <> pg_backend_pid()
               AND backend_type = 'client backend' AND xact_start IS NOT NULL
        """)
        if cursor.fetchone()[0]:
            raise LifecycleError("Other transactions are open. Drain database clients and retry.")


def check_restore_target(config, metadata):
    if metadata.get("schema_version") != release_schema() or metadata.get("release_version") != release_version():
        raise LifecycleError("Use the matching release and migration revision to restore this backup, then upgrade.")
    with contextlib.closing(config.connect()) as connection:
        count, known = database_identity(connection)
    if count and not known:
        raise LifecycleError("Restore target contains unrelated data. Use an empty database.")
    if count and metadata["database_name"] != config.name:
        raise LifecycleError("Backup database name differs from the populated target. Restore into an empty database.")
    return bool(count)


def check_dump_version(connection):
    version = run(["pg_dump", "--version"], capture=True).stdout.split()[2]
    server = connection.server_version // 10000
    if int(version.split(".")[0]) < server:
        raise LifecycleError(f"pg_dump {version} cannot back up PostgreSQL {server}. Update the backup client.")


def create_backup(config: DatabaseConfig, destination: str | None = None) -> Path:
    if destination:
        path = Path(destination)
    else:
        # Before an upgrade the data still belongs to the previous release, which is the one that can restore it.
        installed = current_status(config).get("current_version") or release_version()
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = BACKUP_DIR / f"warehouse-together-{installed}-{timestamp}.dump"
    path.parent.mkdir(parents=True, exist_ok=True)
    sidecar = Path(str(path) + ".json")
    if path.exists() or sidecar.exists():
        raise LifecycleError("Backup destination already exists. Choose a new filename.")
    with tempfile.TemporaryDirectory(prefix=".backup-", dir=path.parent) as temp:
        pending = Path(temp) / "database.dump"
        _write_backup(config, pending)
        verify_backup(pending, config)
        # Publish only verified files. Hard links fail if a competing writer got there first.
        os.link(pending, path)
        try:
            os.link(str(pending) + ".json", sidecar)
        except OSError:
            path.unlink()
            raise
    log(f"Verified backup: {path}")
    return path


def _write_backup(config, path):
    run(
        ["pg_dump", *config.pg_args(), "--format=custom", "--no-owner", "--no-privileges", "--file", str(path)],
        env=config.process_env(),
    )
    status = current_status(config)
    metadata = {
        "format": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "release_version": status.get("current_version") or release_version(),
        "schema_version": status.get("schema_version"),
        "catalog_versions": {
            "pages": manifest_version(ROOT / "Web/page_system/catalog/manifest.json"),
            "processes": manifest_version(ROOT / "Handset_Server/process_catalog/manifest.json"),
            "engine": manifest_version(ROOT / "deployment/engine_setup/manifest.json"),
        },
        "database_name": config.name,
        "deployment": {
            "database_host": config.host,
            "database_port": config.port,
            "web_base_url": os.getenv("WEB_BASE_URL", ""),
        },
        "sha256": sha256(path),
        "size_bytes": path.stat().st_size,
    }
    Path(str(path) + ".json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)
    Path(str(path) + ".json").chmod(0o600)


def check_disk_space(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(path).free
    if free < MIN_FREE_BYTES:
        raise LifecycleError(f"Insufficient free space: {free} bytes available, {MIN_FREE_BYTES} required")
    log(f"Disk space check passed ({free // 1024**2} MiB free)")


def command_install(args) -> None:
    config = DatabaseConfig.from_env()
    wait_for_database(config, args.database_timeout)
    with upgrade_lock(config) as lock_connection:
        table_count, known_install = database_identity(lock_connection)
        if table_count and not known_install and not args.allow_existing:
            raise LifecycleError(
                "Database is non-empty and is not recognisable as Warehouse Together. "
                "Re-run with --allow-existing only after verifying the target database."
            )
        if table_count == 0:
            run([sys.executable, "-m", "Web.page_system.catalog", "bootstrap-fresh-db"], cwd=ROOT)
        else:
            migration("upgrade", "head")
        sync_catalogs(apply=True, bootstrap=(table_count == 0))
        provision_admin(
            args.admin_email or os.getenv("WT_ADMIN_EMAIL"), args.admin_password or os.getenv("WT_ADMIN_PASSWORD")
        )
        ensure_history_table(lock_connection)
        record_history(lock_connection, "install", "success", detail="Idempotent install completed")
    log(f"Installation prepared successfully for release {release_version()}")


def command_upgrade(args) -> None:
    config = DatabaseConfig.from_env()
    wait_for_database(config, args.database_timeout)
    if args.status:
        print(json.dumps(current_status(config), indent=2, sort_keys=True))
        return
    target = args.target_version or release_version()
    if target != release_version():
        raise LifecycleError(
            f"Target {target} does not match this checkout/image ({release_version()}). "
            "Check out or pull the target release before upgrading."
        )
    check_disk_space(BACKUP_DIR)
    with upgrade_lock(config) as lock_connection:
        check_dump_version(lock_connection)
        if not database_identity(lock_connection)[1]:
            raise LifecycleError("Upgrade requires an installed Warehouse Together database")
        previous = current_status(config).get("current_version")
        migration("current")
        keep_local = args.keep_local_changes
        sync_catalogs(apply=False, keep_local=keep_local)
        if args.dry_run:
            log(f"Dry run passed: {previous or 'unversioned'} -> {target}")
            return

        check_no_active_transactions(lock_connection)
        backup: Path | None = None
        already_in_maintenance = MAINTENANCE_FILE.exists()
        set_maintenance(True, f"Upgrading Warehouse Together to {target}")
        try:
            backup = create_backup(config)
            migration("upgrade", "head")
            sync_catalogs(apply=False, keep_local=keep_local)
            sync_catalogs(apply=True, keep_local=keep_local)
            run([sys.executable, "-m", "provision_admin", "--scheduler-only"], cwd=ROOT / "Web")
            ensure_history_table(lock_connection)
            record_history(
                lock_connection,
                "upgrade",
                "success",
                from_version=str(previous) if previous else None,
                backup_file=str(backup),
            )
        except Exception as exc:
            if backup is None:
                if not already_in_maintenance:
                    set_maintenance(False)
                raise LifecycleError(f"Pre-upgrade backup failed before migration: {exc}") from exc
            with contextlib.suppress(Exception):
                ensure_history_table(lock_connection)
                record_history(
                    lock_connection,
                    "upgrade",
                    "failed",
                    from_version=str(previous) if previous else None,
                    detail=str(exc),
                    backup_file=str(backup) if backup else None,
                )
            raise LifecycleError(
                f"Upgrade failed; maintenance mode remains enabled. "
                f"Restore {backup or 'the pre-upgrade backup'} before restarting the previous release. Cause: {exc}"
            ) from exc
    log(
        f"Upgrade prepared successfully: {previous or 'unversioned'} -> {target}; "
        "maintenance mode remains enabled until service health checks pass"
    )


def command_backup(args) -> None:
    config = DatabaseConfig.from_env()
    wait_for_database(config, args.database_timeout)
    check_disk_space(BACKUP_DIR)
    with upgrade_lock(config) as connection:
        check_dump_version(connection)
        path = create_backup(config, args.output)
    print(path)


def command_restore(args) -> None:
    if not args.confirm and not args.verify_only:
        raise LifecycleError(
            "Restore replaces the target database. Re-run with --confirm after checking the target and backup."
        )
    config = DatabaseConfig.from_env()
    wait_for_database(config, args.database_timeout)
    path = Path(args.backup).resolve()
    metadata = verify_backup(path, config)
    if args.verify_only:
        check_restore_target(config, metadata)
        log("Backup and restore target verified")
        return
    with upgrade_lock(config) as connection:
        check_no_active_transactions(connection)
        if check_restore_target(config, metadata):
            check_disk_space(BACKUP_DIR)
            check_dump_version(connection)
            log(f"Pre-restore safety backup saved to {create_backup(config)}")
        set_maintenance(True, f"Restoring backup {path.name}")
        run(
            [
                "pg_restore",
                *config.pg_args(),
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-privileges",
                "--single-transaction",
                str(path),
            ],
            env=config.process_env(),
        )
        with config.connect() as connection:
            record_history(
                connection,
                "restore",
                "success",
                from_version=release_version(),
                detail=f"Restored backup release {metadata.get('release_version')}",
                backup_file=str(path),
            )
    log(f"Restore prepared from {path}; maintenance mode remains enabled until service health checks pass")


def command_health(args) -> None:
    endpoints = {
        "web": os.getenv("WT_WEB_HEALTH_URL", "http://web:5002/health"),
        "scheduler": os.getenv("WT_SCHEDULER_HEALTH_URL", "http://scheduler:5001/scheduler/health"),
        "handset": os.getenv("WT_HANDSET_HEALTH_URL", "http://handset:8081/health"),
    }
    deadline = time.monotonic() + args.timeout
    failures: dict[str, str] = {}
    while time.monotonic() < deadline:
        failures = {}
        for service, url in endpoints.items():
            try:
                with urlopen(url, timeout=5) as response:
                    payload = json.load(response)
                    if response.status != 200 or payload.get("status") != "ok":
                        failures[service] = "Service reported unhealthy"
                    elif service == "web":
                        if payload.get("database") != "ok" or payload.get("version") != release_version():
                            failures[service] = "Unexpected database or release status"
                        elif payload.get("maintenance") and not args.clear_maintenance:
                            failures[service] = "Maintenance mode is enabled"
            except Exception as exc:
                failures[service] = str(exc)
        if not failures:
            log("Web, Scheduler, and Handset health checks passed")
            if args.clear_maintenance:
                set_maintenance(False)
            return
        time.sleep(2)
    raise LifecycleError("Health checks failed: " + json.dumps(failures, sort_keys=True))


def production_issues(env):
    issues = []
    public = urlsplit(env.get("WEB_BASE_URL", ""))
    if public.scheme != "https" or public.hostname in (None, "localhost", "127.0.0.1", "::1") or public.username:
        issues.append("Configure a public HTTPS WEB_BASE_URL")
    if env.get("SESSION_COOKIE_SECURE", "true").lower() not in {"true", "1", "yes", "on"}:
        issues.append("Enable secure session cookies")
    if env.get("PROXY_HOPS") != "1":
        issues.append("Verify PROXY_HOPS=1 for the supplied single reverse proxy")
    if env.get("HANDSET_ALLOWED_ORIGINS", "").rstrip("/") != public.geturl().rstrip("/"):
        issues.append("Set HANDSET_ALLOWED_ORIGINS to the public web origin for this installation")
    if env.get("WT_ADMIN_EMAIL", "") in {"", "admin@example.com"}:
        issues.append("Assign a named initial administrator before installation")
    keys = ["SECRET_KEY", "SECURITY_PASSWORD_SALT", "SCHEDULER_API_KEY", "DATABASE_PASSWORD"]
    secrets = [env.get(key, "") for key in keys]
    if any(len(value) < 24 or value.startswith("replace-") for value in secrets) or len(set(secrets)) != len(keys):
        issues.append("Generate independent secrets of at least 24 characters for " + ", ".join(keys))
    if env.get("WT_WEB_WORKERS", "1") != "1" and env.get("RATELIMIT_STORAGE_URI", "memory://") in {"", "memory://"}:
        issues.append("Configure shared rate limiting for multiple web workers")
    return issues


def check_recent_backup(config):
    paths = sorted(BACKUP_DIR.glob("*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths:
        sidecar = Path(str(path) + ".json")
        if not sidecar.is_file():
            raise LifecycleError(f"Missing metadata for {path.name}")
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict):
            raise LifecycleError(f"Invalid metadata for {path.name}")
        if metadata.get("database_name") != config.name:
            continue
        try:
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(metadata["created_at"])).total_seconds()
        except (TypeError, ValueError, KeyError) as exc:
            raise LifecycleError("Invalid backup creation time") from exc
        if not 0 <= age <= 86400:
            raise LifecycleError("Latest backup timestamp is outside the past 24 hours")
        verify_backup(path, config)
        if metadata.get("schema_version") != release_schema() or metadata.get("release_version") != release_version():
            raise LifecycleError("Create a backup with this release after upgrading")
        return
    raise LifecycleError("No .dump backup for the configured database")


def command_doctor(args):
    issues = production_issues(os.environ)
    config = DatabaseConfig.from_env()
    status = current_status(config)
    if status.get("schema_version") != release_schema() or status.get("current_version") != release_version():
        issues.append("Installed schema or release does not match this image")
    if status.get("last_status") != "success":
        issues.append("Review the latest deployment operation")
    for check in (lambda: check_recent_backup(config), lambda: command_health(args)):
        try:
            check()
        except (LifecycleError, ValueError, OSError) as exc:
            issues.append(str(exc))
    if issues:
        raise LifecycleError("Production checks failed\n- " + "\n- ".join(issues))
    log("Single-server configuration, deployed version, health and recent backup checks passed")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="warehouse-together", description="Warehouse Together deployment lifecycle")
    commands = root.add_subparsers(dest="command", required=True)

    install = commands.add_parser("install", help="Prepare a fresh or existing Warehouse Together database")
    install.add_argument(
        "--allow-existing", action="store_true", help="Explicitly allow an unrecognised non-empty database"
    )
    install.add_argument("--admin-email")
    install.add_argument("--admin-password")
    install.add_argument("--database-timeout", type=int, default=60)
    install.set_defaults(func=command_install)

    upgrade = commands.add_parser("upgrade", allow_abbrev=False, help="Safely upgrade to the checked-out release")
    upgrade.add_argument("--dry-run", action="store_true")
    upgrade.add_argument("--status", action="store_true")
    upgrade.add_argument(
        "--keep-local-changes",
        action="store_true",
        help="Keep your version of each page and handset process that both you and this release changed",
    )
    upgrade.add_argument("--target-version")
    upgrade.add_argument("--database-timeout", type=int, default=60)
    upgrade.set_defaults(func=command_upgrade)

    backup = commands.add_parser("backup", help="Create and verify a PostgreSQL backup")
    backup.add_argument("--output")
    backup.add_argument("--database-timeout", type=int, default=60)
    backup.set_defaults(func=command_backup)

    restore = commands.add_parser("restore", allow_abbrev=False, help="Restore a verified backup")
    restore.add_argument("backup")
    restore.add_argument("--confirm", action="store_true")
    restore.add_argument("--verify-only", action="store_true")
    restore.add_argument("--database-timeout", type=int, default=60)
    restore.set_defaults(func=command_restore)

    doctor = commands.add_parser("doctor", help="Check single-server production readiness")
    doctor.set_defaults(func=command_doctor, timeout=15, clear_maintenance=False)

    health = commands.add_parser("health", help="Wait for required service health checks")
    health.add_argument("--timeout", type=int, default=120)
    health.add_argument(
        "--clear-maintenance",
        action="store_true",
        help="Disable maintenance mode only after every health check passes",
    )
    health.set_defaults(func=command_health)
    return root


def main() -> None:
    args = parser().parse_args()
    try:
        args.func(args)
    except (LifecycleError, psycopg2.Error, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
