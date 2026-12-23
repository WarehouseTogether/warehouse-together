import subprocess
import tarfile
import time

from deployment import package_release


def git(root, *args, **env):
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True, env=env or None)


def commit(root, version, date):
    (root / "VERSION").write_text(f"{version}\n")
    git(root, "add", "-A")
    git(root, "commit", "-m", version, PATH="/usr/bin:/bin:/usr/local/bin", GIT_COMMITTER_DATE=f"{date} +0000")


def test_each_release_has_its_own_file_date(tmp_path):
    git(tmp_path, "init")
    commit(tmp_path, "0.1.0", 1_700_000_000)
    first = package_release.release_time(tmp_path)
    assert first == package_release.release_time(tmp_path) == 1_700_000_000

    # Same file sizes, so only the date tells Docker that VERSION has changed.
    commit(tmp_path, "0.2.0", 1_700_000_500)
    assert package_release.release_time(tmp_path) == 1_700_000_500

    (tmp_path / "VERSION").write_text("0.3.0\n")
    assert package_release.release_time(tmp_path) >= int(time.time()) - 5


def test_packaged_files_carry_the_release_date(tmp_path, monkeypatch):
    for name in ("VERSION", "warehouse-together", "app.py"):
        (tmp_path / name).write_text("0.1.0\n")
    monkeypatch.setattr(package_release, "ROOT", tmp_path)
    monkeypatch.setattr(package_release, "EXTRAS", set())
    monkeypatch.setattr(package_release, "release_time", lambda root: 1_700_000_000)
    names = ["VERSION", "warehouse-together", "Web/engine/allocation/opportunities.py", "gui/package-lock.json"]
    for name in names[2:]:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    monkeypatch.setattr(package_release, "release_files", lambda root: names)

    package_release.main()

    with tarfile.open(tmp_path / "output/warehouse-together-0.1.0-candidate.tar.gz") as archive:
        assert {member.mtime for member in archive} == {1_700_000_000}
