"""Administrator observation and cooperative recovery of individual sessions."""
import asyncio
import os
import time

import aiohttp
from aiohttp import web
from itsdangerous import BadData

from Handset_Server.diagnostics import credential_hash
from Handset_Server.support_auth import sign, verify


def install_support(app, *, clients, sessions, sio, get_store, restart, cancel_cleanup, app_base_url):
    viewed = {}

    async def recover(client, action, actor):
        trace = client.trace
        try:
            if client.task and not client.task.done():
                try:
                    await asyncio.shield(client.task)
                except asyncio.CancelledError:
                    if not client.task.done():
                        raise
            if trace.unknown_operations:
                raise ValueError("A warehouse request has an unknown outcome. Check the recorded request IDs against warehouse transactions before recovery.")
            payload = {"session_id": trace.id, "user_id": client.user["id"],
                       "credential_hash": credential_hash(client.handset_token), "actor_id": actor,
                       "command_id": trace.last_command['id'], 'end_session': action == 'end'}
            token = sign(os.getenv("SECRET_KEY"), "recover", payload)
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
                async with http.post(f"{app_base_url}/handset/sessions/recovery",
                                     headers={"X-Handset-Support": token}) as response:
                    data = await response.json()
                    if response.status != 200:
                        raise ValueError(data.get("message", "Operator ownership could not be released"))
            trace.recovery_error = None
            trace.record("recovery_completed", {"actor_id": actor, "action": action, **data})
            if action == "end":
                await asyncio.to_thread(get_store().revoke, client.handset_token)
                trace.status, trace.connected = "ended", False
                trace.record("session_ended", {"actor_id": actor})
                cancel_cleanup(client.handset_token)
                clients.pop(client.sid, None)
                sessions.pop(client.handset_token, None)
                await sio.emit("session_ended", {"message": "An administrator ended this handset session. Please sign in again."}, room=client.sid)
                await sio.disconnect(client.sid)
            else:
                trace.status = "active" if trace.connected else "disconnected"
                client.reset_requested = False
                client.pending_request = None
                trace.record("session_reset", {"actor_id": actor})
                client.task = asyncio.create_task(restart(client))
        except Exception as exc:
            trace.status = "recovery_required"
            trace.recovery_error = str(exc)
            trace.record("recovery_failed", {"actor_id": actor, "error": str(exc)}, "error")

    async def support(request):
        try:
            payload = verify(os.getenv("SECRET_KEY"), "control", request.headers.get("X-Handset-Support", ""))
        except BadData:
            raise web.HTTPForbidden()
        store = get_store()
        action = payload.get("action")
        actor = payload.get("actor_id")
        if not isinstance(actor, int):
            raise web.HTTPForbidden()
        if action == "list":
            data = await asyncio.to_thread(store.list_sessions, str(payload.get("search", ""))[:200])
            live = {c.trace.id: c.trace.snapshot() for c in clients.values() if c.trace}
            rows = {row["id"]: live.get(row["id"], row) for row in data}
            for sid, row in live.items():
                if str(payload.get("search", "")).lower() in f"{row['username']} {row['user_id']} {row['title']} {sid}".lower():
                    rows[sid] = row
            return web.json_response({"sessions": sorted(rows.values(), key=lambda row: row["updated_at"], reverse=True)[:100],
                                      "recording_error": store.error, "recording_dropped": store.dropped})
        sid = payload.get("session_id")
        client = next((c for c in clients.values() if c.trace and c.trace.id == sid), None)
        if action == "detail":
            before = payload.get("before")
            if before is not None and (type(before) is not int or before < 1):
                raise web.HTTPBadRequest()
            detail = await asyncio.to_thread(store.detail, sid, before)
            if detail is None and client:
                detail = {"session": client.trace.snapshot(), "events": [], "has_older": False}
            if detail is None:
                raise web.HTTPNotFound()
            if client:
                detail["session"] = client.trace.snapshot()
                key = (sid, actor)
                if time.time() - viewed.get(key, 0) > 300:
                    client.record("support_viewed", {"actor_id": actor})
                    viewed[key] = time.time()
            return web.json_response(detail)
        if client is None:
            previous = await asyncio.to_thread(store.detail, sid, None, 1)
            if previous and previous['session'].get('last_command') == {'id': payload.get('command_id'), 'action': action}:
                return web.json_response({'session': previous['session']})
            return web.json_response({"message": "This session is no longer running."}, status=409)
        trace = client.trace
        if action == 'recovery_state':
            ready = (client.reset_requested and trace.status == 'resetting' and not trace.unknown_operations
                     and (client.task is None or client.task.done())
                     and trace.last_command and trace.last_command['id'] == payload.get('command_id'))
            return web.json_response({'ready': bool(ready)}, status=200 if ready else 409)
        if action in {"debug_on", "debug_off"}:
            trace.debug_until = time.time() + 900 if action == "debug_on" else 0
            trace.record("diagnostics_changed", {"actor_id": actor, "debug_until": trace.debug_until})
            return web.json_response({"session": trace.snapshot()})
        if action not in {"reset", "end"}:
            raise web.HTTPBadRequest()
        command_id = payload.get("command_id")
        if not isinstance(command_id, str) or len(command_id) > 80 or not command_id:
            raise web.HTTPBadRequest()
        commands = getattr(client, "support_commands", None)
        if commands is None:
            commands = client.support_commands = {}
        if command_id in commands:
            if commands[command_id] != action:
                return web.json_response({"message": "Command ID was already used for another action."}, status=409)
            return web.json_response({"session": trace.snapshot()}, status=202)
        if client.recovery_task and not client.recovery_task.done():
            return web.json_response({"message": "Recovery is already in progress."}, status=409)
        if len(commands) >= 1000:
            return web.json_response({"message": "Session command limit reached; end and reopen the session."}, status=409)
        review = payload.get('outcome_review')
        if trace.unknown_operations and review:
            if not isinstance(review, str) or not 10 <= len(review.strip()) <= 2000:
                return web.json_response({'message': 'Describe how the uncertain transactions were checked (10–2000 characters).'}, status=400)
            trace.record('outcomes_reviewed', {'actor_id': actor, 'review': review.strip(), 'operations': list(trace.unknown_operations.values())})
            trace.unknown_operations.clear()
        commands[command_id] = action
        trace.last_command = {'id': command_id, 'action': action}
        trace.status = "resetting"
        trace.recovery_error = None
        client.request_reset()
        trace.record("recovery_requested", {"actor_id": actor, "action": action, "command_id": command_id})
        client.recovery_task = asyncio.create_task(recover(client, action, actor))
        return web.json_response({"session": trace.snapshot()}, status=202)

    app.router.add_post("/support", support)
