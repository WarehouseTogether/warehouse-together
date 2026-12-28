"""A throwaway warehouse: its own PostgreSQL server, the current schema, the supplied pages and the demo data.

Everything lives in one folder and is thrown away afterwards. Nothing here reads
the project's own database settings, so a run cannot touch a real warehouse.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
NAME = "agent_sim"


def _programs():
    """The folder holding initdb and pg_ctl, which are often not on the PATH."""
    found = shutil.which("initdb")
    places = [Path(found).parent] if found else []
    for pattern in ("/opt/homebrew/opt/postgresql@*/bin", "/usr/local/opt/postgresql@*/bin", "/usr/lib/postgresql/*/bin"):
        places += sorted(Path("/").glob(pattern.lstrip("/")), reverse=True)
    for place in places:
        if (place / "initdb").exists() and (place / "pg_ctl").exists():
            return place
    sys.exit("PostgreSQL server programs (initdb, pg_ctl) were not found. Install PostgreSQL 16 or later.")


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def settings(port, web_port):
    """Environment for the application. Set before it is imported, and wins over any .env file."""
    secret = secrets.token_hex(16)
    return {
        "DATABASE_USER": NAME, "DATABASE_PASSWORD": "unused", "DATABASE_HOST": "127.0.0.1",
        "DATABASE_PORT": str(port), "DATABASE_NAME": NAME,
        "SECRET_KEY": secret, "SECURITY_PASSWORD_SALT": secret, "SCHEDULER_API_KEY": secret, "WAREHOUSE_API_KEY": secret,
        "WEB_BASE_URL": f"http://127.0.0.1:{web_port}", "WAREHOUSE_BASE_URL": f"http://127.0.0.1:{web_port}",
        "WEB_APP_PORT": str(web_port),
        "RATELIMIT_STORAGE_URI": "memory://", "WT_DEMO_MODE": "1", "LC_ALL": "en_US.UTF-8",
    }


def _build(env, log):
    def run(*command, cwd=ROOT, text=None):
        with open(log, "a", encoding="utf-8") as out:
            done = subprocess.run([sys.executable, "-W", "ignore", *command], cwd=cwd, env=env, stdout=out, stderr=out,
                                  input=text, text=True)
        if done.returncode:
            # The folder is about to go, so show why.
            sys.exit("Could not build the test warehouse.\n" + Path(log).read_text(encoding="utf-8")[-3000:])

    # The same steps, in the same order, as "warehouse-together install" on an empty database.
    env = {**env, "WT_CATALOG_BOOTSTRAP": "1", "PYTHONPATH": str(ROOT)}
    run("-m", "Web.page_system.catalog", "bootstrap-fresh-db")
    run("-m", "Web.page_system.catalog", "sync", "--apply", "--quiet")
    run("-m", "process_catalog", "sync", "--apply", "--quiet", cwd=ROOT / "Handset_Server")
    run("-m", "deployment.engine_setup", "sync", "--apply", "--quiet")
    run("-m", "provision_admin", "--email", "admin@agent-sim.test", "--password-stdin", cwd=ROOT / "Web",
        text=secrets.token_hex(16) + "\n")
    run("-m", "deployment.demo")


@contextmanager
def warehouse():
    """Build the warehouse and point this process at it. Always new, because the demo dates are relative to today."""
    if "Web.app" in sys.modules:
        raise RuntimeError("Start the test warehouse before importing the application.")
    programs = _programs()
    home = Path(tempfile.mkdtemp(prefix="agent-sim-"))
    data, log = home / "pg", home / "build.log"
    env = {**os.environ, **settings(_free_port(), _free_port())}
    control = [str(programs / "pg_ctl"), "-D", str(data)]
    subprocess.run([str(programs / "initdb"), "-D", str(data), "-U", NAME, "-A", "trust", "-E", "UTF8"],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    # Loopback only, and no socket file, whose path can be too long.
    options = f"-p {env['DATABASE_PORT']} -c listen_addresses=127.0.0.1 -c unix_socket_directories='' -c fsync=off"
    subprocess.run([*control, "-w", "-l", str(home / "postgres.log"), "-o", options, "start"],
                   check=True, env=env, stdout=subprocess.DEVNULL)
    try:
        print("Building the test warehouse. This takes about half a minute.", flush=True)
        subprocess.run([str(programs / "createdb"), "-h", "127.0.0.1", "-p", env["DATABASE_PORT"], "-U", NAME, NAME],
                       check=True, env=env)
        _build(env, log)
        os.environ.update(env)
        yield
    finally:
        subprocess.run([*control, "-m", "fast", "-w", "stop"], env=env, stdout=subprocess.DEVNULL)
        shutil.rmtree(home, ignore_errors=True)
