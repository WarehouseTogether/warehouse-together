import os
from pathlib import Path
import subprocess
import sys


def test_seed_help_runs_outside_repository(tmp_path):
    script = Path(__file__).with_name("seed_representative_data.py")
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, str(script.resolve()), "--help"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "--verify" in result.stdout
