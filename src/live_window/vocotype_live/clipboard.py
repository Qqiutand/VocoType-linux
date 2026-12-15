"""Clipboard helpers for Wayland (wl-copy) + Qt fallback (single clean write)."""

from __future__ import annotations

import os
import shutil
import subprocess
from PySide6.QtGui import QGuiApplication


def copy_to_clipboard(text: str) -> bool:
    """Write text to system clipboard ONCE (no duplicate KDE Klipper entries)."""
    if text is None:
        return False

    # On Wayland, prefer wl-copy alone so clipboard persists after focus loss/close
    # without double-writing via both Qt and wl-copy.
    wl_copy = shutil.which("wl-copy")
    if wl_copy and os.environ.get("WAYLAND_DISPLAY"):
        try:
            proc = subprocess.Popen(
                [wl_copy],
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            if proc.stdin is not None:
                proc.stdin.write(text.encode("utf-8"))
                proc.stdin.close()
            return True
        except Exception:
            pass

    try:
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(text)
            return True
    except Exception:
        pass
    return False
