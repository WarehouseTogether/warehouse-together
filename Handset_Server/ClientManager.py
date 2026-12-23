import asyncio
import re
import sys
import traceback
import time
from uuid import uuid4
import socketio


class LaunchInstall(Exception):
    """Transfer control from menu selection to the session's owning workflow."""

    def __init__(self, install_id):
        self.install_id = install_id
        super().__init__(str(install_id))


class SessionReset(asyncio.CancelledError):
    """Cooperative stop at an input or HTTP boundary; never a business error."""


class ClientManager:
    def __init__(self, sid, sio: socketio.AsyncServer):
        self.sid = sid
        self.sio = sio
        self.step = 'start'
        self.future = None
        self.task = None
        self.prompt = None
        self.type = None
        self.options = None
        self.current_title = 'Warehouse Together'
        self.pending_request = None
        self.is_running = False
        self.user = None
        self.handset_token = None
        self.menu_active = False
        self.pending_install_id = None
        self._input_active = False
        self._send_lock = asyncio.Lock()
        self.trace = None
        self.reset_requested = False
        self.recovery_task = None
        # True when the last answer was a menu choice (button, back), False when
        # it was typed or scanned text, None when the handset UI doesn't say.
        self.last_input_was_option = None

    def record(self, kind, data=None, level="info"):
        if self.trace:
            self.trace.record(kind, data, level)

    def check_control(self):
        if self.reset_requested:
            raise SessionReset()

    def debug(self, message, **values):
        """Explicit, selected diagnostic values; no automatic capture of locals."""
        if self.trace and self.trace.debug_until > time.time():
            caller = sys._getframe(1)
            self.record('code_log', {'message': message, 'values': values, 'file': caller.f_code.co_filename,
                                     'line': caller.f_lineno, 'function': caller.f_code.co_name}, 'debug')

    def request_reset(self):
        self.reset_requested = True
        self.pending_install_id = None
        if self.future and not self.future.done():
            self.future.set_exception(SessionReset())

    def request_install(self, install_id):
        if self.reset_requested or self.is_running or self.pending_install_id is not None:
            return False
        self.pending_install_id = install_id
        if self.menu_active and self.future and not self.future.done():
            self.future.set_exception(LaunchInstall(install_id))
        return True

    def accept_response(self, data):
        """Resolve exactly one response to the currently outstanding request."""
        if self.reset_requested:
            return False
        if not isinstance(data, dict) or not isinstance(data.get('input'), str):
            return False
        if not self.pending_request or not self.future or self.future.done():
            return False
        if data.get('request_id') != self.pending_request['request_id']:
            self.record('response_rejected', {'reason': 'stale_prompt', 'request_id': data.get('request_id')}, 'warning')
            return False
        if self.trace:
            self.trace.last_action_id = self.pending_request['request_id']
        option = data.get('option')
        self.last_input_was_option = option if isinstance(option, bool) else None
        self.record('response_accepted', {'request_id': data['request_id'],
                                        'input': '[REDACTED]' if self.pending_request.get('sensitive') else data['input']})
        self.future.set_result(data['input'])
        return True

    def _split_error_prompt(self, prompt: str):
        if not prompt:
            return "", None
        cleaned = str(prompt).strip()
        marker = "Query content:"
        if marker in cleaned:
            before, _, after = cleaned.partition(marker)
            details = cleaned
            summary = before.strip()
            message_match = re.search(r'["\']message["\']\s*:\s*["\']([^"\']+)["\']', after)
            if message_match:
                summary = message_match.group(1).strip()
            elif "error:" in summary.lower():
                summary = summary.split("Error:", 1)[-1].strip()
            return (summary or cleaned), details
        return cleaned, None

    async def handle_reconnection(self, sid=None):
        async with self._send_lock:
            sid = sid or self.sid
            if sid != self.sid:
                return
            await self.sio.emit('title', {'title': self.current_title}, room=sid)
            # A completed future means processing, even before its caller resumes.
            request = self.pending_request if self.future and not self.future.done() else None
            await self.sio.emit('input_request', request, room=sid)

    async def handset_input(self, prompt, type="input", options=None, **request_fields):
        self.check_control()
        if self.menu_active and self.pending_install_id is not None:
            raise LaunchInstall(self.pending_install_id)
        if self._input_active:
            raise RuntimeError("Only one handset prompt may wait for input at a time")
        self._input_active = True
        future = asyncio.get_running_loop().create_future()
        self.future = future
        data = {key: value for key, value in request_fields.items() if value is not None}
        data.update(title=prompt, type=type, request_id=uuid4().hex)
        if options:
            data['options'] = options
        self.prompt, self.type, self.options = prompt, type, options
        try:
            async with self._send_lock:
                self.pending_request = data
                caller = sys._getframe(1)
                self.record('prompt', {'request': data, 'header': self.current_title,
                                       'file': caller.f_code.co_filename, 'line': caller.f_lineno,
                                       'function': caller.f_code.co_name})
                del caller
                await self.sio.emit('input_request', data, room=self.sid)
            return await future
        finally:
            if not future.done():
                future.cancel()
            self.pending_request = None
            self.prompt = self.type = self.options = None
            try:
                async with self._send_lock:
                    await self.sio.emit('input_request', None, room=self.sid)
            finally:
                self._input_active = False

    async def alert(self, prompt, *, severity="error", prompt_label=None):
        """Show an acknowledged error or informational message using explicit UI metadata."""
        if severity == 'error' and sys.exc_info()[0] is not None:
            self.record('exception', {'message': prompt, 'stack': traceback.format_exc()}, 'error')
        if severity not in {"error", "info"}:
            raise ValueError("Alert severity must be 'error' or 'info'")
        short_prompt, details = self._split_error_prompt(prompt) if severity == "error" else (prompt, None)
        return await self.handset_input(
            short_prompt,
            type="alert",
            severity=severity,
            prompt_label=prompt_label,
            details=details if details != short_prompt else None,
        )

    async def title(self, prompt):
        self.check_control()
        async with self._send_lock:
            self.current_title = prompt
            self.record('title', {'title': prompt})
            await self.sio.emit('title', {'title': prompt}, room=self.sid)

    async def refresh_desktop_ui(self):
        """
        Emit a refresh event to trigger the desktop UI to refresh all datatables.
        This is useful when handset scripts perform actions that should update the desktop view.
        """
        # Emit to the same session (handset_token) so the desktop UI for this user refreshes
        await self.sio.emit('refresh_desktop_ui', {}, room=self.sid)
