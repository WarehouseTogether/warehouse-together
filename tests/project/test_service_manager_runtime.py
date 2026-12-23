"""Exercise launcher bootstrap without starting services or touching live ports."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

import pytest


@pytest.fixture
def launcher(tmp_path):
    project = tmp_path / "project with spaces"
    project.mkdir()
    script = project / "run.py"
    shutil.copyfile(Path(__file__).resolve().parents[2] / "run.py", script)
    # Stop at the first dependency import, after the real exec bootstrap.
    textual = project / "textual"
    textual.mkdir()
    (textual / "__init__.py").write_text(
        "import json, os, sys\n"
        "print('RUNTIME:' + json.dumps({'prefix': sys.prefix, 'executable': sys.executable, "
        "'args': sys.argv[1:], 'cwd': os.getcwd(), 'virtualenv': os.getenv('VIRTUAL_ENV')}))\n"
        "raise SystemExit(0)\n",
        encoding="utf-8",
    )
    return script


def _launch(script, interpreter):
    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        [str(interpreter), str(script), "argument with spaces"],
        cwd=script.parent.parent,
        env=env,
        text=True,
        capture_output=True,
        timeout=15,
    )


def _runtime(result):
    assert result.returncode == 0, result.stderr
    line = next(line for line in result.stdout.splitlines() if line.startswith("RUNTIME:"))
    return json.loads(line.removeprefix("RUNTIME:"))


@pytest.mark.parametrize("already_selected", [False, True])
def test_launcher_uses_project_virtualenv_before_dependencies(launcher, already_selected):
    virtualenv = launcher.parent / ".venv"
    venv.EnvBuilder(with_pip=False).create(virtualenv)
    executable = virtualenv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    result = _launch(launcher, executable if already_selected else sys.executable)
    runtime = _runtime(result)
    assert Path(runtime["prefix"]).resolve() == virtualenv.resolve()
    assert Path(runtime["executable"]) == executable
    assert runtime["args"] == ["argument with spaces"]
    assert Path(runtime["cwd"]).resolve() == launcher.parent.parent.resolve()
    if already_selected:
        assert "Using project Python:" not in result.stdout
    else:
        assert Path(runtime["virtualenv"]) == virtualenv
        assert result.stdout.count("Using project Python:") == 1


def test_launcher_preserves_current_runtime_without_project_virtualenv(launcher):
    runtime = _runtime(_launch(launcher, sys.executable))
    assert Path(runtime["prefix"]).resolve() == Path(sys.prefix).resolve()


def test_launcher_rejects_incomplete_project_virtualenv(launcher):
    (launcher.parent / ".venv").mkdir()
    result = _launch(launcher, sys.executable)
    assert result.returncode != 0
    assert "Project virtual environment is incomplete" in result.stderr
    assert "RUNTIME:" not in result.stdout
