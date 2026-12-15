"""Alibaba Cloud Bailian qwen3-asr-flash-realtime WebSocket streaming client."""

from __future__ import annotations

import base64
import json
import queue
import threading
import uuid
from typing import Callable

import websocket

from .config import LiveConfig, VAD_PRESETS


class BailianRealtimeAsrSession:
    """Manages one bidirectional WebSocket session with qwen3-asr-flash-realtime."""

    def __init__(
        self,
        cfg: LiveConfig,
        corpus_text: str,
        on_interim: Callable[[str], None],
        on_completed: Callable[[str], None],
        on_status: Callable[[str], None],
        on_error: Callable[[str], None],
        on_closed: Callable[[], None],
    ) -> None:
        self._cfg = cfg
        self._corpus_text = corpus_text.strip()
        self._on_interim = on_interim
        self._on_completed = on_completed
        self._on_status = on_status
        self._on_error = on_error
        self._on_closed = on_closed

        self._ws_app: websocket.WebSocketApp | None = None
        self._ws_thread: threading.Thread | None = None
        self._sender_thread: threading.Thread | None = None
        self._send_queue: queue.Queue[str | None] = queue.Queue(maxsize=400)

        self._ready_event = threading.Event()
        self._finished_event = threading.Event()
        self._closed = threading.Event()
        self._stopping = False
        self._last_interim = ""
        self._received_completed_since_interim = True

    def start(self) -> None:
        if not self._cfg.api_key or self._cfg.api_key.startswith("REPLACE_WITH"):
            raise RuntimeError("请先在 ~/.config/vocotype/config.json 填入有效的百炼 API Key")

        headers = [
            f"Authorization: Bearer {self._cfg.api_key}",
            "OpenAI-Beta: realtime=v1",
        ]
        self._ws_app = websocket.WebSocketApp(
            self._cfg.realtime_url,
            header=headers,
            on_open=self._handle_open,
            on_message=self._handle_message,
            on_error=self._handle_error,
            on_close=self._handle_close,
        )
        self._ws_thread = threading.Thread(
            target=self._run_ws,
            daemon=True,
        )
        self._ws_thread.start()

    def _run_ws(self) -> None:
        assert self._ws_app is not None
        # Connect directly (no HTTP proxy) for lowest latency to Bailian Beijing.
        self._ws_app.run_forever(ping_interval=20, ping_timeout=10)
        self._closed.set()
        self._finished_event.set()
        self._on_closed()

    def _handle_open(self, ws: websocket.WebSocketApp) -> None:
        self._on_status("已连接百炼实时流式服务，正在初始化科研词表…")
        _, threshold = VAD_PRESETS.get(self._cfg.vad_mode, ("轻语 (0.15)", 0.15))

        if threshold is None:
            turn_detection = None
        else:
            turn_detection = {
                "type": "server_vad",
                "threshold": threshold,
                "silence_duration_ms": self._cfg.silence_ms,
            }

        transcription_cfg: dict = {}
        full_corpus = self._corpus_text
        extra = self._cfg.extra_corpus.strip()
        if extra and extra not in full_corpus:
            full_corpus = (full_corpus + "\n" + extra).strip()
        if full_corpus:
            transcription_cfg["corpus"] = {"text": full_corpus}

        session_obj: dict = {
            "modalities": ["text"],
            "input_audio_format": "pcm",
            "sample_rate": 16000,
            "turn_detection": turn_detection,
        }
        if transcription_cfg:
            session_obj["input_audio_transcription"] = transcription_cfg

        init_payload = {
            "event_id": f"evt_{uuid.uuid4().hex[:12]}",
            "type": "session.update",
            "session": session_obj,
        }
        ws.send(json.dumps(init_payload, ensure_ascii=False))
        self._ready_event.set()
        self._sender_thread = threading.Thread(target=self._send_loop, daemon=True)
        self._sender_thread.start()

    def _send_loop(self) -> None:
        while not self._closed.is_set():
            try:
                item = self._send_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if item is None:
                break
            ws = self._ws_app
            if ws is None or self._closed.is_set():
                break
            try:
                ws.send(item)
            except Exception as exc:
                if not self._stopping:
                    self._on_error(f"发送音频流失败: {exc}")
                break

    def _handle_message(self, _ws: websocket.WebSocketApp, raw: str) -> None:
        try:
            event = json.loads(raw)
        except Exception:
            return
        etype = event.get("type", "")

        if etype == "session.updated":
            mode_label = VAD_PRESETS.get(self._cfg.vad_mode, ("", 0.15))[0]
            self._on_status(f"正在实时监听（百炼 Qwen3-ASR · {mode_label}）")
        elif etype == "input_audio_buffer.speech_started":
            self._on_status("检测到语音，正在实时识别…")
        elif etype == "input_audio_buffer.speech_stopped":
            self._on_status("停顿断句，正在定稿…")
        elif etype == "conversation.item.input_audio_transcription.text":
            text = str(event.get("text", "") or "")
            stash = str(event.get("stash", "") or "")
            combined = (text + stash).strip()
            if combined:
                self._last_interim = combined
                self._received_completed_since_interim = False
                self._on_interim(combined)
        elif etype == "conversation.item.input_audio_transcription.completed":
            transcript = str(event.get("transcript", "") or "").strip()
            self._last_interim = ""
            self._received_completed_since_interim = True
            self._on_interim("")
            if transcript:
                self._on_completed(transcript)
            if not self._stopping:
                self._on_status("正在实时监听（等待下一句…）")
        elif etype == "session.finished":
            self._finished_event.set()
        elif etype == "error":
            err = event.get("error") or {}
            msg = err.get("message") or str(event)
            self._on_error(f"百炼服务端错误: {msg}")

    def _handle_error(self, _ws: websocket.WebSocketApp, err: object) -> None:
        if not self._stopping:
            self._on_error(f"WebSocket 连接异常: {err}")

    def _handle_close(self, _ws: websocket.WebSocketApp, _code: object, _reason: object) -> None:
        self._closed.set()
        self._finished_event.set()

    def send_pcm(self, pcm: bytes) -> None:
        if self._stopping or self._closed.is_set() or not pcm:
            return
        if not self._ready_event.is_set():
            return
        msg = json.dumps(
            {
                "event_id": f"evt_{uuid.uuid4().hex[:12]}",
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(pcm).decode("ascii"),
            }
        )
        try:
            self._send_queue.put_nowait(msg)
        except queue.Full:
            # Drop oldest chunk under severe congestion rather than blocking audio thread
            try:
                self._send_queue.get_nowait()
                self._send_queue.put_nowait(msg)
            except Exception:
                pass

    def commit_utterance(self) -> None:
        """Manually commit current audio buffer (useful in manual/no-VAD mode)."""
        if self._stopping or self._closed.is_set() or not self._ready_event.is_set():
            return
        msg = json.dumps(
            {
                "event_id": f"evt_{uuid.uuid4().hex[:12]}",
                "type": "input_audio_buffer.commit",
            }
        )
        try:
            self._send_queue.put_nowait(msg)
        except queue.Full:
            pass

    def stop(self) -> None:
        if self._stopping:
            return
        self._stopping = True

        # Ask server to flush & finalize any in-flight utterance before closing
        if self._ready_event.is_set() and not self._closed.is_set():
            _, threshold = VAD_PRESETS.get(self._cfg.vad_mode, ("", 0.15))
            try:
                if threshold is None:
                    self._send_queue.put(
                        json.dumps(
                            {
                                "event_id": f"evt_{uuid.uuid4().hex[:12]}",
                                "type": "input_audio_buffer.commit",
                            }
                        ),
                        timeout=0.3,
                    )
                self._send_queue.put(
                    json.dumps(
                        {
                            "event_id": f"evt_{uuid.uuid4().hex[:12]}",
                            "type": "session.finish",
                        }
                    ),
                    timeout=0.3,
                )
            except Exception:
                pass

        try:
            self._send_queue.put_nowait(None)
        except Exception:
            pass

        self._finished_event.wait(timeout=1.8)

        # Safety net: if stopping mid-sentence and server didn't emit completed, keep interim text
        if not self._received_completed_since_interim and self._last_interim:
            leftover = self._last_interim
            self._last_interim = ""
            self._received_completed_since_interim = True
            self._on_interim("")
            self._on_completed(leftover)

        ws = self._ws_app
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        if self._ws_thread is not None:
            self._ws_thread.join(timeout=1.5)
