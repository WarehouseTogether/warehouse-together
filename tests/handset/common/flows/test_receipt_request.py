import asyncio
import importlib
import json
from unittest.mock import AsyncMock, patch
from uuid import UUID

import aiohttp
import pytest

from Handset.Common.Flows import receipt_request as module


class Response:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self):
        if isinstance(self.body, BaseException):
            raise self.body
        return self.body

    async def text(self):
        return self.body if isinstance(self.body, str) else json.dumps(self.body)


class Session:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        outcome = next(self.outcomes)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def isolated_receiving(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("WT_RECEIPT_JOURNAL", str(tmp_path / "receipts.sqlite3"))
    with patch.object(module.asyncio, "sleep", AsyncMock()):
        yield
    assert not list(tmp_path.rglob("*.sqlite3"))


def test_success_returns_receipts_and_new_confirmation_gets_new_key():
    async def run():
        result = {"data": [{"id": "receipt-1"}]}
        session = Session([Response(201, result), Response(201, result)])
        with patch.object(module, "handset_session", return_value=session):
            assert await module.submit_receipt("token", {"quantity": 2}, user_id=42) == result
            await module.submit_receipt("token", {"quantity": 2}, user_id=42)
        keys = [call[1]["headers"]["Idempotency-Key"] for call in session.calls]
        assert len(keys) == 2
        assert UUID(keys[0]) != UUID(keys[1])
        assert all(url == f"{module.API_BASE_URL}/receipts" for url, _ in session.calls)
        assert all(args["headers"]["X-Handset-Token"] == "token" for _, args in session.calls)
        module.asyncio.sleep.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("failure", [
    aiohttp.ClientConnectionError(),
    asyncio.TimeoutError(),
    Response(503, {"message": "Service unavailable"}),
    Response(201, json.JSONDecodeError("Incomplete response", "", 0)),
    Response(201, {"data": "invalid"}),
])
def test_uncertain_response_retries_same_key_and_payload(failure):
    async def run():
        result = {"data": [{"id": "receipt-1"}]}
        payload = {"receipt_type": "ASN", "container": "LPN-1", "location": "INB"}
        session = Session([failure, Response(201, result)])
        with patch.object(module, "handset_session", return_value=session):
            assert await module.submit_receipt("token", payload, user_id=42) == result
        assert len(session.calls) == 2
        assert session.calls[0] == session.calls[1]
        assert session.calls[0][1]["json"] == payload
        module.asyncio.sleep.assert_awaited_once()

    asyncio.run(run())


@pytest.mark.parametrize("failure, message", [
    (aiohttp.ClientConnectionError(), "Receipt confirmation was not received"),
    (asyncio.TimeoutError(), "Receipt confirmation was not received"),
    (Response(201, aiohttp.ClientPayloadError()), "Receipt confirmation was not received"),
    (Response(201, json.JSONDecodeError("Incomplete", "", 0)), "Receipt confirmation was not received"),
    (Response(201, UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")), "Receipt confirmation was not received"),
    (Response(201, None), "Receipt confirmation was not received"),
    (Response(201, {}), "Receipt confirmation was not received"),
    (Response(201, {"data": None}), "Receipt confirmation was not received"),
    (Response(500, {"message": "Server error"}), "Server error"),
    (Response(503, "Service unavailable"), "Service unavailable"),
])
def test_retries_are_bounded_and_end_in_error(failure, message):
    async def run():
        session = Session([failure, failure, failure])
        with patch.object(module, "handset_session", return_value=session) as factory:
            with pytest.raises(ValueError, match=message):
                await module.submit_receipt("token", {"quantity": 2}, user_id=42)
        assert len(session.calls) == 3
        assert session.calls[0] == session.calls[1] == session.calls[2]
        assert module.asyncio.sleep.await_count == 2
        assert factory.call_args.kwargs["timeout"].total <= 10

    asyncio.run(run())


@pytest.mark.parametrize("status", [400, 401, 403, 409, 422])
def test_explicit_api_error_is_shown_without_retry(status):
    async def run():
        session = Session([Response(status, {"message": "Request rejected", "errors": {"receipt": "Receipt is not allowed"}})])
        with patch.object(module, "handset_session", return_value=session):
            with pytest.raises(ValueError, match="Receipt is not allowed"):
                await module.submit_receipt("token", {"quantity": 2}, user_id=42)
        assert len(session.calls) == 1
        module.asyncio.sleep.assert_not_awaited()

    asyncio.run(run())


def test_restart_does_not_save_replay_or_block_another_receipt(tmp_path):
    async def run():
        session = Session([asyncio.TimeoutError() for _ in range(3)])
        with patch.object(module, "handset_session", return_value=session):
            with pytest.raises(ValueError, match="Receipt confirmation"):
                await module.submit_receipt("token", {"quantity": 2}, user_id=42)
        old_key = session.calls[0][1]["headers"]["Idempotency-Key"]
        importlib.reload(module)
        assert not list(tmp_path.iterdir())
        next_session = Session([Response(201, {"data": [{"id": "new-receipt"}]})])
        with patch.object(module, "handset_session", return_value=next_session):
            await module.submit_receipt("new-token", {"quantity": 3}, user_id=42)
        assert len(next_session.calls) == 1
        assert next_session.calls[0][1]["json"] == {"quantity": 3}
        assert next_session.calls[0][1]["headers"]["Idempotency-Key"] != old_key

    asyncio.run(run())


def test_cancellation_is_not_retried_or_converted_to_receipt_error():
    async def run():
        session = Session([asyncio.CancelledError()])
        with patch.object(module, "handset_session", return_value=session):
            with pytest.raises(asyncio.CancelledError):
                await module.submit_receipt("token", {"quantity": 2}, user_id=42)
        assert len(session.calls) == 1
        module.asyncio.sleep.assert_not_awaited()

    asyncio.run(run())


@pytest.mark.parametrize("token, user_id", [(None, 42), ("", 42), ("token", None)])
def test_unsigned_operator_cannot_submit(token, user_id):
    with patch.object(module, "handset_session") as factory:
        with pytest.raises(ValueError, match="Sign in"):
            asyncio.run(module.submit_receipt(token, {"quantity": 2}, user_id=user_id))
    factory.assert_not_called()
