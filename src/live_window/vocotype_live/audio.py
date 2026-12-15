"""Low-latency PipeWire / PulseAudio raw 16 kHz mono s16le PCM capture."""

from __future__ import annotations

import math
import re
import shutil
import struct
import subprocess
import threading
import wave
from pathlib import Path
from typing import Callable


def get_default_mic_info() -> str:
    """Return human-readable active PipeWire default microphone name and gain (best-effort)."""
    wpctl = shutil.which("wpctl")
    name = ""
    vol_str = ""
    if wpctl:
        try:
            res = subprocess.run(
                [wpctl, "inspect", "@DEFAULT_AUDIO_SOURCE@"],
                capture_output=True,
                text=True,
                timeout=0.8,
                check=False,
            )
            if res.returncode == 0:
                for key in ("node.description", "node.nick", "api.alsa.card.name"):
                    m = re.search(rf'{re.escape(key)}\s*=\s*"([^"]+)"', res.stdout)
                    if m and m.group(1).strip():
                        name = m.group(1).strip()
                        break
        except Exception:
            pass
        try:
            vres = subprocess.run(
                [wpctl, "get-volume", "@DEFAULT_AUDIO_SOURCE@"],
                capture_output=True,
                text=True,
                timeout=0.6,
                check=False,
            )
            if vres.returncode == 0:
                m = re.search(r"Volume:\s*([0-9.]+)", vres.stdout)
                if m:
                    pct = int(round(float(m.group(1)) * 100))
                    muted = "MUTED" in vres.stdout
                    vol_str = f"{pct}% 静音" if muted else f"{pct}%"
        except Exception:
            pass

    if not name:
        pactl = shutil.which("pactl")
        if pactl:
            try:
                res = subprocess.run(
                    [pactl, "get-default-source"],
                    capture_output=True,
                    text=True,
                    timeout=0.6,
                    check=False,
                )
                if res.returncode == 0 and res.stdout.strip():
                    raw = res.stdout.strip()
                    name = raw.split(".")[-2] if "." in raw else raw
            except Exception:
                pass

    if not name:
        name = "PipeWire 默认麦克风"
    if len(name) > 26:
        name = name[:25] + "…"
    return f"{name} ({vol_str})" if vol_str else name


SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2  # s16le
CHUNK_MS = 100
CHUNK_BYTES = int(SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH * CHUNK_MS / 1000)  # 3200 bytes


def compute_level(pcm: bytes) -> float:
    """Return perceptually scaled mic level in [0.0, 1.0] so whispers are visible."""
    if len(pcm) < 2:
        return 0.0
    n = len(pcm) // 2
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    sum_sq = 0.0
    for s in samples:
        sum_sq += s * s
    rms = math.sqrt(sum_sq / n) / 32768.0
    db = 20.0 * math.log10(max(rms, 1e-6))
    norm = (db + 55.0) / 49.0
    return max(0.0, min(1.0, norm))


def compute_rms_slices(pcm: bytes, slices: int = 5) -> list[float]:
    """Split a 100ms PCM chunk into 5 x 20ms linear RMS envelope slices in [0.0, 1.0]."""
    n = len(pcm) // 2
    if n <= 0:
        return [0.0] * slices
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    step = max(1, n // slices)
    out: list[float] = []
    for i in range(slices):
        start = i * step
        end = n if i == slices - 1 else min(n, start + step)
        seg = samples[start:end]
        if not seg:
            out.append(0.0)
            continue
        sum_sq = 0.0
        for s in seg:
            sum_sq += s * s
        out.append(math.sqrt(sum_sq / len(seg)) / 32768.0)
    return out


def write_pcm_to_wav(pcm: bytes, path: Path) -> Path:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return path


class PipeWireAudioCapture:
    """Streams raw 16 kHz mono s16le PCM from PipeWire's default audio source."""

    def __init__(
        self,
        on_chunk: Callable[[bytes], None],
        on_level: Callable[[float], None] | None = None,
        on_rms_slices: Callable[[list[float]], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self._on_chunk = on_chunk
        self._on_level = on_level
        self._on_rms_slices = on_rms_slices
        self._on_error = on_error
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def _build_command(self) -> list[str]:
        parec = shutil.which("parec")
        if parec:
            return [
                parec,
                f"--rate={SAMPLE_RATE}",
                f"--channels={CHANNELS}",
                "--format=s16le",
                "--raw",
                "--latency-msec=40",
            ]
        pw_record = shutil.which("pw-record")
        if pw_record:
            return [
                pw_record,
                "--rate", str(SAMPLE_RATE),
                "--channels", str(CHANNELS),
                "--format", "s16",
                "-",
            ]
        raise RuntimeError("未找到 parec 或 pw-record，无法采集 PipeWire 音频")

    def start(self) -> None:
        if self._proc is not None:
            return
        self._stop_event.clear()
        cmd = self._build_command()
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        buf = bytearray()
        is_pw_wav = Path(proc.args[0]).name == "pw-record"
        header_skipped = not is_pw_wav
        try:
            while not self._stop_event.is_set():
                data = proc.stdout.read(CHUNK_BYTES)
                if not data:
                    break
                buf.extend(data)
                if not header_skipped:
                    if len(buf) < 44:
                        continue
                    # pw-record writes a 44-byte RIFF WAV header when outputting to '-'
                    if buf[:4] == b"RIFF":
                        del buf[:44]
                    header_skipped = True
                while len(buf) >= CHUNK_BYTES:
                    chunk = bytes(buf[:CHUNK_BYTES])
                    del buf[:CHUNK_BYTES]
                    if self._on_rms_slices is not None:
                        self._on_rms_slices(compute_rms_slices(chunk, slices=5))
                    elif self._on_level is not None:
                        self._on_level(compute_level(chunk))
                    self._on_chunk(chunk)
        except Exception as exc:
            if not self._stop_event.is_set() and self._on_error is not None:
                self._on_error(f"音频采集异常: {exc}")
        finally:
            if not self._stop_event.is_set() and proc.poll() not in (None, 0):
                err_txt = ""
                try:
                    if proc.stderr is not None:
                        err_txt = proc.stderr.read().decode("utf-8", errors="ignore").strip()
                except Exception:
                    pass
                if self._on_error is not None:
                    self._on_error(err_txt or "PipeWire 录音进程意外退出")

    def stop(self) -> None:
        self._stop_event.set()
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
