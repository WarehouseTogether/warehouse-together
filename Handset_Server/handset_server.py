import asyncio
import contextlib
import os
import aiohttp
from aiohttp import web, web_runner
import socketio

from bootstrap_env import load_project_env


load_project_env()

from Handset.Processes.Login import Login
from Handset.Common.UserMenu import user_menu
from Handset.Common.ProcessManager import call_process_install
from ClientManager import ClientManager, LaunchInstall, SessionReset
from Handset_Server.diagnostics import TraceStore, SessionTrace, active_client, install_logging
from Handset_Server.session_support import install_support
from runtime_config import (
    APP_BASE_URL,
    HANDSET_ALLOWED_ORIGINS,
    HANDSET_SERVER_HOST,
    HANDSET_SERVER_PORT,
    HANDSET_SOCKET_REQUIRE_TOKEN,
)

# Initialize centralized logging system
from Web.logging_config import init_service_logger, get_handset_logger

init_service_logger("handset")
install_logging()
logger = get_handset_logger(__name__)
logger.info("Starting Handset Server")
logger.info("Handset socket allowed origins: %s", HANDSET_ALLOWED_ORIGINS)

sio = socketio.AsyncServer(
    async_mode='aiohttp',
    cors_allowed_origins=HANDSET_ALLOWED_ORIGINS,
)
app = web.Application()
sio.attach(app)


async def health(_request):
    return web.json_response({'status': 'ok', 'clients': len(clients)})


app.router.add_get('/health', health)

clients = {}  # To store the state of each connected client
sessions = {}
disconnect_cleanup_tasks = {}
DISCONNECT_GRACE_SECONDS = int(os.environ.get("HANDSET_DISCONNECT_GRACE_SECONDS", "1800"))
trace_store = None


def get_trace_store():
    global trace_store
    if trace_store is None:
        trace_store = TraceStore()
    return trace_store


def _get_handset_token(auth):
    """Read the bearer token from the Socket.IO auth packet, never the URL."""
    if not isinstance(auth, dict):
        return None
    token = auth.get("handsetToken")
    if not isinstance(token, str):
        return None
    return token.strip() or None


async def _validate_handset_token(handset_token):
    if not handset_token:
        return None

    url = f"{APP_BASE_URL}/handset/user/self"
    timeout = aiohttp.ClientTimeout(total=5)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers={"X-Handset-Token": handset_token}) as response:
                if response.status == 200:
                    return await response.json()

                logger.warning(
                    "Rejected handset socket token: validation returned HTTP %s",
                    response.status,
                )
    except Exception:
        logger.exception("Unable to validate handset socket token")

    return None


def _cancel_disconnect_cleanup(session_id):
    if not session_id:
        return
    cleanup_task = disconnect_cleanup_tasks.pop(session_id, None)
    if cleanup_task and not cleanup_task.done():
        cleanup_task.cancel()


async def _cleanup_disconnected_client(session_id, sid):
    try:
        await asyncio.sleep(DISCONNECT_GRACE_SECONDS)
        if sessions.get(session_id) != sid:
            return

        client = clients.pop(sid, None)
        sessions.pop(session_id, None)
        disconnect_cleanup_tasks.pop(session_id, None)

        if client:
            if client.reset_requested:
                # Recovery owns this session until its operations have stopped.
                clients[sid] = client
                sessions[session_id] = sid
                return
            if client.future and not client.future.done():
                client.future.cancel()
            task = getattr(client, "task", None)
            if task and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            logger.info("Expired disconnected handset session")
            if client.trace:
                client.trace.status = 'expired'
                client.record('session_expired')
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Error cleaning disconnected handset session")


async def on_connect(sid, environ, auth=None):
    logger.info("Client connected: %s", sid)

    handset_token = _get_handset_token(auth)
    logger.info("Client connected with handset token present: %s", bool(handset_token))

    user = None
    if HANDSET_SOCKET_REQUIRE_TOKEN:
        user = await _validate_handset_token(handset_token)
        if not user:
            logger.warning("Rejecting handset socket %s because token validation failed", sid)
            return False

    store = get_trace_store()
    if handset_token and await asyncio.to_thread(store.is_revoked, handset_token):
        raise socketio.exceptions.ConnectionRefusedError('Session ended', {'message': 'An administrator ended this session. Please sign in again.', 'code': 'SESSION_ENDED'})
    if user and any(c.user and c.user.get('id') == user.get('id') and c.reset_requested for c in clients.values()):
        raise socketio.exceptions.ConnectionRefusedError('Recovery in progress', {'message': 'An administrator is recovering this session. Please wait.'})

    # A fresh sign-in rotates the bearer. Stop the old workflow before allowing
    # a second run for the same operator; retain that operator's work to resume.
    for previous in list(clients.values()):
        if user and previous.user and previous.user.get('id') == user.get('id') and previous.handset_token != handset_token:
            previous.request_reset()
            if previous.task and not previous.task.done():
                try:
                    await asyncio.shield(previous.task)
                except asyncio.CancelledError:
                    if not previous.task.done():
                        raise
            _cancel_disconnect_cleanup(previous.handset_token)
            clients.pop(previous.sid, None)
            sessions.pop(previous.handset_token, None)
            if previous.trace:
                previous.trace.status, previous.trace.connected = 'ended', False
                previous.record('session_replaced', {'reason': 'new_sign_in'})
            await sio.disconnect(previous.sid)

    _cancel_disconnect_cleanup(handset_token)

    # Check whether the authenticated handset session already exists.
    if handset_token in sessions and sessions[handset_token] in clients:
        old_sid = sessions[handset_token]
        # If the session already exists, replace the old connection with a new one
        logger.info("Reconnecting handset socket to existing session")
        client = clients.pop(old_sid)
        client.sid = sid
        client.handset_token = handset_token
        client.user = user
        if client.trace:
            client.trace.connected = True
            client.trace.status = 'active'
            client.record('reconnected')
        clients[sid] = client
        sessions[handset_token] = sid
        # Retire the previous transport explicitly; its disconnect callback must
        # not schedule cleanup for the session now owned by the new transport.
        if old_sid != sid:
            await sio.emit('error', {'message': 'This handset session was opened on another connection.'}, room=old_sid)
            await sio.disconnect(old_sid)
        if client.task is None or client.task.done():
            client.task = asyncio.create_task(main(client))
        else:
            await client.handle_reconnection(sid)
    else:
        # If the session doesn't exist, create a new client, add to dictionaries & start a new task
        client = ClientManager(sid, sio)
        client.handset_token = handset_token
        client.user = user
        client.trace = SessionTrace(client, store)
        client.record('session_started')
        clients[sid] = client
        if handset_token:
            sessions[handset_token] = sid
        client.task = asyncio.create_task(main(client))


async def on_disconnect(sid):
    logger.info("Client disconnected: %s", sid)
    client = clients.get(sid)
    if not client:
        return

    if client.trace:
        client.trace.connected = False
        if not client.reset_requested:
            client.trace.status = 'disconnected'
        client.record('disconnected')

    session_id = client.handset_token
    if not session_id:
        clients.pop(sid, None)
        if client.future and not client.future.done():
            client.future.cancel()
        task = getattr(client, "task", None)
        if task and not task.done():
            task.cancel()
        return

    _cancel_disconnect_cleanup(session_id)
    disconnect_cleanup_tasks[session_id] = asyncio.create_task(_cleanup_disconnected_client(session_id, sid))


async def _authorize_connected_client(client):
    """Recheck bearers on input so password changes also stop existing sockets."""
    if not HANDSET_SOCKET_REQUIRE_TOKEN:
        return True
    user = await _validate_handset_token(client.handset_token)
    if user and client.user and user.get('id') == client.user.get('id'):
        return True
    client.request_reset()
    await sio.emit('session_ended', {}, room=client.sid)
    await sio.disconnect(client.sid)
    return False


async def on_input_response(sid, data):
    client = clients.get(sid)
    if not client:
        logger.warning("Ignoring input_response from unknown handset socket %s", sid)
        return
    if not await _authorize_connected_client(client):
        return {'accepted': False}
    accepted = client.accept_response(data)
    if not accepted:
        await client.handle_reconnection(sid)
    return {'accepted': accepted}


async def main(client):
    context = active_client.set(client)
    try:
        client.step = 'start'
        await start(client)
    except SessionReset:
        pass
    finally:
        active_client.reset(context)


sio.on('connect', on_connect)
sio.on('disconnect', on_disconnect)
sio.on('input_response', on_input_response)


async def on_start_install(sid, data):
    """Handle request to start a specific process install from the desktop UI."""
    client = clients.get(sid)
    if not client:
        await sio.emit('error', {'message': 'Not connected'}, room=sid)
        return

    install_id = data.get('install_id') if isinstance(data, dict) else None
    if type(install_id) is not int or install_id <= 0:
        await sio.emit('error', {'message': 'A valid install_id is required'}, room=sid)
        return {'accepted': False}
    if not client.user:
        await sio.emit('error', {'message': 'Please log in first'}, room=sid)
        return {'accepted': False}
    if not await _authorize_connected_client(client):
        return {'accepted': False}
    if not client.request_install(install_id):
        await sio.emit(
            'error',
            {'message': 'A process is already running or starting. Please complete or cancel it first.'},
            room=sid,
        )
        return {'accepted': False}
    return {'accepted': True}


sio.on('start_install', on_start_install)


async def start(client: ClientManager):
    """The only task allowed to select and execute workflows for this session."""
    while True:
        client.check_control()
        try:
            if not client.user:
                await client.title("Authenticating")
                client.user = await Login(client)
                if not client.user:
                    await client.alert("Login or authentication failed")
                    continue

            await client.title("Menu")
            client.menu_active = True
            try:
                if client.pending_install_id is not None:
                    install_id = client.pending_install_id
                else:
                    process_data = await user_menu(client)
                    if process_data is None:
                        continue
                    install_id = process_data['id']
            except LaunchInstall as launch:
                install_id = launch.install_id
            finally:
                client.menu_active = False

            # No await between consuming a queued launch and reserving execution.
            # A queued desktop launch also wins over a just-resolved menu choice.
            install_id = client.pending_install_id or install_id
            client.pending_install_id = None
            client.is_running = True
            try:
                await call_process_install(client, client.user, install_id)
            finally:
                client.is_running = False
        except Exception as error:
            logger.exception("Handset workflow failed")
            await client.alert(f"Program error in process script. Error Code: {error}")


async def shutdown_clients(_app):
    global trace_store
    cleanup_tasks = list(disconnect_cleanup_tasks.values())
    workflow_tasks = [client.task for client in clients.values() if client.task]
    recovery_tasks = [client.recovery_task for client in clients.values() if client.recovery_task]
    for task in cleanup_tasks + workflow_tasks + recovery_tasks:
        task.cancel()
    await asyncio.gather(*cleanup_tasks, *workflow_tasks, *recovery_tasks, return_exceptions=True)
    disconnect_cleanup_tasks.clear()
    sessions.clear()
    clients.clear()
    if trace_store:
        await asyncio.to_thread(trace_store.close)
        trace_store = None


app.on_shutdown.append(shutdown_clients)


install_support(app, clients=clients, sessions=sessions, sio=sio, get_store=get_trace_store,
                restart=main, cancel_cleanup=_cancel_disconnect_cleanup, app_base_url=APP_BASE_URL)


if __name__ == '__main__':
    try:
        web.run_app(app, host=HANDSET_SERVER_HOST, port=HANDSET_SERVER_PORT)
    except web_runner.GracefulExit:
        print("Server is shutting down gracefully.")
        # Here you can add any cleanup code if necessary
