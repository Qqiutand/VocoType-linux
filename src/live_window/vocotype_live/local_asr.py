"""Local CPU streaming + auto-segmenting ASR via vocotype-core & Bailian LLM polish."""

from __future__ import annotations

import base64
from collections import deque
import json
import math
import queue
import socket
import struct
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

import httpx

from .audio import CHUNK_MS, SAMPLE_RATE, write_pcm_to_wav
from .config import LiveConfig, vocotype_core_socket_path


RESEARCH_POLISH_SYSTEM_PROMPT = (
    "你是科研与编程语音转写润色助手。说话人日常从事科研（力学、光学、计算成像、物理、数学、机器学习）与 Linux / AI 编程开发。"
    "请将用户的中文/中英混合口述整理为准确、简洁、自然的技术或学术表达。\n"
    "规则：\n"
    "1. 只输出润色后的文本本身，不要解释，不要回答用户口述中的问题，不要添加寒暄或标题。\n"
    "2. 去除口语填充词（如“嗯、啊、然后、那个、就是说”）和重复口吃，保持原意与逻辑完整。\n"
    "3. 保留并规范专业英文术语、AI 工具名、代码标识符及数学/物理/光学/力学符号（如 vibe coding、Agent、subagent、"
    "Harness、MCP、Prompt、Git、Arch Linux、Wayland、single-pixel imaging、∇u、LaTeX、Hadamard、DIC、PSNR 等）。\n"
    "4. 结合上下文修正明显同音误识别（如剪贴板、会话、上屏、断裂、奇异性、F9/F10 等），合理补全标点与中英文空格。"
)


def _core_rpc(payload: dict[str, Any], timeout: float = 45.0) -> dict[str, Any]:
    sock_path = vocotype_core_socket_path()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(sock_path)
        s.sendall(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        chunks: list[bytes] = []
        while True:
            data = s.recv(65536)
            if not data:
                break
            chunks.append(data)
    return json.loads(b"".join(chunks).decode("utf-8"))


def ping_local_core() -> bool:
    try:
        res = _core_rpc({"type": "ping"}, timeout=2.0)
        return bool(res.get("success") and res.get("pong"))
    except Exception:
        return False


def transcribe_pcm_local_cpu(pcm: bytes) -> str:
    """Transcribe buffered 16 kHz mono s16le PCM using local CPU FunASR via vocotype-core."""
    if len(pcm) < 3200:  # < 100ms
        return ""
    with tempfile.NamedTemporaryFile(prefix="vocotype-live-", suffix=".wav", delete=False) as tf:
        wav_path = Path(tf.name)
    try:
        write_pcm_to_wav(pcm, wav_path)
        res = _core_rpc(
            {
                "type": "transcribe",
                "audio_path": str(wav_path),
                "long_mode": False,
            },
            timeout=60.0,
        )
        if not res.get("success"):
            raise RuntimeError(res.get("error") or "本地 FunASR 识别失败")
        return str(res.get("text", "")).strip()
    finally:
        try:
            wav_path.unlink(missing_ok=True)
        except Exception:
            pass


def _pcm_rms(pcm: bytes) -> float:
    n = len(pcm) // 2
    if n <= 0:
        return 0.0
    samples = struct.unpack(f"<{n}h", pcm[: n * 2])
    total = 0.0
    for s in samples:
        total += s * s
    return math.sqrt(total / n) / 32768.0


# Sensitivity presets for local adaptive energy VAD: (min_abs_rms, noise_multiplier)
LOCAL_VAD_PARAMS: dict[str, tuple[float, float] | None] = {
    "ultra_whisper": (0.0022, 1.8),
    "whisper": (0.0040, 2.2),
    "normal": (0.0085, 2.8),
    "manual": None,
}


class LocalStreamingAsrSession:
    """
    Pure-CPU offline long-session engine backed by vocotype-core:
      1) Feeds 600ms chunks into `asr_preview_start/feed/close` for real-time live preview;
      2) Uses adaptive whisper-friendly silence detection to auto-segment pauses and
         finalize each sentence through Contextual Paraformer (hotwords + punc + ITN);
      3) Never blocks the audio thread and queues segments sequentially so zero words drop.
    """

    def __init__(
        self,
        cfg: LiveConfig,
        on_interim: Callable[[str], None],
        on_completed: Callable[[str], None],
        on_status: Callable[[str], None],
        on_error: Callable[[str], None],
        on_closed: Callable[[], None],
    ) -> None:
        self._cfg = cfg
        self._on_interim = on_interim
        self._on_completed = on_completed
        self._on_status = on_status
        self._on_error = on_error
        self._on_closed = on_closed

        self._lock = threading.Lock()
        self._stopping = False
        self._closed = False

        # Adaptive noise floor & speech segmentation state
        self._pre_roll: deque[bytes] = deque(maxlen=4)  # 400ms pre-roll protects whisper onset
        self._noise_rms = 0.003
        self._noise_samples = 0
        self._in_speech = False
        self._speech_ms = 0
        self._silence_ms = 0
        self._segment_pcm = bytearray()
        self._max_segment_ms = 25000
        self._min_speech_ms = 400
        self._pause_commit_ms = max(600, cfg.silence_ms)

        # Preview streaming queue (commands: ("reset", b"") | ("chunk", bytes) | ("stop", b""))
        self._preview_q: queue.Queue[tuple[str, bytes]] = queue.Queue(maxsize=120)
        self._preview_thread: threading.Thread | None = None

        # Finalize transcribe queue (segments: bytes | None)
        self._final_q: queue.Queue[bytes | None] = queue.Queue(maxsize=32)
        self._final_thread: threading.Thread | None = None

    def start(self) -> None:
        if not ping_local_core():
            raise RuntimeError(
                "本地 vocotype-core 服务未运行。请执行: systemctl --user start vocotype-fcitx5-backend.service"
            )
        self._stopping = False
        self._closed = False
        self._preview_thread = threading.Thread(target=self._preview_loop, daemon=True)
        self._final_thread = threading.Thread(target=self._final_loop, daemon=True)
        self._preview_thread.start()
        self._final_thread.start()

        if LOCAL_VAD_PARAMS.get(self._cfg.vad_mode) is None:
            self._on_status("正在实时监听（本地纯 CPU · 手动断句模式，实时预览已开）")
        else:
            self._on_status("正在实时监听（本地纯 CPU · 自动停顿分段 + 实时预览）")

    def _enqueue_preview(self, op: str, data: bytes = b"") -> None:
        try:
            self._preview_q.put_nowait((op, data))
        except queue.Full:
            try:
                self._preview_q.get_nowait()
                self._preview_q.put_nowait((op, data))
            except Exception:
                pass

    def _preview_loop(self) -> None:
        session_id = ""
        chunk_bytes = 9600 * 2  # default 600ms @ 16kHz s16le
        pending = bytearray()
        preview_disabled = False

        def close_current() -> None:
            nonlocal session_id
            if session_id:
                try:
                    _core_rpc(
                        {"type": "asr_preview_close", "session_id": session_id, "flush": False},
                        timeout=3.0,
                    )
                except Exception:
                    pass
                session_id = ""

        def ensure_session() -> bool:
            nonlocal session_id, chunk_bytes, preview_disabled
            if preview_disabled:
                return False
            if session_id:
                return True
            try:
                res = _core_rpc({"type": "asr_preview_start"}, timeout=15.0)
                if res.get("success") and res.get("session_id"):
                    session_id = str(res["session_id"])
                    samples = int(res.get("chunk_samples") or 9600)
                    chunk_bytes = max(3200, samples * 2)
                    return True
                preview_disabled = True
                return False
            except Exception:
                preview_disabled = True
                return False

        try:
            while True:
                op, data = self._preview_q.get()
                if op == "stop":
                    close_current()
                    break
                if op == "reset":
                    pending.clear()
                    close_current()
                    self._on_interim("")
                    continue
                if op == "chunk":
                    if preview_disabled:
                        continue
                    pending.extend(data)
                    if len(pending) < chunk_bytes:
                        continue
                    if not ensure_session():
                        pending.clear()
                        continue
                    while len(pending) >= chunk_bytes:
                        # If queue backed up with a reset/stop, abandon stale preview chunks
                        if not self._preview_q.empty():
                            break
                        piece = bytes(pending[:chunk_bytes])
                        del pending[:chunk_bytes]
                        try:
                            res = _core_rpc(
                                {
                                    "type": "asr_preview_feed",
                                    "session_id": session_id,
                                    "pcm16": base64.b64encode(piece).decode("ascii"),
                                    "is_final": False,
                                },
                                timeout=8.0,
                            )
                            if res.get("success"):
                                txt = str(res.get("text", "") or "").strip()
                                if txt and not self._stopping:
                                    self._on_interim(txt)
                            else:
                                # Session may have timed out on worker side; reopen cleanly next time
                                session_id = ""
                                break
                        except Exception:
                            session_id = ""
                            break
        finally:
            close_current()

    def _final_loop(self) -> None:
        try:
            while True:
                pcm = self._final_q.get()
                if pcm is None:
                    break
                if len(pcm) < int(SAMPLE_RATE * 2 * 0.25):  # ignore < 250ms blips
                    continue
                try:
                    self._on_status("本地纯 CPU 正在精修定稿（本地热词 + 标点）…")
                    text = transcribe_pcm_local_cpu(pcm)
                    if text:
                        self._on_completed(text)
                    if not self._stopping:
                        self._on_status("正在实时监听（本地纯 CPU · 等待下一句…）")
                except Exception as exc:
                    self._on_error(f"本地识别失败: {exc}")
        finally:
            self._closed = True
            self._on_interim("")
            self._on_closed()

    def send_pcm(self, pcm: bytes) -> None:
        if self._stopping or not pcm:
            return

        vad_params = LOCAL_VAD_PARAMS.get(self._cfg.vad_mode)
        commit_payload: bytes | None = None

        with self._lock:
            if vad_params is None:
                # Manual mode: buffer everything and stream live preview continuously
                self._in_speech = True
                self._speech_ms += CHUNK_MS
                self._segment_pcm.extend(pcm)
                self._enqueue_preview("chunk", pcm)
                return

            min_abs_rms, mult = vad_params
            rms = _pcm_rms(pcm)

            if not self._in_speech:
                # Slowly track ambient room noise floor while silent
                if self._noise_samples < 5:
                    self._noise_rms = (
                        rms if self._noise_samples == 0 else min(self._noise_rms, rms)
                    )
                    self._noise_samples += 1
                else:
                    # Slow EMA only when rms is near floor
                    if rms < max(self._noise_rms * 1.5, min_abs_rms):
                        self._noise_rms = 0.92 * self._noise_rms + 0.08 * rms

                thresh = max(self._noise_rms * mult, min_abs_rms)
                if rms >= thresh:
                    self._in_speech = True
                    self._speech_ms = CHUNK_MS
                    self._silence_ms = 0
                    self._segment_pcm.clear()
                    # Prepend pre-roll so whisper onset is preserved
                    for prev in self._pre_roll:
                        self._segment_pcm.extend(prev)
                        self._enqueue_preview("chunk", prev)
                    self._pre_roll.clear()
                    self._segment_pcm.extend(pcm)
                    self._enqueue_preview("chunk", pcm)
                    self._on_status("检测到语音，本地纯 CPU 实时预览中…")
                else:
                    self._pre_roll.append(pcm)
            else:
                self._segment_pcm.extend(pcm)
                self._enqueue_preview("chunk", pcm)

                # Use a slightly lower release threshold (hysteresis) so soft endings aren't cut early
                release_thresh = max(self._noise_rms * (mult * 0.78), min_abs_rms * 0.78)
                if rms >= release_thresh:
                    self._speech_ms += CHUNK_MS
                    self._silence_ms = 0
                else:
                    self._silence_ms += CHUNK_MS

                seg_ms = int(len(self._segment_pcm) * 1000 / (SAMPLE_RATE * 2))
                reached_pause = (
                    self._speech_ms >= self._min_speech_ms
                    and self._silence_ms >= self._pause_commit_ms
                )
                reached_max = seg_ms >= self._max_segment_ms

                if reached_pause or reached_max:
                    commit_payload = bytes(self._segment_pcm)
                    self._segment_pcm.clear()
                    self._in_speech = False
                    self._speech_ms = 0
                    self._silence_ms = 0
                    self._enqueue_preview("reset")

        if commit_payload:
            try:
                self._final_q.put_nowait(commit_payload)
            except queue.Full:
                self._on_error("本地识别队列已满，请稍候")

    def commit_utterance(self) -> None:
        """Manually commit current buffered speech without stopping recording."""
        commit_payload: bytes | None = None
        with self._lock:
            if self._segment_pcm:
                commit_payload = bytes(self._segment_pcm)
                self._segment_pcm.clear()
            self._in_speech = False
            self._speech_ms = 0
            self._silence_ms = 0
            self._enqueue_preview("reset")
        if commit_payload:
            try:
                self._final_q.put_nowait(commit_payload)
            except queue.Full:
                pass

    def stop(self) -> None:
        if self._stopping:
            return
        self._stopping = True

        leftover: bytes | None = None
        with self._lock:
            if self._segment_pcm and self._speech_ms >= 250:
                leftover = bytes(self._segment_pcm)
            self._segment_pcm.clear()
            self._in_speech = False
            self._speech_ms = 0
            self._silence_ms = 0

        self._enqueue_preview("stop")
        if leftover:
            try:
                self._final_q.put(leftover, timeout=2.0)
            except Exception:
                pass
        try:
            self._final_q.put(None, timeout=2.0)
        except Exception:
            pass

        if self._preview_thread is not None:
            self._preview_thread.join(timeout=3.0)
        if self._final_thread is not None:
            self._final_thread.join(timeout=30.0)


def polish_research_text(text: str, cfg: LiveConfig) -> str:
    """Polish dictated text with Bailian OpenAI-compatible API."""
    clean = text.strip()
    if not clean:
        return ""

    if not cfg.api_key or cfg.api_key.startswith("REPLACE_WITH"):
        raise RuntimeError("请先在 ~/.config/vocotype/config.json 填入有效的百炼 API Key")

    endpoint = cfg.polish_endpoint.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        if endpoint.endswith("/v1"):
            endpoint = endpoint + "/chat/completions"
        else:
            endpoint = endpoint + "/chat/completions"

    system_prompt = cfg.custom_polish_prompt.strip() or RESEARCH_POLISH_SYSTEM_PROMPT
    body = {
        "model": cfg.polish_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": clean},
        ],
        "temperature": 0.1,
        "enable_thinking": False,
    }
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }

    def _post(trust_env: bool) -> httpx.Response:
        with httpx.Client(timeout=25.0, trust_env=trust_env) as client:
            return client.post(endpoint, headers=headers, json=body)

    try:
        resp = _post(trust_env=False)
    except httpx.RequestError:
        resp = _post(trust_env=True)

    if resp.status_code != 200:
        raise RuntimeError(f"百炼润色请求失败 (HTTP {resp.status_code}): {resp.text[:240]}")
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("百炼润色返回为空")
    content = str(choices[0].get("message", {}).get("content", "")).strip()
    return content or clean
