from datetime import datetime, timezone

import pytest

from warehouse_together import cli


def test_release_version_matches_semver_shape():
    parts = cli.release_version().split(".")
    assert len(parts) == 3
    assert all(part.isdigit() for part in parts)


def test_manifest_versions_are_present():
    manifests = (
        cli.ROOT / "Web/page_system/catalog/manifest.json",
        cli.ROOT / "Handset_Server/process_catalog/manifest.json",
        cli.ROOT / "deployment/engine_setup/manifest.json",
    )
    assert all(cli.manifest_version(path) != "unknown" for path in manifests)


def test_verify_backup_rejects_missing_file(tmp_path):
    with pytest.raises(cli.LifecycleError, match="does not exist or is empty"):
        cli.verify_backup(tmp_path / "missing.dump")


def test_every_lifecycle_command_parses():
    command_parser = cli.parser()
    assert command_parser.parse_args(["install", "--allow-existing"]).command == "install"
    assert command_parser.parse_args(["upgrade", "--dry-run"]).dry_run is True
    assert command_parser.parse_args(["backup"]).command == "backup"
    assert command_parser.parse_args(["restore", "x.dump", "--confirm"]).confirm is True
    assert command_parser.parse_args(["health", "--clear-maintenance"]).clear_maintenance is True


def test_current_status_separates_failed_attempt_from_successful_release(monkeypatch, tmp_path):
    class Cursor:
        def __init__(self):
            self.rows = iter(
                [
                    ("alembic_version",),
                    ("20260719_120001",),
                    ("deployment_history",),
                    (
                        "0.2.0",
                        "upgrade",
                        "failed",
                        datetime(2026, 7, 20, 9, 30, tzinfo=timezone.utc),
                        "/backups/pre-0.2.0.dump",
                    ),
                    ("0.1.0",),
                ]
            )

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, *_args, **_kwargs):
            return None

        def fetchone(self):
            return next(self.rows)

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def cursor(self):
            return Cursor()

    config = cli.DatabaseConfig("db", 5432, "warehouse", "user", "password")
    monkeypatch.setattr(cli.DatabaseConfig, "connect", lambda self, database=None: Connection())
    monkeypatch.setattr(cli, "MAINTENANCE_FILE", tmp_path / "maintenance")

    status = cli.current_status(config)

    assert status["current_version"] == "0.1.0"
    assert status["last_successful_version"] == "0.1.0"
    assert status["last_attempted_version"] == "0.2.0"
    assert status["last_operation"] == "upgrade"
    assert status["last_status"] == "failed"


def test_dump_version_checked_before_upgrade(monkeypatch):
    from types import SimpleNamespace

    connection = SimpleNamespace(server_version=160015)
    monkeypatch.setattr(cli, "run", lambda *a, **kw: SimpleNamespace(stdout="pg_dump (PostgreSQL) 15.9"))
    with pytest.raises(cli.LifecycleError, match="cannot back up PostgreSQL 16"):
        cli.check_dump_version(connection)
    connection.server_version = 150009
    cli.check_dump_version(connection)


def test_restore_preflight_has_no_side_effects_and_restore_is_atomic(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import MagicMock

    config = MagicMock()
    monkeypatch.setattr(cli.DatabaseConfig, "from_env", lambda: config)
    monkeypatch.setattr(cli, "wait_for_database", MagicMock())
    monkeypatch.setattr(cli, "verify_backup", MagicMock(return_value={}))
    monkeypatch.setattr(cli, "check_no_active_transactions", MagicMock())
    monkeypatch.setattr(cli, "check_restore_target", MagicMock(return_value=True))
    monkeypatch.setattr(cli, "check_dump_version", MagicMock())
    monkeypatch.setattr(cli, "check_disk_space", MagicMock())
    monkeypatch.setattr(cli, "create_backup", MagicMock())
    monkeypatch.setattr(cli, "upgrade_lock", lambda config: nullcontext())
    monkeypatch.setattr(cli, "set_maintenance", MagicMock())
    monkeypatch.setattr(cli, "record_history", MagicMock())
    monkeypatch.setattr(cli, "run", MagicMock())
    args = cli.parser().parse_args(["restore", "test.dump", "--verify-only"])
    cli.command_restore(args)
    cli.set_maintenance.assert_not_called()
    cli.run.assert_not_called()
    cli.create_backup.assert_not_called()
    args.verify_only = False
    with pytest.raises(cli.LifecycleError, match="--confirm"):
        cli.command_restore(args)
    args.confirm = True
    cli.command_restore(args)
    cli.create_backup.assert_called_once_with(config)
    assert "--single-transaction" in cli.run.call_args.args[0]


def test_fresh_scheduler_key_authenticates_without_admin_rights(monkeypatch):
    from flask import Flask
    from unittest.mock import MagicMock
    from Web import provision_admin
    from Web.api import auth_utils
    from Web.database import db

    session = MagicMock()
    monkeypatch.setattr(db, "session", session)
    session.query.return_value.filter_by.return_value.first.return_value = None
    monkeypatch.setenv("SCHEDULER_API_KEY", "test-installation-secret")
    provision_admin.provision_scheduler()
    key = session.add.call_args.args[0]
    assert "admin:read" not in key.scopes and "admin:write" not in key.scopes
    session.query.return_value.filter_by.return_value.first.return_value = key
    provision_admin.provision_scheduler()
    session.add.assert_called_once()
    model = MagicMock()
    model.query.filter_by.return_value = [key]
    monkeypatch.setattr(auth_utils, "APIKey", model)
    app = Flask(__name__)
    for method, url in [
        ("POST", "/api/allocations/executions"),
        ("GET", "/api/lifecycle/diagnose/waves/1"),
        ("POST", "/api/tasks"),
        ("POST", "/api/replenishments/generate-min-max"),
    ]:
        with app.test_request_context(url, method=method, headers={"X-API-Key": "test-installation-secret"}):
            assert auth_utils.validate_session_or_api_key()
    key.is_active = False
    with pytest.raises(RuntimeError, match="disabled"):
        provision_admin.provision_scheduler()


def test_deployment_wrapper_install_and_restore(tmp_path, monkeypatch):
    import os
    import shutil
    import subprocess

    wrapper = tmp_path / "warehouse-together"
    shutil.copy(cli.ROOT / wrapper.name, wrapper)
    shutil.copy(cli.ROOT / ".env.example", tmp_path)
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\necho "$*" >> calls\ncase "$*" in *bad.dump*) exit 1;; esac\n')
    docker.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")

    def invoke(*args, success=True):
        calls = tmp_path / "calls"
        calls.write_text("")
        result = subprocess.run([str(wrapper), *args], cwd=tmp_path, capture_output=True, text=True)
        assert (result.returncode == 0) == success, result.stderr
        return calls.read_text()

    assert "lifecycle install\n" in invoke("install", "--generate-secrets")
    for options, success in [
        (["good.dump", "--verify-only"], True),
        (["good.dump", "--help"], True),
        (["good.dump"], False),
        (["bad.dump", "--confirm"], False),
    ]:
        calls = invoke("restore", *options, success=success)
        assert "stop web" not in calls and "lifecycle health" not in calls

    calls = invoke("restore", "good.dump", "--confirm")
    assert calls.index("--verify-only") < calls.index("stop web") < calls.index("restore good.dump --confirm\n")
    assert "lifecycle health" in calls

    for flag in ("--help", "--dry-run", "--status"):
        calls = invoke("upgrade", flag)
        assert "stop web" not in calls and "lifecycle health" not in calls
    calls = invoke("upgrade")
    assert (
        calls.index("upgrade --dry-run")
        < calls.index("stop web scheduler handset")
        < calls.index("lifecycle upgrade\n")
    )
    assert calls.index("--force-recreate") < calls.index("health --timeout")


def test_production_configuration_checks_do_not_disclose_secrets():
    env = {
        "WEB_BASE_URL": "https://wms.example.org",
        "HANDSET_ALLOWED_ORIGINS": "https://wms.example.org",
        "PROXY_HOPS": "1",
        "WT_ADMIN_EMAIL": "ops@example.org",
        "DATABASE_PASSWORD": "a" * 32,
        "SECRET_KEY": "b" * 32,
        "SECURITY_PASSWORD_SALT": "c" * 32,
        "SCHEDULER_API_KEY": "d" * 32,
    }
    assert cli.production_issues(env) == []
    env.update(WT_WEB_WORKERS="2", SESSION_COOKIE_SECURE="false", SECRET_KEY=env["DATABASE_PASSWORD"])
    issues = cli.production_issues(env)
    assert len(issues) == 3
    assert env["SECRET_KEY"] not in str(issues)


def test_existing_archive_or_metadata_never_overwritten(tmp_path):
    path = tmp_path / "warehouse.dump"
    for candidate in (path, tmp_path / "warehouse.dump.json"):
        candidate.write_text("existing")
        with pytest.raises(cli.LifecycleError, match="already exists"):
            cli.create_backup(None, str(path))
        assert candidate.read_text() == "existing"
        candidate.unlink()


def test_backup_before_an_upgrade_is_named_after_the_release_that_can_restore_it(tmp_path, monkeypatch):
    def write(config, path):
        path.write_text("dump")
        (path.parent / f"{path.name}.json").write_text("{}")

    monkeypatch.setattr(cli, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(cli, "_write_backup", write)
    monkeypatch.setattr(cli, "verify_backup", lambda path, config: {})
    monkeypatch.setattr(cli, "release_version", lambda: "1.0.0")
    for status, version in (({"current_version": "0.3.1"}, "0.3.1"), ({}, "1.0.0")):
        monkeypatch.setattr(cli, "current_status", lambda config: status)
        assert cli.create_backup(None).name.startswith(f"warehouse-together-{version}-")


def test_recovery_requires_matching_schema():
    with pytest.raises(cli.LifecycleError, match="matching release"):
        cli.check_restore_target(None, dict(release_version=cli.release_version(), schema_version="previous"))


def test_health_never_clears_maintenance_for_wrong_version(monkeypatch):
    from unittest.mock import MagicMock
    import io

    monkeypatch.setattr(cli, "urlopen", lambda *a, **kw: health_response())

    def health_response():
        response = io.BytesIO(b'{"status":"ok","database":"ok","version":"old"}')
        response.status = 200
        return response

    monkeypatch.setattr(cli, "set_maintenance", MagicMock())
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(cli.time, "monotonic", MagicMock(side_effect=[0, 1, 3]))
    with pytest.raises(cli.LifecycleError, match="Unexpected database or release"):
        cli.command_health(cli.parser().parse_args(["health", "--clear-maintenance", "--timeout", "2"]))
    cli.set_maintenance.assert_not_called()


def test_scheduled_backup_only_copies_a_completed_pair(tmp_path, monkeypatch):
    import os
    import shutil
    import subprocess

    deployment = tmp_path / "deployment"
    deployment.mkdir()
    script = deployment / "backup-offsite"
    shutil.copy(cli.ROOT / "deployment" / script.name, script)
    (tmp_path / "backups").mkdir()
    wrapper = tmp_path / "warehouse-together"
    wrapper.write_text('#!/bin/sh\nname=.${3}\necho dump > "$name"\n[ -n "$FAIL" ] || echo meta > "$name.json"\n')
    wrapper.chmod(0o700)
    restic = tmp_path / "restic"
    restic.write_text('#!/bin/sh\necho "$*" > copied\n')
    restic.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("RESTIC_REPOSITORY", "test")
    monkeypatch.setenv("RESTIC_PASSWORD_FILE", "test")
    monkeypatch.setenv("FAIL", "yes")
    assert subprocess.run([str(script)]).returncode != 0
    assert not (tmp_path / "copied").exists()
    monkeypatch.delenv("FAIL")
    subprocess.run([str(script)], check=True)
    args = (tmp_path / "copied").read_text().split()
    assert args[:3] == ["backup", "--tag", "warehouse-together"]
    assert len(args) == 5 and args[3].startswith("backups/scheduled-") and args[4] == args[3] + ".json"
