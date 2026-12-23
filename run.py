#!/usr/bin/env python3
"""Warehouse Together Service Manager - Terminal UI Version

This is a modern terminal user interface for managing the Warehouse Together services.
It provides separate log windows for each service and a clean interface for service control.

Installation:
    Install the project requirements in .venv.

Usage:
    python3 run.py
    The project .venv is selected automatically when present.

Services managed:
- Web Server (Flask GUI)
- Handset Server (Socket server)
- Scheduler Daemon (Background task scheduler)

Features:
- Split-screen layout with dedicated log windows per service
- Real-time log streaming
- Color-coded service status
- Keyboard shortcuts for common actions
- Automatic port cleanup
- Database connectivity checks
- Save logs to file (Ctrl+L) - exports to logs/ directory
"""

from __future__ import annotations

import os
import platform
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Deque, Dict, List, Optional
from collections import deque
from queue import Empty, Full, Queue
from datetime import datetime

PROJECT_ROOT = Path(__file__).resolve().parent


def _use_project_virtualenv() -> None:
    """Select the project runtime before importing any installed dependencies."""
    virtualenv = PROJECT_ROOT / ".venv"
    if not virtualenv.exists() or Path(sys.prefix).resolve() == virtualenv.resolve():
        return

    executable = virtualenv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not (virtualenv / "pyvenv.cfg").is_file() or not executable.is_file():
        raise SystemExit(
            f"Project virtual environment is incomplete: {virtualenv}. "
            "Recreate it and install the project requirements."
        )

    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env["VIRTUAL_ENV"] = str(virtualenv)
    env["PATH"] = os.pathsep.join((str(executable.parent), env.get("PATH", "")))
    print(f"Using project Python: {executable}", flush=True)
    try:
        # Do not resolve the executable symlink: Python needs the .venv path.
        os.execve(str(executable), [str(executable), str(Path(__file__).resolve()), *sys.argv[1:]], env)
    except OSError as exc:
        raise SystemExit(f"Could not start project Python at {executable}: {exc}") from exc


if __name__ == "__main__":
    _use_project_virtualenv()


from textual.app import App, ComposeResult
from textual.containers import Container, Vertical, Horizontal
from textual.widgets import Header, Footer, Static, Button, Label, TabbedContent, TabPane, RichLog
from textual.binding import Binding
from textual.screen import ModalScreen
from textual import work

# Load environment variables
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Get configurable ports from environment variables
WEB_APP_PORT = int(os.getenv('WEB_APP_PORT', '5002'))
SCHEDULER_DAEMON_PORT = int(os.getenv('SCHEDULER_DAEMON_PORT', '5001'))
HANDSET_SERVER_PORT = int(os.getenv('HANDSET_SERVER_PORT', '8081'))
NEO_DEV = os.getenv('NEO_DEV', '0') == '1'
WT_FLASK_DEBUG = os.getenv('WT_FLASK_DEBUG', '0').strip().lower() in {"1", "true", "yes", "on"}
LOG_MAX_LINES = int(os.getenv('WT_RUN_LOG_MAX_LINES', '5000'))
LOG_QUEUE_MAX_LINES = int(os.getenv('WT_RUN_LOG_QUEUE_MAX_LINES', str(LOG_MAX_LINES * 2)))

# ---------------------------------------------------------------------------
# Utility functions
# ---------------------------------------------------------------------------

def cleanup_ports(ports: List[int] = None) -> List[str]:
    """Kill any processes running on the specified ports. Returns list of cleanup messages."""
    if ports is None:
        ports = [WEB_APP_PORT, SCHEDULER_DAEMON_PORT, HANDSET_SERVER_PORT]

    messages = []
    messages.append(f"Cleaning up processes on ports {', '.join(map(str, ports))}...")

    for port in ports:
        port_name = ("Web App" if port == WEB_APP_PORT else
                    "Scheduler Daemon" if port == SCHEDULER_DAEMON_PORT else
                    "Handset Server" if port == HANDSET_SERVER_PORT else
                    f"Port {port}")

        try:
            result = subprocess.run(
                ['lsof', '-ti', f':{port}'],
                capture_output=True,
                text=True,
                check=False
            )

            if result.returncode != 0 or not result.stdout.strip():
                messages.append(f"Port {port} ({port_name}): No processes found")
                continue

            pids = [int(pid) for pid in result.stdout.strip().split('\n')]
            messages.append(f"Port {port} ({port_name}): Found {len(pids)} process(es)")

            # Kill processes gracefully first
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                    messages.append(f"  Sent SIGTERM to PID {pid}")
                except ProcessLookupError:
                    messages.append(f"  PID {pid} already gone")
                except Exception as e:
                    messages.append(f"  Error killing PID {pid}: {e}")

            time.sleep(2)

            # Check for remaining processes and force kill if needed
            result = subprocess.run(
                ['lsof', '-ti', f':{port}'],
                capture_output=True,
                text=True,
                check=False
            )

            if result.returncode == 0 and result.stdout.strip():
                remaining_pids = [int(pid) for pid in result.stdout.strip().split('\n')]
                messages.append(f"Force killing remaining processes: {remaining_pids}")

                for pid in remaining_pids:
                    try:
                        os.kill(pid, signal.SIGKILL)
                        messages.append(f"  Force killed PID {pid}")
                    except ProcessLookupError:
                        messages.append(f"  PID {pid} already gone")
                    except Exception as e:
                        messages.append(f"  Error force killing PID {pid}: {e}")

        except FileNotFoundError:
            messages.append(f"'lsof' command not found - cannot check port {port}")
        except Exception as e:
            messages.append(f"Error checking port {port}: {e}")

    messages.append("Port cleanup complete!")
    return messages


# Command lines of this project's long-running servers, wherever they were started
# (this manager, a terminal, the Claude preview, stress-test configs on other ports).
BACKGROUND_SERVER_PATTERNS = {
    "Web App": re.compile(r"\bflask\b.*\brun\b|\bWeb[./]app(\.py)?\b"),
    "Scheduler Daemon": re.compile(r"\bScheduler[./]run_daemon\b"),
    "Handset Server": re.compile(r"\bhandset_server\.py\b"),
}


def _process_cwd(pid: int) -> Optional[Path]:
    try:
        result = subprocess.run(
            ["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True, timeout=5
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    for line in result.stdout.splitlines():
        if line.startswith("n"):
            return Path(line[1:])
    return None


def find_background_servers() -> List[tuple]:
    """Return (pid, name, command) for this project's server processes, excluding this manager."""
    if platform.system() == "Windows":
        return []
    result = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10)
    own = {os.getpid(), os.getppid()}
    found = []
    for line in result.stdout.splitlines():
        pid_text, _, command = line.strip().partition(" ")
        if not pid_text.isdigit() or int(pid_text) in own:
            continue
        name = next((label for label, pattern in BACKGROUND_SERVER_PATTERNS.items() if pattern.search(command)), None)
        if not name:
            continue
        pid = int(pid_text)
        cwd = _process_cwd(pid)
        # Only touch processes that belong to this checkout.
        in_project = str(PROJECT_ROOT) in command or (cwd is not None and (cwd == PROJECT_ROOT or PROJECT_ROOT in cwd.parents))
        if in_project:
            found.append((pid, name, command.strip()))
    return found


def kill_background_servers() -> List[str]:
    """Stop every web, scheduler and handset server from this project. Returns log messages."""
    if platform.system() == "Windows":
        return ["Kill background servers is not supported on Windows; use Clean Ports instead."]
    try:
        servers = find_background_servers()
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return [f"Could not list processes: {e}"]
    if not servers:
        return ["No background servers found for this project."]
    messages = [f"Found {len(servers)} background server(s):"]
    for pid, name, command in servers:
        messages.append(f"  PID {pid} ({name}): {command[:120]}")
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except PermissionError as e:
            messages.append(f"  Cannot stop PID {pid}: {e}")
    deadline = time.time() + 5
    remaining = [pid for pid, _, _ in servers]
    while remaining and time.time() < deadline:
        time.sleep(0.25)
        remaining = [pid for pid in remaining if _pid_alive(pid)]
    for pid in remaining:
        try:
            os.kill(pid, signal.SIGKILL)
            messages.append(f"  Force killed PID {pid}")
        except (ProcessLookupError, PermissionError):
            pass
    messages.append("Background servers stopped.")
    return messages


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# ---------------------------------------------------------------------------
# Stream reader thread for capturing subprocess output
# ---------------------------------------------------------------------------

def stream_reader(stream, queue: Queue, service_name: str):
    """Read lines from a stream and put them in a queue."""
    try:
        for line in iter(stream.readline, ''):
            if line:
                timestamp = datetime.now().strftime("%H:%M:%S")
                enqueue_log_line(queue, f"[{timestamp}] {line.rstrip()}")
    except Exception as e:
        timestamp = datetime.now().strftime("%H:%M:%S")
        enqueue_log_line(queue, f"[{timestamp}] [ERROR] Stream reader error: {e}")
    finally:
        stream.close()


def enqueue_log_line(queue: Queue, line: str) -> None:
    """Add a log line without allowing the in-memory queue to grow forever."""
    while True:
        try:
            queue.put_nowait(line)
            return
        except Full:
            try:
                queue.get_nowait()
            except Empty:
                return


# ---------------------------------------------------------------------------
# ManagedService class with log capturing
# ---------------------------------------------------------------------------

class ManagedService:
    """A service wrapper that captures stdout/stderr to queues."""

    def __init__(self, name: str, cmd: List[str], cwd: Path, color: str = "white") -> None:
        self.name = name
        self.cmd = cmd
        self.cwd = cwd
        self.color = color
        self.process: subprocess.Popen | None = None
        self.log_queue: Queue = Queue(maxsize=LOG_QUEUE_MAX_LINES)
        self.stdout_thread: threading.Thread | None = None
        self.stderr_thread: threading.Thread | None = None

    def log(self, message: str) -> None:
        """Queue a service-manager log message for display."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        enqueue_log_line(self.log_queue, f"[{timestamp}] {message}")

    def start(self) -> None:
        """Start the service if it is not already running."""
        if self.is_running:
            self.log(f"[WARNING] Already running (PID {self.process.pid})")
            return

        try:
            # Prepare environment for the subprocess
            env_map = os.environ.copy()
            existing_pythonpath = env_map.get("PYTHONPATH")
            env_map["PYTHONPATH"] = os.pathsep.join(
                part for part in (str(PROJECT_ROOT), existing_pythonpath) if part
            )
            if self.name == "Web Server" and NEO_DEV:
                env_map["NEO_DEV"] = "1"

            self.log(f"[INFO] Starting {self.name}...")

            if os.name == "nt":  # Windows
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
                self.process = subprocess.Popen(
                    self.cmd,
                    cwd=self.cwd,
                    creationflags=creationflags,
                    env=env_map,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1
                )
            else:  # POSIX
                self.process = subprocess.Popen(
                    self.cmd,
                    cwd=self.cwd,
                    preexec_fn=os.setsid,
                    env=env_map,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1
                )

            # Start threads to read stdout and stderr
            self.stdout_thread = threading.Thread(
                target=stream_reader,
                args=(self.process.stdout, self.log_queue, self.name),
                daemon=True
            )
            self.stderr_thread = threading.Thread(
                target=stream_reader,
                args=(self.process.stderr, self.log_queue, self.name),
                daemon=True
            )
            self.stdout_thread.start()
            self.stderr_thread.start()

            self.log(f"[SUCCESS] Started (PID {self.process.pid})")

        except FileNotFoundError:
            self.log(f"[ERROR] Command not found: {self.cmd[0]}")
        except Exception as exc:
            self.log(f"[ERROR] Failed to start: {exc}")

    def stop(self) -> None:
        """Stop the service if it is running."""
        if not self.is_running:
            self.log("[WARNING] Not running")
            return

        self.log(f"[INFO] Stopping (PID {self.process.pid})...")

        try:
            if os.name == "nt":
                self.process.terminate()
            else:
                os.killpg(os.getpgid(self.process.pid), signal.SIGTERM)
            self.process.wait(timeout=10)

            self.log("[SUCCESS] Stopped")
        except subprocess.TimeoutExpired:
            self.log("[WARNING] Timeout - force killing...")
            if os.name == "nt":
                self.process.kill()
            else:
                os.killpg(os.getpgid(self.process.pid), signal.SIGKILL)
            self.process.wait()
            self.log("[SUCCESS] Force killed")
        finally:
            self.process = None

    def restart(self) -> None:
        """Restart the service (stop if running, then start again)."""
        self.stop()
        time.sleep(0.5)
        self.start()

    @property
    def is_running(self) -> bool:
        """Return True if the process exists and has not exited."""
        return self.process is not None and self.process.poll() is None

    @property
    def status(self) -> str:
        """Human readable status string."""
        if self.is_running:
            return f"Running (PID {self.process.pid})"
        return "Stopped"

    @property
    def status_emoji(self) -> str:
        """Emoji indicator for status."""
        return "🟢" if self.is_running else "🔴"


# ---------------------------------------------------------------------------
# Service definitions
# ---------------------------------------------------------------------------

def build_web_command() -> List[str]:
    cmd = [sys.executable, "-m", "flask", "run", "--port=" + str(WEB_APP_PORT)]
    if WT_FLASK_DEBUG:
        cmd.append("--debug")
    return cmd


SERVICES: Dict[str, ManagedService] = {
    "web": ManagedService(
        "Web Server",
        build_web_command(),
        PROJECT_ROOT / "Web",
        "cyan"
    ),
    "handset": ManagedService(
        "Handset Server",
        [sys.executable, "handset_server.py"],
        PROJECT_ROOT / "Handset_Server",
        "green"
    ),
    "scheduler": ManagedService(
        "Scheduler Daemon",
        [sys.executable, "-m", "Scheduler.run_daemon"],
        PROJECT_ROOT,
        "yellow"
    ),
}


# ---------------------------------------------------------------------------
# Modal Screens
# ---------------------------------------------------------------------------

class ConfirmationScreen(ModalScreen):
    """A generic confirmation screen."""
    
    BINDINGS = [
        Binding("y", "confirm", "Confirm"),
        Binding("n", "cancel", "Cancel"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, message: str, callback) -> None:
        super().__init__()
        self.message = message
        self.callback = callback

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-dialog"):
            yield Label(self.message, id="modal-message")
            with Horizontal(id="modal-buttons"):
                yield Button("Yes (y)", variant="success", id="yes")
                yield Button("No (n)", variant="error", id="no")

    def on_mount(self) -> None:
        """Focus the NO button by default for safety."""
        self.query_one("#no", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "yes":
            self.action_confirm()
        else:
            self.action_cancel()

    def action_confirm(self) -> None:
        """Handle confirmation action."""
        self.callback()
        self.dismiss()

    def action_cancel(self) -> None:
        """Handle cancel action."""
        self.dismiss()

class ServiceActionScreen(ModalScreen):
    """Screen to select an action for a specific service."""
    
    BINDINGS = [
        Binding("1", "start", "Start"),
        Binding("2", "stop", "Stop"),
        Binding("3", "restart", "Restart"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, service_key: str, service: ManagedService) -> None:
        super().__init__()
        self.service_key = service_key
        self.service = service

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-dialog"):
            yield Label(f"Manage: [bold]{self.service.name}[/bold]", id="modal-message")
            yield Label(f"{self.service.status_emoji} {self.service.status}", id="modal-status")
            
            with Vertical(id="action-buttons"):
                is_running = self.service.is_running
                btn_start = Button("1. Start", variant="success", id="start")
                btn_start.disabled = is_running
                yield btn_start
                
                btn_stop = Button("2. Stop", variant="error", id="stop")
                btn_stop.disabled = not is_running
                yield btn_stop
                
                btn_restart = Button("3. Restart", variant="warning", id="restart")
                btn_restart.disabled = not is_running
                yield btn_restart
                
                yield Button("Esc. Cancel", id="cancel")

    def on_mount(self) -> None:
        """Focus the first available button."""
        is_running = self.service.is_running
        if not is_running:
            self.query_one("#start", Button).focus()
        else:
            self.query_one("#stop", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "start":
            self.action_start()
        elif event.button.id == "stop":
            self.action_stop()
        elif event.button.id == "restart":
            self.action_restart()
        else:
            self.action_cancel()

    def action_start(self) -> None:
        if not self.service.is_running:
            self.service.start()
            self.dismiss()

    def action_stop(self) -> None:
        if self.service.is_running:
            self.service.stop()
            self.dismiss()

    def action_restart(self) -> None:
        if self.service.is_running:
            self.service.restart()
            self.dismiss()

    def action_cancel(self) -> None:
        self.dismiss()

class ServiceSelectionScreen(ModalScreen):
    """Screen to select a service to manage."""

    BINDINGS = [
        Binding("1", "select('web')", "Web Server"),
        Binding("2", "select('handset')", "Handset Server"),
        Binding("3", "select('scheduler')", "Scheduler"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-dialog"):
            yield Label("Select Service", id="modal-message")
            with Vertical(id="selection-buttons"):
                yield Button("1. Web Server", id="select-web")
                yield Button("2. Handset Server", id="select-handset")
                yield Button("3. Scheduler Daemon", id="select-scheduler")
                yield Button("Esc. Cancel", id="cancel")

    def on_mount(self) -> None:
        """Focus the first selection."""
        self.query_one("#select-web", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "cancel":
            self.action_cancel()
        else:
            service_key = button_id.replace("select-", "")
            self.action_select(service_key)

    def action_select(self, service_key: str) -> None:
        if service_key in SERVICES:
            self.dismiss(service_key)

    def action_cancel(self) -> None:
        self.dismiss()

class ServerToolsScreen(ModalScreen):
    """Screen for utility tools like DB Check and Port Cleanup."""

    BINDINGS = [
        Binding("1", "select('clean-ports')", "Clean Ports"),
        Binding("2", "select('db-check')", "DB Check"),
        Binding("3", "select('kill-background')", "Kill Background Servers"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-dialog"):
            yield Label("Server Tools", id="modal-message")
            with Vertical(id="selection-buttons"):
                yield Button("1. Clean Ports", id="clean-ports")
                yield Button("2. DB Check", id="db-check")
                yield Button("3. Kill Background Servers", id="kill-background")
                yield Button("Esc. Cancel", id="cancel")

    def on_mount(self) -> None:
        """Focus the first selection."""
        self.query_one("#clean-ports", Button).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.action_cancel()
        else:
            self.action_select(event.button.id)

    def action_select(self, tool_id: str) -> None:
        self.dismiss(tool_id)

    def action_cancel(self) -> None:
        self.dismiss()


# ---------------------------------------------------------------------------
# Textual Widgets
# ---------------------------------------------------------------------------

class ServiceStatusWidget(Static):
    """Widget displaying the status of a single service."""

    def __init__(self, service_key: str, service: ManagedService) -> None:
        super().__init__()
        self.service_key = service_key
        self.service = service

    def on_mount(self) -> None:
        """Set up periodic status updates."""
        self.set_interval(1, self.update_status)
        self.update_status()

    def update_status(self) -> None:
        """Update the display with current service status."""
        status_text = f"{self.service.status_emoji} [{self.service.color}]{self.service.name}[/{self.service.color}]: {self.service.status}"
        self.update(status_text)


class ServiceLogWidget(RichLog):
    """Widget displaying logs for a single service."""

    def __init__(self, service: ManagedService, **kwargs) -> None:
        super().__init__(max_lines=LOG_MAX_LINES, **kwargs)
        self.service = service
        self.log_history: Deque[str] = deque(maxlen=LOG_MAX_LINES)  # Keep a bounded history for export

    def on_mount(self) -> None:
        """Set up periodic log updates."""
        self.set_interval(0.1, self.update_logs)

    def update_logs(self) -> None:
        """Pull logs from the service queue and display them."""
        try:
            while True:
                log_line = self.service.log_queue.get_nowait()
                # Store in history for export
                self.log_history.append(log_line)
                # Color code log levels
                if "[ERROR]" in log_line:
                    self.write(f"[bold red]{log_line}[/bold red]")
                elif "[WARNING]" in log_line:
                    self.write(f"[bold yellow]{log_line}[/bold yellow]")
                elif "[SUCCESS]" in log_line:
                    self.write(f"[bold green]{log_line}[/bold green]")
                elif "[INFO]" in log_line:
                    self.write(f"[bold cyan]{log_line}[/bold cyan]")
                else:
                    self.write(log_line)
        except Empty:
            pass


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------

class ServiceManagerApp(App):
    """Textual application for managing Warehouse Together services."""

    CSS = """
    Screen {
        layout: vertical;
    }

    #status-container {
        height: auto;
        border: solid $accent;
        margin: 1;
        padding: 1;
    }

    #tabs-container {
        height: 1fr;
        margin: 0 1 1 1;
    }

    RichLog {
        height: 1fr;
        border: solid $primary;
    }

    .service-status {
        height: auto;
        padding: 0 1;
    }

    /* Modal Styling */
    ModalScreen {
        align: center middle;
    }

    #modal-dialog {
        width: 46;
        height: auto;
        border: thick $accent;
        background: $surface;
        padding: 1;
    }

    #modal-message {
        text-align: center;
        width: 100%;
        margin-bottom: 1;
        text-style: bold;
    }

    #modal-status {
        text-align: center;
        width: 100%;
        margin-bottom: 1;
    }

    #selection-buttons, #action-buttons {
        height: auto;
    }

    #selection-buttons Button, #action-buttons Button {
        width: 100%;
        margin-bottom: 0;
        height: 3;
    }

    #modal-buttons {
        layout: horizontal;
        align: center middle;
        height: 3;
        margin-top: 1;
    }
    """

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("1", "confirm_start_all", "Start All"),
        Binding("2", "manage_service", "Manage Service"),
        Binding("3", "server_tools", "Server Tools"),
        Binding("ctrl+s", "start_all", "Start All (No Confirm)"),
        Binding("ctrl+x", "stop_all", "Stop All"),
        Binding("ctrl+r", "restart_all", "Restart All"),
        Binding("ctrl+c", "cleanup_ports", "Clean Ports"),
        Binding("ctrl+l", "save_logs", "Save Logs"),
    ]

    def compose(self) -> ComposeResult:
        """Create the UI layout."""
        yield Header()

        # Status section
        with Container(id="status-container"):
            yield Label("[bold]Service Status[/bold]")
            for key, service in SERVICES.items():
                yield ServiceStatusWidget(key, service)

        # Log tabs
        with Container(id="tabs-container"):
            with TabbedContent():
                with TabPane("Web Server", id="tab-web"):
                    yield ServiceLogWidget(SERVICES["web"], highlight=True, markup=True, id="log-web")
                with TabPane("Handset Server", id="tab-handset"):
                    yield ServiceLogWidget(SERVICES["handset"], highlight=True, markup=True, id="log-handset")
                with TabPane("Scheduler", id="tab-scheduler"):
                    yield ServiceLogWidget(SERVICES["scheduler"], highlight=True, markup=True, id="log-scheduler")
                with TabPane("System", id="tab-system"):
                    yield RichLog(max_lines=LOG_MAX_LINES, id="system-log", highlight=True, markup=True)

        yield Footer()

    def on_mount(self) -> None:
        """Initialize the application."""
        self.title = "Warehouse Together Service Manager"
        self.system_log_history: Deque[str] = deque(maxlen=LOG_MAX_LINES)  # Keep bounded history for export
        self.log_system("Service Manager started")
        self.log_system(f"Python: {sys.executable}")
        self.log_system(f"Web App Port: {WEB_APP_PORT}")
        self.log_system(f"Scheduler Port: {SCHEDULER_DAEMON_PORT}")
        self.log_system(f"Handset Port: {HANDSET_SERVER_PORT}")

        # Start monitoring thread
        self.monitor_stop_event = threading.Event()
        self.monitor_thread = threading.Thread(
            target=self.monitor_services,
            daemon=True
        )
        self.monitor_thread.start()

    def log_system(self, message: str) -> None:
        """Log a message to the system log."""
        system_log = self.query_one("#system-log", RichLog)
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_line = f"[{timestamp}] {message}"
        self.system_log_history.append(log_line)
        system_log.write(log_line)

    def monitor_services(self) -> None:
        """Background thread that monitors service health."""
        while not self.monitor_stop_event.is_set():
            for name, svc in SERVICES.items():
                if svc.process is not None and not svc.is_running:
                    exit_code = svc.process.returncode
                    svc.log(f"[ERROR] Service exited unexpectedly with code {exit_code}")
                    svc.process = None
            time.sleep(2)

    # Actions
    def action_confirm_start_all(self) -> None:
        """Show confirmation before starting all services."""
        self.push_screen(ConfirmationScreen(
            "Are you sure you want to start all services?",
            self.action_start_all
        ))

    def action_manage_service(self) -> None:
        """Show service selection screen."""
        def handle_selection(service_key: str | None) -> None:
            if service_key:
                self.push_screen(ServiceActionScreen(service_key, SERVICES[service_key]))
        
        self.push_screen(ServiceSelectionScreen(), handle_selection)

    def action_server_tools(self) -> None:
        """Show server tools screen."""
        def handle_selection(tool_id: str | None) -> None:
            if tool_id == "clean-ports":
                self.action_cleanup_ports()
            elif tool_id == "db-check":
                self.action_db_check()
            elif tool_id == "kill-background":
                self.push_screen(ConfirmationScreen(
                    "Stop every web, scheduler and handset server from this project, including ones started outside this manager?",
                    self.action_kill_background_servers,
                ))
        
        self.push_screen(ServerToolsScreen(), handle_selection)

    @work(thread=True)
    def action_start_all(self) -> None:
        """Start all services."""
        self.log_system("Starting all services...")
        messages = cleanup_ports()
        for msg in messages:
            self.log_system(msg)
        for key, service in SERVICES.items():
            service.start()
        self.log_system("All services started")

    def action_stop_all(self) -> None:
        """Stop all services."""
        self.log_system("Stopping all services...")
        for key, service in SERVICES.items():
            service.stop()
        self.log_system("All services stopped")

    def action_restart_all(self) -> None:
        """Restart all services."""
        self.log_system("Restarting all services...")
        for key, service in SERVICES.items():
            service.restart()
        self.log_system("All services restarted")

    @work(thread=True)
    def action_cleanup_ports(self) -> None:
        """Clean up ports."""
        self.log_system("Cleaning up ports...")
        messages = cleanup_ports()
        for msg in messages:
            self.log_system(msg)

    @work(thread=True)
    def action_kill_background_servers(self) -> None:
        """Stop this manager's services, then any other server processes from this project."""
        self.log_system("Killing background servers...")
        for service in SERVICES.values():
            if service.is_running:
                service.stop()
        for msg in kill_background_servers():
            self.log_system(msg)

    @work(thread=True)
    def action_db_check(self) -> None:
        """Check database connectivity."""
        self.log_system("Checking database connectivity...")

        try:
            from dotenv import load_dotenv
            from sqlalchemy import create_engine, text
            from sqlalchemy.exc import OperationalError
        except ImportError:
            self.log_system("[ERROR] Required packages not installed (python-dotenv, SQLAlchemy)")
            return

        dotenv_path = PROJECT_ROOT / ".env"
        if dotenv_path.exists():
            load_dotenv(dotenv_path)

        db_user = os.getenv("DATABASE_USER")
        db_password = os.getenv("DATABASE_PASSWORD")
        db_host = os.getenv("DATABASE_HOST")
        db_port = os.getenv("DATABASE_PORT")
        db_name = os.getenv("DATABASE_NAME")

        if not all([db_user, db_host, db_port, db_name]):
            self.log_system("[ERROR] Database configuration incomplete")
            return

        password_part = f":{db_password}" if db_password else ""
        db_url = f"postgresql://{db_user}{password_part}@{db_host}:{db_port}/{db_name}?options=-csearch_path%3Dwms,engine,public"
        display_url = f"postgresql://{db_user}:***@{db_host}:{db_port}/{db_name}"

        try:
            self.log_system(f"Connecting to {display_url}...")
            engine = create_engine(db_url, connect_args={'connect_timeout': 5})
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            self.log_system("[SUCCESS] Database connection successful!")
        except Exception as e:
            self.log_system(f"[ERROR] Database connection failed: {e}")

    def action_save_logs(self) -> None:
        """Save logs from the currently active tab to a file."""
        try:
            # Get the active tab
            tabbed_content = self.query_one(TabbedContent)
            active_tab = tabbed_content.active

            # Find the log widget and get log history
            if active_tab == "tab-web":
                log_widget = self.query_one("#log-web", ServiceLogWidget)
                lines = log_widget.log_history
                service_name = "web_server"
                display_name = "Web Server"
            elif active_tab == "tab-handset":
                log_widget = self.query_one("#log-handset", ServiceLogWidget)
                lines = log_widget.log_history
                service_name = "handset_server"
                display_name = "Handset Server"
            elif active_tab == "tab-scheduler":
                log_widget = self.query_one("#log-scheduler", ServiceLogWidget)
                lines = log_widget.log_history
                service_name = "scheduler"
                display_name = "Scheduler"
            elif active_tab == "tab-system":
                lines = self.system_log_history
                service_name = "system"
                display_name = "System"
            else:
                self.log_system("[ERROR] Could not determine active tab")
                return

            if not lines:
                self.log_system(f"[WARNING] No logs to save for {display_name}")
                return

            log_text = "\n".join(lines)

            # Create logs directory if it doesn't exist
            logs_dir = PROJECT_ROOT / "logs"
            logs_dir.mkdir(exist_ok=True)

            # Generate filename with timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{service_name}_{timestamp}.log"
            filepath = logs_dir / filename

            # Write logs to file
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(log_text)

            self.log_system(f"[SUCCESS] Saved {len(lines)} lines from {display_name} logs to {filepath}")

        except Exception as e:
            self.log_system(f"[ERROR] Failed to save logs: {e}")

    def action_quit(self) -> None:
        """Quit the application and stop all services."""
        self.log_system("Shutting down all services...")
        for service in SERVICES.values():
            if service.is_running:
                service.stop()
        self.monitor_stop_event.set()
        self.exit()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Main entry point."""
    app = ServiceManagerApp()
    app.run()


if __name__ == "__main__":
    main()
