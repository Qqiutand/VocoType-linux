"""Persistent dictation history & crash-safe live draft journal.

Shared across BOTH Fcitx5 F9 module (`~/.local/share/vocotype/history.jsonl`)
and the `vocotype-live` window so no spoken thought is ever lost.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path


MAX_HISTORY_ENTRIES = 300


def vocotype_data_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".local/share"
    return base / "vocotype"


def history_jsonl_path() -> Path:
    return vocotype_data_dir() / "history.jsonl"


def live_draft_path() -> Path:
    return vocotype_data_dir() / "live_draft.txt"


@dataclass
class HistoryEntry:
    ts: str
    source: str
    text: str
    rescued: bool = False


def append_history(text: str, source: str = "live_window", rescued: bool = False) -> None:
    clean = text.strip()
    if not clean:
        return
    path = history_jsonl_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source": source,
            "rescued_to_clipboard": rescued,
            "text": clean,
        }
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        _trim_history_if_needed(path)
    except Exception:
        pass


def _trim_history_if_needed(path: Path) -> None:
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if len(lines) <= MAX_HISTORY_ENTRIES + 50:
            return
        kept = lines[-MAX_HISTORY_ENTRIES:]
        tmp = path.with_suffix(".jsonl.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("\n".join(kept) + "\n")
        tmp.replace(path)
    except Exception:
        pass


def load_history(limit: int = 100) -> list[HistoryEntry]:
    path = history_jsonl_path()
    if not path.is_file():
        return []
    entries: list[HistoryEntry] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        for line in reversed(lines):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                txt = str(obj.get("text", "")).strip()
                if not txt:
                    continue
                entries.append(
                    HistoryEntry(
                        ts=str(obj.get("ts", "")),
                        source=str(obj.get("source", "vocotype")),
                        text=txt,
                        rescued=bool(obj.get("rescued_to_clipboard", False)),
                    )
                )
                if len(entries) >= limit:
                    break
            except Exception:
                continue
    except Exception:
        pass
    return entries


def save_live_draft(text: str) -> None:
    """Persist in-progress manuscript text immediately so crash/focus/close never loses words."""
    path = live_draft_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


def load_live_draft() -> str:
    path = live_draft_path()
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
