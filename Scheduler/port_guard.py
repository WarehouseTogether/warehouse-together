"""Non-destructive scheduler daemon port checks."""

from __future__ import annotations

import os
import socket
import subprocess
from typing import Callable, List


def find_port_owner_pids(
    port: int,
    *,
    runner: Callable = subprocess.run,
) -> List[int]:
    """Return other process IDs listening on ``port`` without changing them."""
    result = runner(
        ["lsof", "-ti", f":{int(port)}"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []

    owners = []
    for value in result.stdout.splitlines():
        try:
            pid = int(value.strip())
        except (TypeError, ValueError):
            continue
        if pid != os.getpid():
            owners.append(pid)
    return sorted(set(owners))


def assert_port_available(port: int, *, runner: Callable = subprocess.run) -> None:
    """Fail safely when another process owns the scheduler port."""
    try:
        owners = find_port_owner_pids(port, runner=runner)
    except FileNotFoundError:
        # The container image has no lsof, so check whether anything answers instead.
        with socket.socket() as probe:
            probe.settimeout(1)
            if probe.connect_ex(("127.0.0.1", int(port))) == 0:
                raise RuntimeError(f"Scheduler port {int(port)} is already in use.") from None
        return
    if owners:
        joined = ", ".join(str(pid) for pid in owners)
        raise RuntimeError(
            f"Scheduler port {int(port)} is already in use by process(es): {joined}. "
            "Stop the existing service or choose another SCHEDULER_DAEMON_PORT."
        )
