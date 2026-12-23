"""Instrument shared HTTP transport, including calls in individual workflows."""
import time
from uuid import uuid4

import aiohttp

from Handset_Server.diagnostics import active_client, sanitize


def handset_session(*args, **kwargs):
    trace = aiohttp.TraceConfig()

    async def start(session, context, params):
        client = active_client.get()
        if client is None:
            return
        client.check_control()
        context.client = client
        context.started = time.monotonic()
        context.request_id = uuid4().hex
        context.operation_key = params.headers.get("Idempotency-Key") or context.request_id
        context.mutates = params.method not in {"GET", "HEAD", "OPTIONS"}
        params.headers["X-Request-Id"] = context.request_id
        context.info = {"request_id": context.request_id, "method": params.method, "url": str(params.url),
                        "idempotency_key": params.headers.get("Idempotency-Key")}
        client.record("request_started", context.info)

    async def chunk(session, context, params):
        client = getattr(context, "client", None)
        if client and client.trace and client.trace.debug_until > time.time() and len(params.chunk) <= 16000:
            import json
            try:
                payload = json.loads(params.chunk)
            except (ValueError, UnicodeDecodeError):
                return
            client.record("request_payload", {"request_id": context.request_id, "payload": sanitize(payload)})

    async def end(session, context, params):
        client = getattr(context, "client", None)
        if client is None:
            return
        response = params.response
        info = {**context.info, "status": response.status, "duration_ms": round((time.monotonic() - context.started) * 1000),
                "outcome": "http_success" if response.status < 400 else "unknown" if response.status >= 500 else "rejected"}
        if client.trace and context.mutates:
            if response.status >= 500:
                client.trace.unknown_operations[context.operation_key] = info
            elif response.status < 400:
                client.trace.unknown_operations.pop(context.operation_key, None)
        if response.content_type == 'application/json' and response.content_length is not None and response.content_length <= 16000:
            try:
                body = await response.json()
                if client.trace and client.trace.debug_until > time.time():
                    info['response'] = sanitize(body)
                elif isinstance(body, dict):
                    info['message'] = body.get('message')
                    rows = body.get('data', body)
                    if isinstance(rows, dict):
                        info['result_ids'] = {key: value for key, value in rows.items()
                                              if key == 'id' or key.endswith('_id')}
                    elif isinstance(rows, list):
                        info['result_ids'] = [row.get('id') for row in rows[:50] if isinstance(row, dict) and 'id' in row]
            except Exception:
                if client.trace and context.mutates:
                    client.trace.unknown_operations[context.operation_key] = {**info, 'outcome': 'unknown', 'error': 'Response body could not be read'}
                info['outcome'] = 'unknown'
        # A successful HTTP status is evidence of acknowledgement, not independent
        # proof of a database commit. X-Request-Id links it to inventory auditing.
        client.record("request_finished", info, "error" if response.status >= 400 else "info")

    async def failed(session, context, params):
        client = getattr(context, "client", None)
        if client is None:
            return
        info = {**context.info, "outcome": "unknown", "error": str(params.exception),
                "duration_ms": round((time.monotonic() - context.started) * 1000)}
        if client.trace and context.mutates:
            client.trace.unknown_operations[context.operation_key] = info
        client.record("request_failed", info, "error")

    trace.on_request_start.append(start)
    trace.on_request_chunk_sent.append(chunk)
    trace.on_request_end.append(end)
    trace.on_request_exception.append(failed)
    kwargs["trace_configs"] = [*kwargs.get("trace_configs", []), trace]
    kwargs.setdefault("timeout", aiohttp.ClientTimeout(total=60))
    return aiohttp.ClientSession(*args, **kwargs)
