"""Single-instance Unix socket control so global shortcuts and launcher clicks raise/toggle the window."""

from __future__ import annotations

import os
import socket
import threading
from typing import Callable

from .config import live_control_socket_path


def send_control_command(command: str) -> bool:
    """Send a control command ('toggle' | 'show' | 'stop') + optional Wayland activation token."""
    sock_path = live_control_socket_path()
    if not os.path.exists(sock_path):
        return False
    token = os.environ.get("XDG_ACTIVATION_TOKEN", "").strip()
    payload = f"{command.strip()}\t{token}\n" if token else f"{command.strip()}\n"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            s.connect(sock_path)
            s.sendall(payload.encode("utf-8"))
            resp = s.recv(64)
            return resp.startswith(b"ok")
    except Exception:
        return False


class ControlSocketServer:
    """Listens on a local Unix socket to accept CLI commands from desktop shortcuts."""

    def __init__(self, on_command: Callable[[str], None]) -> None:
        self._on_command = on_command
        self._sock_path = live_control_socket_path()
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if os.path.exists(self._sock_path):
            try:
                os.unlink(self._sock_path)
            except OSError:
                pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(self._sock_path)
        os.chmod(self._sock_path, 0o600)
        sock.listen(8)
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                try:
                    data = conn.recv(1024).decode("utf-8", errors="ignore").strip()
                    if data:
                        self._on_command(data)
                    conn.sendall(b"ok\n")
                except Exception:
                    pass

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
        if os.path.exists(self._sock_path):
            try:
                os.unlink(self._sock_path)
            except OSError:
                pass
