import socket
from types import SimpleNamespace

import pytest

from Scheduler.port_guard import assert_port_available, find_port_owner_pids


def _runner(*, stdout="", returncode=0):
    def run(command, **kwargs):
        assert command[:2] == ["lsof", "-ti"]
        assert kwargs == {"capture_output": True, "text": True, "check": False}
        return SimpleNamespace(stdout=stdout, returncode=returncode)

    return run


def test_find_port_owners_is_read_only_and_deduplicates(monkeypatch):
    monkeypatch.setattr("Scheduler.port_guard.os.getpid", lambda: 100)

    owners = find_port_owner_pids(
        5001,
        runner=_runner(stdout="100\n222\n222\ninvalid\n333\n"),
    )

    assert owners == [222, 333]


def test_assert_port_available_fails_without_killing_owner():
    with pytest.raises(RuntimeError, match="already in use.*222"):
        assert_port_available(5001, runner=_runner(stdout="222\n"))


def test_assert_port_available_accepts_unused_port():
    assert_port_available(5001, runner=_runner(returncode=1))


def test_port_check_works_without_lsof():
    def missing(*args, **kwargs):
        raise FileNotFoundError("lsof")

    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        with pytest.raises(RuntimeError, match="already in use"):
            assert_port_available(port, runner=missing)
    assert_port_available(port, runner=missing)
