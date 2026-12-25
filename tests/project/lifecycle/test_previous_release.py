import subprocess

import pytest

from tests.project.lifecycle.previous_release import previous_release


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        identity = ["-c", "user.name=Test", "-c", "user.email=test@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *identity, *args], cwd=tmp_path, check=True, capture_output=True)

    def commit(version, *tags):
        (tmp_path / "VERSION").write_text(f"{version}\n")
        git("add", "-A")
        git("commit", "--allow-empty", "-m", version)
        for tag in tags:
            git("-c", "tag.gpgsign=false", "tag", tag)

    git("init")
    return tmp_path, commit


def test_upgrades_start_from_the_newest_earlier_release(repo):
    root, commit = repo
    commit("0.9.0", "v0.9.0")
    commit("0.10.0", "v0.10.0", "vnext")
    commit("1.0.0", "v1.0.0-rc.1")
    commit("1.0.0")
    assert previous_release(root) == "v0.10.0"

    # Publishing: the tag of this version is on this very commit.
    commit("1.0.0", "v1.0.0")
    assert previous_release(root) == "v0.10.0"

    # Work after the release, before and after VERSION is raised.
    commit("1.0.0")
    assert previous_release(root) == "v1.0.0"
    commit("1.0.1")
    assert previous_release(root) == "v1.0.0"

    # A fix to an older version never starts from a newer one.
    commit("0.10.1")
    assert previous_release(root) == "v0.10.0"


def test_missing_tags_are_an_error(repo):
    root, commit = repo
    commit("1.0.0", "v1.0.0")
    with pytest.raises(SystemExit, match="No earlier release"):
        previous_release(root)
