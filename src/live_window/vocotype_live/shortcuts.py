"""KDE Plasma 6 native global shortcut registration for vocotype-live --toggle."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from PySide6.QtGui import QKeySequence


DESKTOP_ID = "net.local.vocotype-live-toggle.desktop"
ACTION_NAME = "_launch"
FRIENDLY_NAME = "VoCoType 实时长会话开关"


def shortcut_desktop_path() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".local/share"
    return base / "applications" / DESKTOP_ID


def _launcher_exec_path() -> str:
    user_bin = Path.home() / ".local/bin/vocotype-live"
    if user_bin.exists():
        return str(user_bin)
    found = shutil.which("vocotype-live")
    return found or str(user_bin)


def read_kde_global_shortcut() -> str:
    """Read current KDE global shortcut string (e.g. 'F10', 'Alt+E') if configured."""
    kread = shutil.which("kreadconfig6")
    if kread:
        try:
            proc = subprocess.run(
                [
                    kread,
                    "--file", "kglobalshortcutsrc",
                    "--group", "services",
                    "--group", DESKTOP_ID,
                    "--key", ACTION_NAME,
                ],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            raw = proc.stdout.strip()
            if raw and raw.lower() != "none":
                # KDE stores either 'F10' or 'F10,none,Friendly' or 'F10\tAlt+E'
                first = raw.split(",")[0].split("\t")[0].strip()
                if first and first.lower() != "none":
                    return first
        except Exception:
            pass
    return ""


def _qt_key_combined(shortcut_str: str) -> int:
    seq = QKeySequence(shortcut_str)
    if seq.isEmpty():
        return 0
    return int(seq[0].toCombined())


def apply_kde_global_shortcut(shortcut_str: str) -> tuple[bool, str]:
    """
    Create/update the KDE Plasma 6 command shortcut desktop file and live-register
    the global shortcut via kglobalaccel D-Bus (takes effect immediately, no relogin).
    Pass empty string '' to unbind.
    """
    shortcut_str = shortcut_str.strip()
    key_int = _qt_key_combined(shortcut_str) if shortcut_str else 0
    if shortcut_str and key_int == 0:
        return False, f"无法识别的快捷键格式: {shortcut_str}"

    # 1. Write the X-KDE-GlobalAccel-CommandShortcut desktop file
    desktop_path = shortcut_desktop_path()
    desktop_path.parent.mkdir(parents=True, exist_ok=True)
    exec_cmd = f"{_launcher_exec_path()} --toggle"
    desktop_content = (
        "[Desktop Entry]\n"
        f"Exec={exec_cmd}\n"
        f"Name={FRIENDLY_NAME}\n"
        "NoDisplay=true\n"
        "StartupNotify=false\n"
        "Type=Application\n"
        "X-KDE-GlobalAccel-CommandShortcut=true\n"
    )
    desktop_path.write_text(desktop_content, encoding="utf-8")

    # 2. Refresh KDE desktop service cache so kglobalaccel knows the new .desktop
    kbuild = shutil.which("kbuildsycoca6")
    if kbuild:
        try:
            subprocess.run(
                [kbuild],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )
        except Exception:
            pass

    # 3. Persist in kglobalshortcutsrc
    kwrite = shutil.which("kwriteconfig6")
    if kwrite:
        try:
            subprocess.run(
                [
                    kwrite,
                    "--file", "kglobalshortcutsrc",
                    "--group", "services",
                    "--group", DESKTOP_ID,
                    "--key", ACTION_NAME,
                    shortcut_str if shortcut_str else "none",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
        except Exception:
            pass

    # 4. Live-register with running org.kde.kglobalaccel over D-Bus
    gdbus = shutil.which("gdbus")
    if gdbus:
        action_id_literal = (
            f"['{DESKTOP_ID}', '{ACTION_NAME}', '{FRIENDLY_NAME}', '{FRIENDLY_NAME}']"
        )
        try:
            subprocess.run(
                [
                    gdbus, "call", "--session",
                    "--dest", "org.kde.kglobalaccel",
                    "--object-path", "/kglobalaccel",
                    "--method", "org.kde.KGlobalAccel.doRegister",
                    action_id_literal,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
            keys_literal = f"[{key_int}]" if key_int else "[]"
            # Flags: 0x02 (SetPresent -> activates global grab immediately) | 0x04 (NoAutoloading) = 6
            res = subprocess.run(
                [
                    gdbus, "call", "--session",
                    "--dest", "org.kde.kglobalaccel",
                    "--object-path", "/kglobalaccel",
                    "--method", "org.kde.KGlobalAccel.setShortcut",
                    action_id_literal,
                    keys_literal,
                    "6",
                ],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if res.returncode == 0:
                if shortcut_str:
                    return True, f"KDE 全局快捷键已激活生效：{shortcut_str}"
                return True, "已清除 KDE 全局快捷键"
        except Exception as exc:
            return False, f"调用 KDE 快捷键服务失败: {exc}"

    return True, f"已写入配置（{shortcut_str or '未绑定'}），请在 KDE 系统设置中确认"


def open_kde_shortcuts_settings() -> None:
    """Open KDE System Settings -> Shortcuts directly."""
    for cmd in (["systemsettings", "kcm_keys"], ["kcmshell6", "kcm_keys"]):
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, start_new_session=True)
            return
