"""Minimalist editorial Qt6 real-time voice window for Linux."""

from __future__ import annotations

from collections import deque
import math
import os
import shutil
import subprocess
import sys
import threading
import time

from PySide6.QtCore import QEvent, QPointF, Qt, QRectF, QSize, QTimer, Signal, QObject
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .audio import PipeWireAudioCapture, get_default_mic_info
from .clipboard import copy_to_clipboard
from .config import (
    AcademicLexicon,
    LiveConfig,
    METER_STYLES,
    SCENE_PRESETS,
    VAD_PRESETS,
    build_cloud_corpus,
    load_academic_lexicon,
    load_live_config,
    save_live_prefs,
    save_shared_api_settings,
    shared_config_path,
    terms_yaml_path,
    vocotype_config_dir,
)
from .history import (
    HistoryEntry,
    append_history,
    history_jsonl_path,
    load_history,
    load_live_draft,
    save_live_draft,
)
from .local_asr import (
    LOCAL_VAD_PARAMS,
    LocalStreamingAsrSession,
    ping_local_core,
    polish_research_text,
)
from .realtime_asr import BailianRealtimeAsrSession
from .shortcuts import (
    apply_kde_global_shortcut,
    open_kde_shortcuts_settings,
    read_kde_global_shortcut,
)
from .single_instance import ControlSocketServer, send_control_command


# Monochrome + royal-blue editorial palette
THEME = {
    "paper": "#ffffff",
    "band": "#fafafa",
    "band_alt": "#f4f4f5",
    "ink": "#111827",
    "ink_black": "#18181b",
    "ink_black_hover": "#27272a",
    "muted": "#6b7280",
    "subtle": "#9ca3af",
    "line": "#e5e7eb",
    "border": "#d1d5db",
    "border_dark": "#9ca3af",
    "accent": "#1d4ed8",
    "accent_border": "#2563eb",
    "accent_tint": "#eff6ff",
    "crimson": "#991b1b",
    "crimson_hover": "#7f1d1d",
    "crimson_tint": "#fef2f2",
    "green": "#15803d",
}


def _build_editorial_stylesheet() -> str:
    t = THEME
    return f"""
    QMainWindow, QWidget#RootCanvas {{
        background-color: {t['paper']};
        color: {t['ink']};
    }}
    QFrame#HeaderBand {{
        background-color: {t['paper']};
        border: none;
        border-bottom: 1px solid {t['line']};
    }}
    QFrame#ToolbarBand {{
        background-color: {t['paper']};
        border: none;
        border-bottom: 1px solid {t['line']};
    }}
    QFrame#FooterBand {{
        background-color: {t['band']};
        border: none;
        border-top: 1px solid {t['line']};
    }}
    QFrame#VDivider {{
        background-color: {t['line']};
        border: none;
        max-width: 1px;
        min-width: 1px;
    }}
    QLabel#Monogram {{
        background-color: {t['ink_black']};
        color: #ffffff;
        font-family: "Noto Serif CJK SC", "Source Han Serif SC", "Georgia", serif;
        font-size: 13px;
        font-weight: 700;
        border-radius: 2px;
    }}
    QLabel#BrandSerif {{
        color: {t['ink']};
        font-family: "Noto Serif CJK SC", "Source Han Serif SC", "Georgia", serif;
        font-size: 14px;
        font-weight: 700;
    }}
    QLabel#BrandSub {{
        color: {t['muted']};
        font-size: 12px;
    }}
    QLabel#SectionIndex {{
        color: {t['muted']};
        font-family: "JetBrains Mono", "Fira Code", "Consolas", monospace;
        font-size: 11.5px;
    }}
    QLabel#SectionTitle {{
        color: {t['ink']};
        font-family: "Noto Serif CJK SC", "Source Han Serif SC", sans-serif;
        font-size: 14px;
        font-weight: 700;
    }}
    QLabel#EyebrowBlue {{
        color: {t['accent']};
        font-family: "JetBrains Mono", "Inter", sans-serif;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.6px;
    }}
    QLabel#StatusCaption {{
        color: {t['muted']};
        font-size: 12px;
    }}
    QLabel#FormLabel {{
        color: {t['ink']};
        font-size: 12.5px;
        font-weight: 500;
    }}
    QLabel#FormHint {{
        color: {t['muted']};
        font-size: 11.5px;
    }}
    QLabel#MonoCounter {{
        color: {t['muted']};
        font-family: "JetBrains Mono", "Consolas", monospace;
        font-size: 11px;
    }}
    QPushButton#InkPrimaryBtn {{
        background-color: {t['ink_black']};
        color: #ffffff;
        border: 1px solid {t['ink_black']};
        border-radius: 3px;
        padding: 5px 14px;
        font-size: 12.5px;
        font-weight: 600;
    }}
    QPushButton#InkPrimaryBtn:hover {{
        background-color: {t['ink_black_hover']};
    }}
    QPushButton#InkPrimaryBtn[recording="true"] {{
        background-color: {t['crimson']};
        border-color: {t['crimson']};
    }}
    QPushButton#InkPrimaryBtn[recording="true"]:hover {{
        background-color: {t['crimson_hover']};
    }}
    QPushButton#FlatBtn {{
        background-color: {t['paper']};
        color: {t['ink']};
        border: 1px solid {t['border']};
        border-radius: 3px;
        padding: 4px 10px;
        font-size: 12px;
    }}
    QPushButton#FlatBtn:hover:enabled {{
        background-color: {t['band']};
        border-color: {t['border_dark']};
    }}
    QPushButton#FlatBtn:checked {{
        background-color: {t['accent_tint']};
        color: {t['accent']};
        border-color: {t['accent_border']};
        font-weight: 600;
    }}
    QPushButton#FlatBtn:disabled {{
        color: {t['subtle']};
        border-color: {t['line']};
        background-color: {t['band']};
    }}
    QPushButton#FlatDangerBtn {{
        background-color: {t['paper']};
        color: {t['muted']};
        border: 1px solid {t['border']};
        border-radius: 3px;
        padding: 4px 10px;
        font-size: 12px;
    }}
    QPushButton#FlatDangerBtn:hover {{
        background-color: {t['crimson_tint']};
        color: {t['crimson']};
        border-color: #fca5a5;
    }}
    QPushButton#SegLeft {{
        background-color: {t['paper']};
        color: {t['muted']};
        border: 1px solid {t['border']};
        border-top-left-radius: 2px;
        border-bottom-left-radius: 2px;
        border-top-right-radius: 0px;
        border-bottom-right-radius: 0px;
        padding: 3px 11px;
        min-width: 34px;
        font-size: 12px;
    }}
    QPushButton#SegMid {{
        background-color: {t['paper']};
        color: {t['muted']};
        border: 1px solid {t['border']};
        border-left: none;
        border-radius: 0px;
        padding: 3px 11px;
        min-width: 34px;
        font-size: 12px;
    }}
    QPushButton#SegRight {{
        background-color: {t['paper']};
        color: {t['muted']};
        border: 1px solid {t['border']};
        border-left: none;
        border-top-left-radius: 0px;
        border-bottom-left-radius: 0px;
        border-top-right-radius: 2px;
        border-bottom-right-radius: 2px;
        padding: 3px 11px;
        min-width: 34px;
        font-size: 12px;
    }}
    QPushButton#SegLeft:checked, QPushButton#SegMid:checked, QPushButton#SegRight:checked {{
        background-color: {t['accent_tint']};
        color: {t['accent']};
        border: 1px solid {t['accent_border']};
        font-weight: 600;
    }}
    QComboBox, QLineEdit, QSpinBox, QKeySequenceEdit {{
        background-color: {t['paper']};
        color: {t['ink']};
        border: 1px solid {t['border']};
        border-radius: 2px;
        padding: 4px 8px;
        font-size: 12px;
        min-height: 20px;
    }}
    QComboBox {{
        padding: 3px 22px 3px 8px;
    }}
    QLineEdit:focus, QSpinBox:focus, QKeySequenceEdit:focus, QComboBox:hover {{
        border-color: {t['accent_border']};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: top right;
        width: 18px;
        border: none;
    }}
    QComboBox::down-arrow {{
        image: none;
        width: 0px;
        height: 0px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {t['paper']};
        color: {t['ink']};
        border: 1px solid {t['border']};
        selection-background-color: {t['accent_tint']};
        selection-color: {t['accent']};
        outline: none;
    }}
    QPlainTextEdit#ManuscriptEdit {{
        background-color: {t['paper']};
        color: {t['ink']};
        border: none;
        padding: 6px 18px 12px 18px;
        selection-background-color: {t['accent_tint']};
        selection-color: {t['accent']};
    }}
    QPlainTextEdit#FormTextEdit {{
        background-color: {t['paper']};
        color: {t['ink']};
        border: 1px solid {t['border']};
        border-radius: 2px;
        padding: 6px 8px;
        font-size: 12px;
        selection-background-color: {t['accent_tint']};
        selection-color: {t['accent']};
    }}
    QPlainTextEdit#FormTextEdit:focus {{
        border-color: {t['accent_border']};
    }}
    QFrame#StreamStrip {{
        background-color: {t['band']};
        border: none;
        border-top: 1px solid {t['line']};
        border-left: 3px solid transparent;
    }}
    QFrame#StreamStrip[active="true"] {{
        background-color: {t['accent_tint']};
        border-top: 1px solid #bfdbfe;
        border-left: 3px solid {t['accent']};
    }}
    QLabel#StreamTag {{
        color: {t['subtle']};
        font-family: "JetBrains Mono", "Consolas", monospace;
        font-size: 10.5px;
        font-weight: 700;
    }}
    QLabel#StreamTag[active="true"] {{
        color: {t['accent']};
    }}
    QLabel#StreamContent {{
        color: {t['muted']};
        font-size: 12.5px;
    }}
    QLabel#StreamContent[active="true"] {{
        color: {t['ink']};
    }}
    QScrollArea#EditorialScroll {{
        background-color: {t['paper']};
        border: none;
    }}
    QFrame#EditorialCard {{
        background-color: {t['paper']};
        border: 1px solid {t['line']};
        border-radius: 2px;
    }}
    QFrame#EditorialCard:hover {{
        border-color: {t['border']};
    }}
    """


class EditorialComboBox(QComboBox):
    """Flat 2px-radius dropdown with a razor-sharp vector chevron."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(THEME["muted"]), 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        cx = self.width() - 11.0
        cy = self.height() / 2.0 + 0.5
        path = QPainterPath()
        path.moveTo(cx - 3.2, cy - 1.8)
        path.lineTo(cx, cy + 1.6)
        path.lineTo(cx + 3.2, cy - 1.8)
        p.drawPath(path)


class SquareCheckBox(QCheckBox):
    """Crisp 13x13 square editorial checkbox."""

    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = self.fontMetrics()
        return QSize(14 + 6 + fm.horizontalAdvance(self.text()) + 4, max(22, fm.height() + 4))

    def hitButton(self, pos) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        box_s = 13.0
        y = (self.height() - box_s) / 2.0
        box = QRectF(0.5, y, box_s, box_s)
        checked = self.isChecked()

        if checked:
            p.setPen(QPen(QColor(THEME["accent_border"]), 1.0))
            p.setBrush(QColor(THEME["accent"]))
        else:
            p.setPen(QPen(QColor(THEME["border_dark"]), 1.0))
            p.setBrush(QColor(THEME["paper"]))
        p.drawRoundedRect(box, 2.0, 2.0)

        if checked:
            pen = QPen(QColor("#ffffff"), 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            chk = QPainterPath()
            chk.moveTo(3.5, y + 6.8)
            chk.lineTo(6.0, y + 9.4)
            chk.lineTo(10.6, y + 4.0)
            p.drawPath(chk)

        p.setPen(QColor(THEME["ink"] if checked else THEME["muted"]))
        f = self.font()
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(
            QRectF(box_s + 6.0, 0.0, self.width() - box_s - 6.0, float(self.height())),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )


class KeycapButton(QPushButton):
    """Bordered button with inline kbd badge just like '[全文检索 Ctrl K]'."""

    def __init__(self, label: str, kbd: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._label = label
        self._kbd = kbd
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(29)

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = self.fontMetrics()
        w = 10 + fm.horizontalAdvance(self._label) + 7 + fm.horizontalAdvance(self._kbd) + 12 + 8
        return QSize(w, 29)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        hovered = self.underMouse() and self.isEnabled()
        bg = QColor(THEME["band"] if hovered else THEME["paper"])
        border = QColor(THEME["border_dark"] if hovered else THEME["border"])
        p.setPen(QPen(border, 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 3.0, 3.0)

        f = self.font()
        f.setPixelSize(12)
        f.setWeight(QFont.Weight.Medium)
        p.setFont(f)
        p.setPen(QColor(THEME["ink"] if self.isEnabled() else THEME["subtle"]))
        fm = p.fontMetrics()
        lw = fm.horizontalAdvance(self._label)
        p.drawText(
            QRectF(10.0, 0.0, lw + 2.0, float(self.height())),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._label,
        )

        kf = QFont("JetBrains Mono", 9)
        kf.setPixelSize(10)
        p.setFont(kf)
        kfm = p.fontMetrics()
        kw = kfm.horizontalAdvance(self._kbd) + 9.0
        kh = 17.0
        kx = self.width() - kw - 6.0
        ky = (self.height() - kh) / 2.0
        p.setPen(QPen(QColor(THEME["line"]), 1.0))
        p.setBrush(QColor(THEME["band_alt"]))
        p.drawRoundedRect(QRectF(kx, ky, kw, kh), 2.0, 2.0)
        p.setPen(QColor(THEME["muted"]))
        p.drawText(QRectF(kx, ky, kw, kh), Qt.AlignmentFlag.AlignCenter, self._kbd)


def _rms_to_db(rms: float) -> float:
    return max(-62.0, min(0.0, 20.0 * math.log10(max(rms, 1e-6))))


class AdaptiveAudioMeterModel:
    """Real dB + noise-floor + SNR + auto-gained 5-second (250 x 20ms) acoustic telemetry model."""

    def __init__(self, history_len: int = 250) -> None:
        self.history_len = history_len
        self.reset()

    def reset(self) -> None:
        self.floor_rms: float | None = None
        self.env_peak: float = 0.012
        self.db_history: deque[float] = deque([-62.0] * self.history_len, maxlen=self.history_len)
        self.history: deque[float] = deque([0.0] * self.history_len, maxlen=self.history_len)
        self.clip_history: deque[bool] = deque([False] * self.history_len, maxlen=self.history_len)
        self.latest_norm: float = 0.0
        self.latest_db: float = -62.0
        self.latest_clip: bool = False
        self.has_signal: bool = False

    def floor_db(self) -> float:
        return _rms_to_db(self.floor_rms if self.floor_rms is not None else 0.0038)

    def vad_threshold_db(self, vad_mode: str) -> float | None:
        params = LOCAL_VAD_PARAMS.get(vad_mode)
        if params is None:
            return None
        min_abs_rms, mult = params
        base_floor = self.floor_rms if self.floor_rms is not None else 0.0038
        thresh_rms = max(base_floor * mult, min_abs_rms)
        return _rms_to_db(thresh_rms)

    def current_snr_db(self) -> float:
        if not self.has_signal:
            return 0.0
        return max(0.0, self.latest_db - self.floor_db())

    def push_rms_slices(self, slices: list[float]) -> tuple[float, bool]:
        chunk_max = 0.0
        chunk_max_db = -62.0
        chunk_clip = False
        for rms in slices:
            r = max(0.0, float(rms))
            db = _rms_to_db(r)
            if self.floor_rms is None:
                self.floor_rms = min(r, 0.015)
            elif r < self.floor_rms:
                self.floor_rms = 0.72 * self.floor_rms + 0.28 * r
            elif r < max(self.floor_rms * 2.0, 0.006):
                self.floor_rms = 0.985 * self.floor_rms + 0.015 * r

            gate = max(self.floor_rms * 1.45, 0.0012)
            excess = max(0.0, r - gate)

            if excess > self.env_peak:
                self.env_peak = 0.35 * self.env_peak + 0.65 * excess
            else:
                self.env_peak = max(0.008, self.env_peak * 0.996)

            if excess <= 0.0:
                norm = 0.0
            else:
                norm = min(1.0, (excess / max(self.env_peak, 0.008)) ** 0.70)

            is_clip = db > -5.5
            self.db_history.append(db)
            self.history.append(norm)
            self.clip_history.append(is_clip)
            if norm > chunk_max:
                chunk_max = norm
            if db > chunk_max_db:
                chunk_max_db = db
            if is_clip:
                chunk_clip = True

        self.has_signal = True
        self.latest_norm = chunk_max
        self.latest_db = chunk_max_db
        self.latest_clip = chunk_clip
        return chunk_max, chunk_clip


class MicLevelBar(QWidget):
    """Toolbar mic indicator: continuous horizontal VU bar (bar mode) or compact 5s-wave toggle badge."""

    style_toggled = Signal(str)

    def __init__(self, style: str = "bar", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._style = style if style in METER_STYLES else "bar"
        self._active = False
        self._target = 0.0
        self._level = 0.0
        self._peak = 0.0
        self._clip = False
        self._peak_hold_ticks = 0

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_style_geometry()

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _apply_style_geometry(self) -> None:
        if self._style == "waveform_5s":
            self.setFixedSize(72, 20)
            self.setToolTip("当前显示下方 5 秒全宽电平波形（点击切换回顶部横向音量条）")
        else:
            self.setFixedSize(92, 18)
            self.setToolTip("麦克风实时音量条（已自动扣除环境底噪 · 点击切换为 5 秒历史波形）")

    def set_meter_style(self, style: str) -> None:
        norm = style if style in METER_STYLES else "bar"
        if norm == self._style:
            return
        self._style = norm
        self._apply_style_geometry()
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            next_style = "waveform_5s" if self._style == "bar" else "bar"
            self.set_meter_style(next_style)
            self.style_toggled.emit(next_style)
            event.accept()
            return
        super().mousePressEvent(event)

    def set_active(self, active: bool) -> None:
        self._active = active
        if not active:
            self._target = 0.0
            self._level = 0.0
            self._peak = 0.0
            self._clip = False
            self._peak_hold_ticks = 0
        self.update()

    def set_level(self, level: float, clip: bool = False) -> None:
        clamped = max(0.0, min(1.0, level))
        self._target = clamped
        self._clip = clip
        if clamped > self._level:
            self._level = clamped
        if clamped >= self._peak:
            self._peak = clamped
            self._peak_hold_ticks = 14
        self.update()

    def _tick(self) -> None:
        if not self._active:
            return
        dirty = False
        if self._level > self._target:
            self._level = max(self._target, self._level * 0.84)
            dirty = True
        elif self._level < self._target:
            self._level = min(self._target, self._level + (self._target - self._level) * 0.5)
            dirty = True
        if self._target > 0.01:
            self._target *= 0.90
            dirty = True
        if self._peak_hold_ticks > 0:
            self._peak_hold_ticks -= 1
        elif self._peak > self._level:
            self._peak = max(self._level, self._peak - 0.025)
            dirty = True
        if dirty and self._style == "bar":
            self.update()

    def _paint_mic_glyph(self, p: QPainter, x_off: float, cy: float) -> None:
        mic_active_c = QColor(THEME["crimson"] if self._clip else THEME["accent"])
        mic_c = mic_active_c if self._active else QColor(THEME["subtle"])
        top = cy - 6.5
        p.setPen(QPen(mic_c, 1.35, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(mic_c if (self._active and self._level > 0.05) else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(x_off + 2.0, top, 4.4, 7.2), 2.2, 2.2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(x_off + 0.2, top + 3.0, 8.0, 6.2), 180 * 16, 180 * 16)
        stem_x = int(round(x_off + 4.2))
        stem_top = int(round(top + 9.5))
        stem_bot = int(round(top + 12.5))
        p.drawLine(stem_x, stem_top, stem_x, stem_bot)
        p.drawLine(stem_x - 2, stem_bot, stem_x + 2, stem_bot)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.height() / 2.0

        if self._style == "waveform_5s":
            # Compact editorial badge indicating full-width 5s waveform strip is active below
            bg = QColor(THEME["accent_tint"] if self._active else THEME["band"])
            bd = QColor(THEME["accent_border"] if self._active else THEME["border"])
            p.setPen(QPen(bd, 1.0))
            p.setBrush(bg)
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 2.5, 2.5)
            self._paint_mic_glyph(p, 5.0, cy)
            f = QFont("JetBrains Mono", 9)
            f.setPixelSize(10.5)
            f.setWeight(QFont.Weight.DemiBold if self._active else QFont.Weight.Medium)
            p.setFont(f)
            p.setPen(QColor(THEME["accent"] if self._active else THEME["muted"]))
            p.drawText(
                QRectF(17.0, 0.0, self.width() - 20.0, float(self.height())),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignCenter,
                "5s 波形",
            )
            return

        # Default: continuous horizontal VU track (left -> right)
        self._paint_mic_glyph(p, 2.0, cy)
        tx = 16.0
        ty = (self.height() - 8.0) / 2.0
        tw = self.width() - tx - 2.0
        th = 8.0
        track_rect = QRectF(tx, ty, tw, th)

        p.setPen(QPen(QColor(THEME["border"] if self._active else THEME["line"]), 1.0))
        p.setBrush(QColor(THEME["band_alt"]))
        p.drawRoundedRect(track_rect, 2.0, 2.0)

        if self._active and self._level > 0.01:
            inner_w = (tw - 2.0) * self._level
            fill_c = QColor(THEME["crimson"] if self._clip else THEME["accent_border"])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill_c)
            p.drawRoundedRect(QRectF(tx + 1.0, ty + 1.0, max(2.0, inner_w), th - 2.0), 1.5, 1.5)

            if self._peak > self._level + 0.03:
                px = tx + 1.0 + (tw - 2.0) * min(1.0, self._peak)
                p.setPen(QPen(QColor(THEME["ink_black"]), 1.5))
                p.drawLine(int(round(px)), int(ty + 1), int(round(px)), int(ty + th - 1))


class WaveformScopeStrip(QWidget):
    """Full-width 5.0-second calibrated dB level waveform monitor with noise floor, SNR & VAD threshold."""

    clicked_toggle = Signal()

    DB_MIN = -62.0
    DB_MAX = -4.0

    def __init__(
        self,
        model: AdaptiveAudioMeterModel,
        vad_mode: str = "whisper",
        engine: str = "cloud_realtime",
        device_label: str = "PipeWire 默认麦克风",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._vad_mode = vad_mode
        self._engine = engine
        self._device_label = device_label
        self._active = False
        self.setFixedHeight(86)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(
            "5 秒全宽电平波形（实时显示环境底噪、信噪比 SNR 与触发阈值线 · 点击可切回顶部音量条）"
        )

    def set_active(self, active: bool) -> None:
        self._active = active
        self.update()

    def set_context(self, vad_mode: str, engine: str, device_label: str | None = None) -> None:
        self._vad_mode = vad_mode
        self._engine = engine
        if device_label:
            self._device_label = device_label
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked_toggle.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def _db_to_y(self, db: float, cy0: float, ch: float) -> float:
        clamped = max(self.DB_MIN, min(self.DB_MAX, db))
        frac = (clamped - self.DB_MIN) / (self.DB_MAX - self.DB_MIN)
        return cy0 + ch - frac * ch

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        # Editorial paper background + crisp top hairline
        p.fillRect(0, 0, w, h, QColor(THEME["paper"]))
        p.setPen(QPen(QColor(THEME["line"]), 1.0))
        p.drawLine(0, 0, w, 0)

        # --- Row 1 (y = 3..21): Telemetry Header (Device + Live Noise Floor / Current / SNR) ---
        dot_c = QColor(THEME["accent"] if self._active else THEME["subtle"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dot_c)
        p.drawEllipse(QRectF(16.0, 9.0, 6.0, 6.0))

        hf = QFont("JetBrains Mono", 9)
        hf.setPixelSize(10.5)
        hf.setWeight(QFont.Weight.Bold)
        p.setFont(hf)
        p.setPen(QColor(THEME["accent"] if self._active else THEME["ink"]))
        p.drawText(QRectF(26.0, 3.0, 74.0, 18.0), Qt.AlignmentFlag.AlignVCenter, "5s SCOPE")

        df = self.font()
        df.setPixelSize(11)
        p.setFont(df)
        p.setPen(QColor(THEME["muted"]))
        p.drawText(
            QRectF(96.0, 3.0, 260.0, 18.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            f"输入：{self._device_label}",
        )

        # Right telemetry readout
        mf = QFont("JetBrains Mono", 9)
        mf.setPixelSize(10.5)
        p.setFont(mf)
        floor_db = self._model.floor_db()
        thresh_db = self._model.vad_threshold_db(self._vad_mode)
        vad_name = VAD_PRESETS.get(self._vad_mode, ("轻语", 0.15))[0]
        if self._active and self._model.has_signal:
            cur_db = self._model.latest_db
            snr_db = self._model.current_snr_db()
            telem = f"底噪 {floor_db:+.0f}dB  ·  当前 {cur_db:+.0f}dB  ·  SNR +{snr_db:.0f}dB"
            p.setPen(QColor(THEME["accent"] if snr_db >= 7.0 else THEME["muted"]))
        else:
            if thresh_db is None:
                telem = "手动模式（不按阈值自动切句 · 点击切换顶部音量条）"
            else:
                telem = f"预览触发线：{vad_name} ≈ {thresh_db:.0f}dB（开始录音后实时测底噪与 SNR）"
            p.setPen(QColor(THEME["muted"]))
        p.drawText(
            QRectF(330.0, 3.0, float(w) - 346.0, 18.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            telem,
        )

        # --- Row 2 (y = 23..79): Full-width Calibrated dB Waveform Canvas ---
        cx0 = 46.0
        cx1 = float(w) - 16.0
        cw = max(120.0, cx1 - cx0)
        cy0 = 23.0
        ch = float(h) - 29.0
        canvas_rect = QRectF(cx0, cy0, cw, ch)

        p.setPen(QPen(QColor(THEME["border"] if self._active else THEME["line"]), 1.0))
        p.setBrush(QColor(THEME["band"]))
        p.drawRoundedRect(canvas_rect, 2.5, 2.5)

        # Left Y-axis calibrated dB ticks + faint horizontal grid
        af = QFont("JetBrains Mono", 8)
        af.setPixelSize(8.5)
        p.setFont(af)
        grid_pen = QPen(QColor(THEME["line"]), 1.0)
        for tick_db in (-10.0, -35.0, -60.0):
            ty = self._db_to_y(tick_db, cy0 + 2.0, ch - 4.0)
            p.setPen(grid_pen)
            p.drawLine(int(cx0 + 1), int(round(ty)), int(cx1 - 1), int(round(ty)))
            p.setPen(QColor(THEME["subtle"]))
            p.drawText(
                QRectF(8.0, ty - 5.5, 34.0, 11.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                f"{int(tick_db)}",
            )

        # Vertical 1-second grid marks (-4s .. -1s)
        inner_x0 = cx0 + 2.0
        inner_w = cw - 4.0
        vgrid_pen = QPen(QColor(THEME["line"]), 1.0, Qt.PenStyle.DotLine)
        for sec in range(1, 5):
            gx = inner_x0 + inner_w * (sec / 5.0)
            p.setPen(vgrid_pen)
            p.drawLine(int(round(gx)), int(cy0 + 2), int(round(gx)), int(cy0 + ch - 2))
            p.setPen(QColor(THEME["subtle"]))
            p.drawText(
                QRectF(gx - 14.0, cy0 + ch - 11.0, 28.0, 10.0),
                Qt.AlignmentFlag.AlignCenter,
                f"-{5 - sec}s",
            )

        plot_top = cy0 + 2.0
        plot_h = ch - 4.0
        plot_bot = plot_top + plot_h

        # Ambient Noise Floor dotted baseline (real measured room baseline)
        floor_y = self._db_to_y(floor_db, plot_top, plot_h)
        p.setPen(QPen(QColor("#94a3b8"), 1.0, Qt.PenStyle.DotLine))
        p.drawLine(int(cx0 + 2), int(round(floor_y)), int(cx1 - 2), int(round(floor_y)))

        # Dynamic VAD Trigger Threshold Line (moves live as user switches 极轻语/轻语/正常!)
        thresh_y: float | None = None
        if thresh_db is not None:
            thresh_y = self._db_to_y(thresh_db, plot_top, plot_h)
            thresh_pen = QPen(QColor("#d97706"), 1.15, Qt.PenStyle.DashLine)
            p.setPen(thresh_pen)
            p.drawLine(int(cx0 + 2), int(round(thresh_y)), int(cx1 - 2), int(round(thresh_y)))

        if self._active:
            # --- Plot real 250-point continuous dB level waveform ---
            dbs = list(self._model.db_history)
            n = len(dbs)
            if n >= 2:
                step_x = inner_w / float(n - 1)
                pts = [
                    QPointF(inner_x0 + i * step_x, self._db_to_y(db, plot_top, plot_h))
                    for i, db in enumerate(dbs)
                ]

                area = QPainterPath()
                area.moveTo(pts[0].x(), plot_bot)
                for pt in pts:
                    area.lineTo(pt)
                area.lineTo(pts[-1].x(), plot_bot)
                area.closeSubpath()

                line_path = QPainterPath()
                line_path.moveTo(pts[0])
                for pt in pts[1:]:
                    line_path.lineTo(pt)

                p.save()
                if thresh_y is not None:
                    p.setClipRect(QRectF(cx0 + 1.0, thresh_y, cw - 2.0, plot_bot - thresh_y + 1.0))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(148, 163, 184, 42))
                    p.drawPath(area)
                    p.setPen(QPen(QColor("#64748b"), 1.35))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(line_path)
                    p.restore()

                    p.save()
                    p.setClipRect(QRectF(cx0 + 1.0, plot_top - 1.0, cw - 2.0, max(1.0, thresh_y - plot_top + 1.0)))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(37, 99, 235, 58))
                    p.drawPath(area)
                    p.setPen(QPen(QColor(THEME["accent"]), 1.75))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(line_path)
                    p.restore()
                else:
                    p.setClipRect(QRectF(cx0 + 1.0, plot_top - 1.0, cw - 2.0, plot_h + 2.0))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(37, 99, 235, 48))
                    p.drawPath(area)
                    p.setPen(QPen(QColor(THEME["accent"]), 1.6))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawPath(line_path)
                    p.restore()

                # Crisp live cursor dot at right edge (NOW)
                last_pt = pts[-1]
                is_above = thresh_y is None or last_pt.y() <= thresh_y
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(
                    QColor(
                        THEME["crimson"]
                        if self._model.latest_clip
                        else (THEME["accent"] if is_above else "#64748b")
                    )
                )
                p.drawEllipse(last_pt, 2.8, 2.8)

        # --- Draw crisp foreground badges AFTER waveform so labels are always 100% legible ---
        p.setFont(af)
        floor_tag = f"底噪 {floor_db:.0f}dB" if self._active else f"参考底噪 {floor_db:.0f}dB"
        fw_tag = p.fontMetrics().horizontalAdvance(floor_tag) + 8.0
        fy_tag = max(plot_top + 1.0, min(plot_bot - 14.0, floor_y - 7.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(250, 250, 250, 225))
        p.drawRoundedRect(QRectF(cx0 + 4.0, fy_tag, fw_tag, 13.0), 2.0, 2.0)
        p.setPen(QColor("#64748b"))
        p.drawText(QRectF(cx0 + 4.0, fy_tag, fw_tag, 13.0), Qt.AlignmentFlag.AlignCenter, floor_tag)

        if thresh_db is not None and thresh_y is not None:
            mode_short = vad_name.split(" ")[0]
            ref_tag = f"触发线 {mode_short} {thresh_db:.0f}dB"
            tw_tag = p.fontMetrics().horizontalAdvance(ref_tag) + 10.0
            tag_x = cx1 - tw_tag - 4.0
            tag_y = max(plot_top + 1.0, min(plot_bot - 15.0, thresh_y - 15.0))
            p.setPen(QPen(QColor("#fcd34d"), 1.0))
            p.setBrush(QColor(255, 251, 235, 235))
            p.drawRoundedRect(QRectF(tag_x, tag_y, tw_tag, 14.0), 2.0, 2.0)
            p.setPen(QColor("#b45309"))
            p.drawText(QRectF(tag_x, tag_y, tw_tag, 14.0), Qt.AlignmentFlag.AlignCenter, ref_tag)
        else:
            tag_txt = "手动模式 · 全时收音（无阈值切句）"
            tw_tag = p.fontMetrics().horizontalAdvance(tag_txt) + 10.0
            tag_x = cx1 - tw_tag - 4.0
            tag_y = plot_top + 2.0
            p.setPen(QPen(QColor("#bfdbfe"), 1.0))
            p.setBrush(QColor(239, 246, 255, 235))
            p.drawRoundedRect(QRectF(tag_x, tag_y, tw_tag, 14.0), 2.0, 2.0)
            p.setPen(QColor(THEME["accent"]))
            p.drawText(QRectF(tag_x, tag_y, tw_tag, 14.0), Qt.AlignmentFlag.AlignCenter, tag_txt)


class BridgeSignals(QObject):
    rms_slices_received = Signal(object)
    interim_changed = Signal(str)
    completed_received = Signal(str)
    status_changed = Signal(str)
    error_occurred = Signal(str)
    session_closed = Signal()
    polish_finished = Signal(str, str)
    control_command = Signal(str)


class LiveVoiceWindow(QMainWindow):
    def __init__(self, start_immediately: bool = False) -> None:
        super().__init__()
        self._cfg: LiveConfig = load_live_config()
        self._lexicon: AcademicLexicon = load_academic_lexicon()
        self._global_hotkey: str = read_kde_global_shortcut() or "F10"
        self._signals = BridgeSignals()

        self._recording = False
        self._polishing = False
        self._pending_copy_on_stop = False
        self._pending_auto_clear_on_stop = False
        self._last_cleared_text = ""
        self._last_raise_only_ts: float = 0.0
        self._meter_model = AdaptiveAudioMeterModel(history_len=250)
        self._mic_device_label: str = get_default_mic_info()

        self._audio: PipeWireAudioCapture | None = None
        self._asr_session: BailianRealtimeAsrSession | LocalStreamingAsrSession | None = None

        self._control_server = ControlSocketServer(
            on_command=lambda cmd: self._signals.control_command.emit(cmd)
        )
        self._control_server.start()

        self._build_ui()
        self.setStyleSheet(_build_editorial_stylesheet())
        self._connect_signals()
        self._apply_always_on_top(self._cfg.always_on_top, initial=True)

        saved_draft = load_live_draft()
        if saved_draft.strip():
            self.transcript_edit.setPlainText(saved_draft)

        self._refresh_engine_controls()
        self._update_toggle_btn_label()
        self._update_status_ready()
        self._update_char_count()

        if start_immediately:
            QTimer.singleShot(150, self.start_recording)

    def _build_ui(self) -> None:
        self.setWindowTitle("VoCoType · 实时听写")
        self.resize(780, 540)
        self.setMinimumSize(640, 420)

        root = QWidget(self)
        root.setObjectName("RootCanvas")
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # === BAND 1: Editorial Header (Brand + Section on left, Utility/Settings on top-right) ===
        header = QFrame()
        header.setObjectName("HeaderBand")
        header.setFixedHeight(46)
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(16, 0, 16, 0)
        h_lay.setSpacing(10)

        monogram = QLabel("V")
        monogram.setObjectName("Monogram")
        monogram.setFixedSize(22, 22)
        monogram.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_lay.addWidget(monogram)

        brand = QLabel("VoCoType")
        brand.setObjectName("BrandSerif")
        h_lay.addWidget(brand)

        brand_sub = QLabel("语音台")
        brand_sub.setObjectName("BrandSub")
        h_lay.addWidget(brand_sub)

        vdiv = QFrame()
        vdiv.setObjectName("VDivider")
        vdiv.setFixedHeight(18)
        h_lay.addWidget(vdiv)

        self.sec_idx_label = QLabel("01 / STREAM")
        self.sec_idx_label.setObjectName("SectionIndex")
        h_lay.addWidget(self.sec_idx_label)

        self.sec_title_label = QLabel("实时手稿")
        self.sec_title_label.setObjectName("SectionTitle")
        h_lay.addWidget(self.sec_title_label)

        h_lay.addStretch(1)

        # Top-right: Settings & Config utilities (cleanly separated from recording actions)
        self.terms_btn = QPushButton("术语词表")
        self.terms_btn.setObjectName("FlatBtn")
        self.terms_btn.setFixedHeight(27)
        self.terms_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        term_count = len(self._lexicon.rules) + len(self._lexicon.protect)
        self.terms_btn.setToolTip(f"编辑 {term_count} 条科研与编程词表: {terms_yaml_path()}")
        h_lay.addWidget(self.terms_btn)

        self.reload_btn = QPushButton("重载")
        self.reload_btn.setObjectName("FlatBtn")
        self.reload_btn.setFixedHeight(27)
        self.reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reload_btn.setToolTip("重新读取 config.json 与 terms.yaml")
        h_lay.addWidget(self.reload_btn)

        self.header_settings_btn = QPushButton("API / 快捷键设置")
        self.header_settings_btn.setObjectName("FlatBtn")
        self.header_settings_btn.setCheckable(True)
        self.header_settings_btn.setFixedHeight(27)
        self.header_settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header_settings_btn.setToolTip("打开内置设置页：直接修改百炼 API Key、模型与 KDE 全局快捷键")
        h_lay.addWidget(self.header_settings_btn)

        main_layout.addWidget(header)

        # === BAND 2: Sub-Toolbar (Engine | Sensitivity | View Tabs on left; Meter & Flags on right) ===
        toolbar = QFrame()
        toolbar.setObjectName("ToolbarBand")
        toolbar.setFixedHeight(38)
        t_lay = QHBoxLayout(toolbar)
        t_lay.setContentsMargins(16, 0, 16, 0)
        t_lay.setSpacing(8)

        # Segmented engine toggle: [云端 | 本地]
        eng_box = QHBoxLayout()
        eng_box.setSpacing(0)
        self.btn_eng_cloud = QPushButton("云端")
        self.btn_eng_cloud.setObjectName("SegLeft")
        self.btn_eng_cloud.setCheckable(True)
        self.btn_eng_cloud.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eng_cloud.setToolTip("云端实时 · 阿里云百炼 Qwen3-ASR (0 显存)")
        self.btn_eng_local = QPushButton("本地")
        self.btn_eng_local.setObjectName("SegRight")
        self.btn_eng_local.setCheckable(True)
        self.btn_eng_local.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eng_local.setToolTip("本地离线 · 纯 CPU FunASR (0 显存)")
        self.eng_group = QButtonGroup(self)
        self.eng_group.setExclusive(True)
        self.eng_group.addButton(self.btn_eng_cloud, 0)
        self.eng_group.addButton(self.btn_eng_local, 1)
        if self._cfg.engine == "local_cpu":
            self.btn_eng_local.setChecked(True)
        else:
            self.btn_eng_cloud.setChecked(True)
        eng_box.addWidget(self.btn_eng_cloud)
        eng_box.addWidget(self.btn_eng_local)
        t_lay.addLayout(eng_box)

        self.vad_combo = EditorialComboBox()
        self.vad_combo.setFixedWidth(124)
        for key, (label, _) in VAD_PRESETS.items():
            self.vad_combo.addItem(label, key)
        v_idx = self.vad_combo.findData(self._cfg.vad_mode)
        if v_idx >= 0:
            self.vad_combo.setCurrentIndex(v_idx)
        self.vad_combo.setToolTip("四档轻语灵敏度（云端与本地通用）")
        t_lay.addWidget(self.vad_combo)

        # Segmented view tabs: [手稿 | 历史] (Settings lives cleanly in top-right header)
        view_box = QHBoxLayout()
        view_box.setSpacing(0)
        self.btn_view_editor = QPushButton("手稿")
        self.btn_view_editor.setObjectName("SegLeft")
        self.btn_view_editor.setCheckable(True)
        self.btn_view_editor.setChecked(True)
        self.btn_view_editor.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_view_history = QPushButton("历史")
        self.btn_view_history.setObjectName("SegRight")
        self.btn_view_history.setCheckable(True)
        self.btn_view_history.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_history.setToolTip("查看全部历史听写记录（含 F9 失焦自动救援记录）")

        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        self.view_group.addButton(self.btn_view_editor, 0)
        self.view_group.addButton(self.btn_view_history, 1)
        view_box.addWidget(self.btn_view_editor)
        view_box.addWidget(self.btn_view_history)
        t_lay.addLayout(view_box)

        t_lay.addStretch(1)

        self.char_label = QLabel("0 CHARS")
        self.char_label.setObjectName("MonoCounter")
        t_lay.addWidget(self.char_label)

        self.mic_meter = MicLevelBar(style=self._cfg.meter_style)
        t_lay.addWidget(self.mic_meter)

        self.auto_copy_cb = SquareCheckBox("结束复制")
        self.auto_copy_cb.setChecked(self._cfg.auto_copy)
        self.auto_copy_cb.setToolTip("录音中途不刷剪贴板；停止会话后统一写入剪贴板 1 条")
        t_lay.addWidget(self.auto_copy_cb)

        self.auto_copy_clear_cb = SquareCheckBox("自动清空")
        self.auto_copy_clear_cb.setChecked(self._cfg.auto_copy_and_clear)
        self.auto_copy_clear_cb.setToolTip("停止会话自动复制、润色或点复制后自动清空手稿（历史库永久保留）")
        t_lay.addWidget(self.auto_copy_clear_cb)

        self.top_cb = SquareCheckBox("置顶")
        self.top_cb.setChecked(self._cfg.always_on_top)
        self.top_cb.setToolTip("窗口置顶，弹窗或切窗口绝不中断录音")
        t_lay.addWidget(self.top_cb)

        main_layout.addWidget(toolbar)

        # === BAND 3: Stacked Paper Canvas (Page 0: 手稿, Page 1: 历史, Page 2: 设置) ===
        self.stack = QStackedWidget()

        # --- Page 0: Manuscript Page ---
        editor_page = QWidget()
        e_lay = QVBoxLayout(editor_page)
        e_lay.setContentsMargins(0, 0, 0, 0)
        e_lay.setSpacing(0)

        eyebrow_row = QHBoxLayout()
        eyebrow_row.setContentsMargins(18, 8, 16, 4)
        eyebrow_row.setSpacing(10)
        self.eyebrow_label = QLabel("LIVE TRANSCRIPT")
        self.eyebrow_label.setObjectName("EyebrowBlue")
        eyebrow_row.addWidget(self.eyebrow_label)

        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("StatusCaption")
        self.status_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        eyebrow_row.addWidget(self.status_label)

        self.scene_combo = EditorialComboBox()
        for key, (label, desc) in SCENE_PRESETS.items():
            self.scene_combo.addItem(f"语境：{label}", key)
            idx = self.scene_combo.count() - 1
            self.scene_combo.setItemData(idx, desc, Qt.ItemDataRole.ToolTipRole)
        s_idx = self.scene_combo.findData(self._cfg.scene_preset)
        if s_idx >= 0:
            self.scene_combo.setCurrentIndex(s_idx)
        self.scene_combo.setToolTip(
            "切换云端 Qwen3-ASR 识别语境预设（避免冷门热词误偏置；自定义补充词条可在「API / 快捷键设置」填写）"
        )
        eyebrow_row.addWidget(self.scene_combo)
        e_lay.addLayout(eyebrow_row)

        self.transcript_edit = QPlainTextEdit()
        self.transcript_edit.setObjectName("ManuscriptEdit")
        self.transcript_edit.setPlaceholderText(
            "点击左下角「开始会话」或按全局快捷键即可随时口述思路（无需一直按住按键）。\n\n"
            "• 实时防丢保护：每一句定稿都会即时落盘，弹窗抢焦点、切窗口甚至关闭程序都不会丢字。\n"
            "• F9 短句联动救援：按 F9 识别中途若误点别处导致失焦，文字也会自动救进剪贴板与「历史」页。"
        )
        font = QFont()
        font.setPointSize(11)
        self.transcript_edit.setFont(font)
        e_lay.addWidget(self.transcript_edit, stretch=1)

        self.stream_strip = QFrame()
        self.stream_strip.setObjectName("StreamStrip")
        self.stream_strip.setProperty("active", False)
        s_lay = QHBoxLayout(self.stream_strip)
        s_lay.setContentsMargins(15, 7, 16, 7)
        s_lay.setSpacing(10)

        self.stream_tag = QLabel("STREAM")
        self.stream_tag.setObjectName("StreamTag")
        self.stream_tag.setProperty("active", False)
        s_lay.addWidget(self.stream_tag, alignment=Qt.AlignmentFlag.AlignVCenter)

        self.interim_label = QLabel("等待语音输入（说话时此处实时滚动显示未定稿半句）")
        self.interim_label.setObjectName("StreamContent")
        self.interim_label.setProperty("active", False)
        self.interim_label.setWordWrap(True)
        self.interim_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        s_lay.addWidget(self.interim_label)

        e_lay.addWidget(self.stream_strip)

        self.waveform_strip = WaveformScopeStrip(
            self._meter_model,
            vad_mode=self._cfg.vad_mode,
            engine=self._cfg.engine,
            device_label=self._mic_device_label,
        )
        self.waveform_strip.setVisible(self._cfg.meter_style == "waveform_5s")
        e_lay.addWidget(self.waveform_strip)

        self.stack.addWidget(editor_page)

        # --- Page 1: History Vault Page ---
        history_page = QWidget()
        hp_lay = QVBoxLayout(history_page)
        hp_lay.setContentsMargins(0, 0, 0, 0)
        hp_lay.setSpacing(0)

        hist_header = QHBoxLayout()
        hist_header.setContentsMargins(18, 10, 18, 6)
        hist_header.setSpacing(10)
        hist_eyebrow = QLabel("RECENT DICTATIONS")
        hist_eyebrow.setObjectName("EyebrowBlue")
        hist_header.addWidget(hist_eyebrow)
        self.hist_summary_label = QLabel("本机持久化历史记录（含长会话与 F9 失焦自动救援）")
        self.hist_summary_label.setObjectName("StatusCaption")
        hist_header.addWidget(self.hist_summary_label)
        hist_header.addStretch(1)
        hp_lay.addLayout(hist_header)

        self.history_scroll = QScrollArea()
        self.history_scroll.setObjectName("EditorialScroll")
        self.history_scroll.setWidgetResizable(True)
        self.history_container = QWidget()
        self.history_container.setStyleSheet(f"background-color: {THEME['paper']};")
        self.history_list_layout = QVBoxLayout(self.history_container)
        self.history_list_layout.setContentsMargins(18, 4, 18, 14)
        self.history_list_layout.setSpacing(8)
        self.history_list_layout.addStretch(1)
        self.history_scroll.setWidget(self.history_container)
        hp_lay.addWidget(self.history_scroll, stretch=1)
        self.stack.addWidget(history_page)

        # --- Page 2: In-App Settings Page (API Key, Global Hotkey, Model, Silence) ---
        self.stack.addWidget(self._build_settings_page())

        main_layout.addWidget(self.stack, stretch=1)

        # === BAND 4: Bottom Action Bar (Primary Start/Stop on bottom-left, Copy/Polish on bottom-right) ===
        footer = QFrame()
        footer.setObjectName("FooterBand")
        footer.setFixedHeight(44)
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(16, 0, 16, 0)
        f_lay.setSpacing(7)

        # Bottom-Left: Primary Recording Controls (ergonomic home!)
        self.toggle_btn = QPushButton("● 开始会话")
        self.toggle_btn.setObjectName("InkPrimaryBtn")
        self.toggle_btn.setProperty("recording", False)
        self.toggle_btn.setFixedHeight(30)
        self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        f_lay.addWidget(self.toggle_btn)

        self.commit_btn = QPushButton("立即分段")
        self.commit_btn.setObjectName("FlatBtn")
        self.commit_btn.setFixedHeight(29)
        self.commit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.commit_btn.setVisible(False)
        f_lay.addWidget(self.commit_btn)

        f_lay.addStretch(1)

        # Bottom-Right: Restore / Copy / Copy&Clear / Research Polish / Clear
        self.restore_btn = QPushButton("恢复上次")
        self.restore_btn.setObjectName("FlatBtn")
        self.restore_btn.setFixedHeight(29)
        self.restore_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restore_btn.setEnabled(False)
        f_lay.addWidget(self.restore_btn)

        self.copy_btn = QPushButton("复制全文")
        self.copy_btn.setObjectName("FlatBtn")
        self.copy_btn.setFixedHeight(29)
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.setToolTip("复制全文 (Ctrl+Shift+C)")
        f_lay.addWidget(self.copy_btn)

        self.copy_clear_btn = QPushButton("复制并清空")
        self.copy_clear_btn.setObjectName("FlatBtn")
        self.copy_clear_btn.setFixedHeight(29)
        self.copy_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_clear_btn.setToolTip("复制全文并清空当前手稿 (Ctrl+Shift+X)")
        f_lay.addWidget(self.copy_clear_btn)

        self.polish_btn = KeycapButton("科研润色", "Ctrl ↵")
        self.polish_btn.setToolTip("调用百炼 qwen-plus 去口癖、规范术语与公式符号并复制 (Ctrl+Enter)")
        f_lay.addWidget(self.polish_btn)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.setObjectName("FlatDangerBtn")
        self.clear_btn.setFixedHeight(29)
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        f_lay.addWidget(self.clear_btn)

        main_layout.addWidget(footer)

        # In-window shortcuts (avoiding F9 / Ctrl+Space to prevent Fcitx5 overlap)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.on_polish_and_copy)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, activated=self.on_copy_all)
        QShortcut(QKeySequence("Ctrl+Shift+X"), self, activated=self.on_copy_and_clear)
        QShortcut(QKeySequence("Alt+R"), self, activated=self.toggle_recording)

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setObjectName("EditorialScroll")
        scroll.setWidgetResizable(True)
        body = QWidget()
        body.setStyleSheet(f"background-color: {THEME['paper']};")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(18, 12, 18, 16)
        lay.setSpacing(12)

        # --- Card 1: KDE Global Shortcut ---
        card_key = QFrame()
        card_key.setObjectName("EditorialCard")
        ck_lay = QVBoxLayout(card_key)
        ck_lay.setContentsMargins(14, 10, 14, 10)
        ck_lay.setSpacing(8)

        eyebrow1 = QLabel("GLOBAL SHORTCUT · 全局快捷键（KDE Plasma 6 即时生效）")
        eyebrow1.setObjectName("EyebrowBlue")
        ck_lay.addWidget(eyebrow1)

        hk_row = QHBoxLayout()
        hk_row.setSpacing(8)
        hk_lbl = QLabel("长会话开/关快捷键")
        hk_lbl.setObjectName("FormLabel")
        hk_lbl.setFixedWidth(120)
        hk_row.addWidget(hk_lbl)

        self.hotkey_edit = QKeySequenceEdit()
        self.hotkey_edit.setMaximumSequenceLength(1)
        self.hotkey_edit.setFixedWidth(180)
        if self._global_hotkey:
            self.hotkey_edit.setKeySequence(QKeySequence(self._global_hotkey))
        hk_row.addWidget(self.hotkey_edit)

        self.btn_clear_hotkey = QPushButton("清除")
        self.btn_clear_hotkey.setObjectName("FlatBtn")
        self.btn_clear_hotkey.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_hotkey.clicked.connect(self.hotkey_edit.clear)
        hk_row.addWidget(self.btn_clear_hotkey)

        self.btn_open_kde_keys = QPushButton("打开 KDE 系统快捷键")
        self.btn_open_kde_keys.setObjectName("FlatBtn")
        self.btn_open_kde_keys.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_kde_keys.clicked.connect(open_kde_shortcuts_settings)
        hk_row.addWidget(self.btn_open_kde_keys)
        hk_row.addStretch(1)
        ck_lay.addLayout(hk_row)

        hk_hint = QLabel(
            "点击上方输入框直接按下组合键即可录制（当前 F9 为 Fcitx 5 短句听写，推荐 F10 或 Alt+E 作为长会话开关；"
            "保存后立刻在全桌面生效，任意窗口按一下即弹出并开/关录音）。"
        )
        hk_hint.setObjectName("FormHint")
        hk_hint.setWordWrap(True)
        ck_lay.addWidget(hk_hint)
        lay.addWidget(card_key)

        # --- Card 2: Bailian API & Models (Single Source of Truth) ---
        card_api = QFrame()
        card_api.setObjectName("EditorialCard")
        ca_lay = QVBoxLayout(card_api)
        ca_lay.setContentsMargins(14, 10, 14, 12)
        ca_lay.setSpacing(8)

        eyebrow2 = QLabel("BAILIAN API & MODELS · 阿里云百炼密钥与模型（改一处，长会话与 F9 同步生效）")
        eyebrow2.setObjectName("EyebrowBlue")
        ca_lay.addWidget(eyebrow2)

        form = QFormLayout()
        form.setContentsMargins(0, 2, 0, 0)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("粘贴阿里云百炼 API Key（例如 sk-...）")
        key_row.addWidget(self.api_key_edit, stretch=1)

        self.btn_toggle_key_vis = QPushButton("显示")
        self.btn_toggle_key_vis.setObjectName("FlatBtn")
        self.btn_toggle_key_vis.setCheckable(True)
        self.btn_toggle_key_vis.setFixedWidth(54)
        self.btn_toggle_key_vis.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_key_vis.toggled.connect(self._on_toggle_key_visibility)
        key_row.addWidget(self.btn_toggle_key_vis)

        lbl_key = QLabel("百炼 API Key")
        lbl_key.setObjectName("FormLabel")
        form.addRow(lbl_key, key_row)

        self.polish_model_edit = QLineEdit()
        self.polish_model_edit.setPlaceholderText("例如 qwen-plus / qwen-turbo")
        lbl_model = QLabel("科研润色模型")
        lbl_model.setObjectName("FormLabel")
        form.addRow(lbl_model, self.polish_model_edit)

        self.polish_endpoint_edit = QLineEdit()
        lbl_ep = QLabel("润色 API 地址")
        lbl_ep.setObjectName("FormLabel")
        form.addRow(lbl_ep, self.polish_endpoint_edit)

        self.realtime_url_edit = QLineEdit()
        lbl_ws = QLabel("实时流式 URL")
        lbl_ws.setObjectName("FormLabel")
        form.addRow(lbl_ws, self.realtime_url_edit)

        sil_row = QHBoxLayout()
        sil_row.setSpacing(8)
        self.silence_spin = QSpinBox()
        self.silence_spin.setRange(300, 2500)
        self.silence_spin.setSingleStep(100)
        self.silence_spin.setSuffix(" ms")
        self.silence_spin.setFixedWidth(110)
        sil_row.addWidget(self.silence_spin)
        sil_hint = QLabel("说话停顿满该时长后自动定稿分段（调小如 500ms 更快上屏，调大适合边想边说）")
        sil_hint.setObjectName("FormHint")
        sil_row.addWidget(sil_hint, stretch=1)
        lbl_sil = QLabel("停顿分段时长")
        lbl_sil.setObjectName("FormLabel")
        form.addRow(lbl_sil, sil_row)

        meter_row = QHBoxLayout()
        meter_row.setSpacing(8)
        self.meter_style_combo = EditorialComboBox()
        for key, label in METER_STYLES.items():
            self.meter_style_combo.addItem(label, key)
        ms_idx = self.meter_style_combo.findData(self._cfg.meter_style)
        if ms_idx >= 0:
            self.meter_style_combo.setCurrentIndex(ms_idx)
        meter_row.addWidget(self.meter_style_combo)
        meter_hint = QLabel("也可直接左键点击顶部电平条随时切换")
        meter_hint.setObjectName("FormHint")
        meter_row.addWidget(meter_hint, stretch=1)
        lbl_meter = QLabel("麦克风电平样式")
        lbl_meter.setObjectName("FormLabel")
        form.addRow(lbl_meter, meter_row)

        ca_lay.addLayout(form)
        lay.addWidget(card_api)

        # --- Card 3: Recognition Context & Custom Prompt (Prevents Hotword Hijacking) ---
        card_ctx = QFrame()
        card_ctx.setObjectName("EditorialCard")
        cc_lay = QVBoxLayout(card_ctx)
        cc_lay.setContentsMargins(14, 10, 14, 12)
        cc_lay.setSpacing(8)

        eyebrow3 = QLabel("RECOGNITION CONTEXT · 识别语境与自定义提示词（云端 Qwen3-ASR 即时偏置）")
        eyebrow3.setObjectName("EyebrowBlue")
        cc_lay.addWidget(eyebrow3)

        ctx_row = QHBoxLayout()
        ctx_row.setSpacing(8)
        ctx_lbl = QLabel("默认识别语境")
        ctx_lbl.setObjectName("FormLabel")
        ctx_lbl.setFixedWidth(120)
        ctx_row.addWidget(ctx_lbl)

        self.settings_scene_combo = EditorialComboBox()
        for key, (label, desc) in SCENE_PRESETS.items():
            self.settings_scene_combo.addItem(f"{label} — {desc}", key)
        sc_idx = self.settings_scene_combo.findData(self._cfg.scene_preset)
        if sc_idx >= 0:
            self.settings_scene_combo.setCurrentIndex(sc_idx)
        ctx_row.addWidget(self.settings_scene_combo, stretch=1)
        cc_lay.addLayout(ctx_row)

        self.extra_corpus_edit = QPlainTextEdit()
        self.extra_corpus_edit.setObjectName("FormTextEdit")
        self.extra_corpus_edit.setFixedHeight(74)
        self.extra_corpus_edit.setPlaceholderText(
            "可选：补充当前课题、项目名、代码库或专有名词（自然语言或词表均可），例如：\n"
            "当前课题：计算成像与实验力学；常用工具与项目名：Zotero、Overleaf、PyTorch。"
        )
        cc_lay.addWidget(self.extra_corpus_edit)

        ctx_hint = QLabel(
            "提示：默认「科研+编程」注入精炼高频语境，避免一次性传入过多低频词造成热词误偏置；"
            "撰写专业论文或推导时可切至「深度科研」。"
        )
        ctx_hint.setObjectName("FormHint")
        ctx_hint.setWordWrap(True)
        cc_lay.addWidget(ctx_hint)
        lay.addWidget(card_ctx)
        lay.addStretch(1)

        scroll.setWidget(body)
        outer.addWidget(scroll, stretch=1)

        # Sticky Save Bar at bottom of Settings page (always visible without scrolling)
        save_bar = QFrame()
        save_bar.setStyleSheet(
            f"QFrame {{ background-color: {THEME['paper']}; border-top: 1px solid {THEME['line']}; }}"
        )
        save_row = QHBoxLayout(save_bar)
        save_row.setContentsMargins(18, 8, 18, 8)
        save_row.setSpacing(8)

        self.btn_save_settings = QPushButton("保存并立即生效")
        self.btn_save_settings.setObjectName("InkPrimaryBtn")
        self.btn_save_settings.setFixedHeight(29)
        self.btn_save_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_settings.clicked.connect(self.on_save_settings)
        save_row.addWidget(self.btn_save_settings)

        self.btn_open_cfg_dir = QPushButton("打开配置目录")
        self.btn_open_cfg_dir.setObjectName("FlatBtn")
        self.btn_open_cfg_dir.setFixedHeight(29)
        self.btn_open_cfg_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_cfg_dir.clicked.connect(self.on_open_config_dir)
        save_row.addWidget(self.btn_open_cfg_dir)

        self.settings_feedback_label = QLabel("")
        self.settings_feedback_label.setObjectName("StatusCaption")
        save_row.addWidget(self.settings_feedback_label, stretch=1)

        outer.addWidget(save_bar)
        return page

    def _on_toggle_key_visibility(self, show: bool) -> None:
        self.api_key_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
        )
        self.btn_toggle_key_vis.setText("隐藏" if show else "显示")

    def _populate_settings_form(self) -> None:
        self._cfg = load_live_config()
        self._global_hotkey = read_kde_global_shortcut()
        self.hotkey_edit.setKeySequence(
            QKeySequence(self._global_hotkey) if self._global_hotkey else QKeySequence()
        )
        self.api_key_edit.setText(self._cfg.api_key)
        self.polish_model_edit.setText(self._cfg.polish_model)
        self.polish_endpoint_edit.setText(self._cfg.polish_endpoint)
        self.realtime_url_edit.setText(self._cfg.realtime_url)
        self.silence_spin.setValue(self._cfg.silence_ms)
        ms_idx = self.meter_style_combo.findData(self._cfg.meter_style)
        if ms_idx >= 0:
            self.meter_style_combo.setCurrentIndex(ms_idx)
        sc_idx = self.settings_scene_combo.findData(self._cfg.scene_preset)
        if sc_idx >= 0:
            self.settings_scene_combo.setCurrentIndex(sc_idx)
        self.extra_corpus_edit.setPlainText(self._cfg.extra_corpus)
        self.settings_feedback_label.setText(f"配置文件：{shared_config_path()}")

    def on_save_settings(self) -> None:
        new_key = self.api_key_edit.text().strip()
        new_model = self.polish_model_edit.text().strip() or "qwen-plus"
        new_ep = self.polish_endpoint_edit.text().strip()
        new_ws = self.realtime_url_edit.text().strip()
        new_silence = int(self.silence_spin.value())
        new_meter_style = str(self.meter_style_combo.currentData() or "bar")
        new_scene = str(self.settings_scene_combo.currentData() or "mixed")
        new_extra_corpus = self.extra_corpus_edit.toPlainText().strip()
        new_hotkey = self.hotkey_edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText).strip()

        # 1. Save shared ~/.config/vocotype/config.json (0600)
        try:
            save_shared_api_settings(new_key, new_ep, new_model)
        except Exception as exc:
            self.settings_feedback_label.setText(f"保存 config.json 失败: {exc}")
            return

        # 2. Save live_window.json preferences
        self._cfg.api_key = new_key
        self._cfg.polish_model = new_model
        if new_ep:
            self._cfg.polish_endpoint = new_ep
        if new_ws:
            self._cfg.realtime_url = new_ws
        self._cfg.silence_ms = new_silence
        self._cfg.meter_style = new_meter_style if new_meter_style in METER_STYLES else "bar"
        self._cfg.scene_preset = new_scene if new_scene in SCENE_PRESETS else "mixed"
        self._cfg.extra_corpus = new_extra_corpus
        save_live_prefs(self._cfg)
        self.mic_meter.set_meter_style(self._cfg.meter_style)
        self.waveform_strip.setVisible(self._cfg.meter_style == "waveform_5s")

        s_idx = self.scene_combo.findData(self._cfg.scene_preset)
        if s_idx >= 0 and self.scene_combo.currentIndex() != s_idx:
            self.scene_combo.blockSignals(True)
            self.scene_combo.setCurrentIndex(s_idx)
            self.scene_combo.blockSignals(False)

        # 3. Apply KDE global shortcut live
        hk_ok, hk_msg = apply_kde_global_shortcut(new_hotkey)
        if hk_ok:
            self._global_hotkey = new_hotkey
            self._update_toggle_btn_label()

        # 4. Restart local Fcitx5 backend service in background so F9 / Shift+F9 also gets the new key
        def restart_backend() -> None:
            systemctl = shutil.which("systemctl")
            if systemctl:
                subprocess.run(
                    [systemctl, "--user", "restart", "vocotype-fcitx5-backend.service"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                    check=False,
                )

        threading.Thread(target=restart_backend, daemon=True).start()

        summary = f"✓ 已保存密钥与参数（已同步重启 F9 后端） · {hk_msg}"
        self.settings_feedback_label.setText(summary)
        self._set_status(summary)

    def on_open_config_dir(self) -> None:
        path = vocotype_config_dir()
        path.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.Popen(["xdg-open", str(path)], start_new_session=True)
        except Exception as exc:
            QMessageBox.information(self, "配置目录", f"{path}\n({exc})")

    def _update_toggle_btn_label(self) -> None:
        hk = self._global_hotkey or "Alt+R"
        if self._recording:
            self.toggle_btn.setText(f"■ 停止会话  {hk}")
            self.toggle_btn.setToolTip(f"停止长会话（全局快捷键 {hk} / 窗内 Alt+R）")
        else:
            self.toggle_btn.setText(f"● 开始会话  {hk}")
            self.toggle_btn.setToolTip(f"开启长会话（全局快捷键 {hk} / 窗内 Alt+R）")

    def _repolish(self, widget: QWidget) -> None:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()

    def _connect_signals(self) -> None:
        self.toggle_btn.clicked.connect(self.toggle_recording)
        self.commit_btn.clicked.connect(self.on_commit_segment)
        self.copy_btn.clicked.connect(self.on_copy_all)
        self.copy_clear_btn.clicked.connect(self.on_copy_and_clear)
        self.polish_btn.clicked.connect(self.on_polish_and_copy)
        self.clear_btn.clicked.connect(self.on_clear)
        self.restore_btn.clicked.connect(self.on_restore_last)
        self.eng_group.idClicked.connect(self.on_engine_tab_clicked)
        self.view_group.idClicked.connect(self.on_view_tab_clicked)
        self.header_settings_btn.clicked.connect(self.on_header_settings_clicked)
        self.vad_combo.currentIndexChanged.connect(self.on_vad_changed)
        self.scene_combo.currentIndexChanged.connect(self.on_scene_changed)
        self.mic_meter.style_toggled.connect(self.on_meter_style_toggled)
        self.waveform_strip.clicked_toggle.connect(lambda: self.on_meter_style_toggled("bar"))
        self.auto_copy_cb.toggled.connect(self.on_auto_copy_toggled)
        self.auto_copy_clear_cb.toggled.connect(self.on_auto_copy_clear_toggled)
        self.top_cb.toggled.connect(self.on_top_toggled)
        self.terms_btn.clicked.connect(self.on_open_terms)
        self.reload_btn.clicked.connect(self.on_reload_config)
        self.transcript_edit.textChanged.connect(self._on_transcript_changed)

        self._signals.rms_slices_received.connect(self._on_rms_slices_ui)
        self._signals.interim_changed.connect(self._on_interim_ui)
        self._signals.completed_received.connect(self._on_completed_ui)
        self._signals.status_changed.connect(self._set_status)
        self._signals.error_occurred.connect(self._on_error_ui)
        self._signals.session_closed.connect(self._on_session_closed_ui)
        self._signals.polish_finished.connect(self._on_polish_finished_ui)
        self._signals.control_command.connect(self._handle_control_command)

    def _on_transcript_changed(self) -> None:
        self._update_char_count()
        save_live_draft(self.transcript_edit.toPlainText())

    def _update_char_count(self) -> None:
        n = len(self.transcript_edit.toPlainText().strip())
        self.char_label.setText(f"{n} CHARS")

    def _set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def _update_status_ready(self) -> None:
        term_count = len(self._lexicon.rules) + len(self._lexicon.protect)
        hk = self._global_hotkey or "未设全局键"
        scene_label = SCENE_PRESETS.get(self._cfg.scene_preset, ("科研+编程", ""))[0]
        if self._cfg.engine == "cloud_realtime":
            extra_tag = " + 自定义词" if self._cfg.extra_corpus.strip() else ""
            self._set_status(f"就绪 · 云端 Qwen3-ASR（{scene_label}{extra_tag} · {hk} · 0 显存）")
        else:
            core_ok = ping_local_core()
            core_state = "在线 · 实时预览与自动分段" if core_ok else "本地服务未响应"
            self._set_status(f"就绪 · 本地纯 CPU（{core_state} · {term_count} 词 · {hk}）")

    def _refresh_engine_controls(self) -> None:
        self.commit_btn.setVisible(self._recording)
        self.scene_combo.setVisible(self._cfg.engine == "cloud_realtime")

    def _apply_always_on_top(self, enabled: bool, initial: bool = False) -> None:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if not initial:
            self.show()

    def _bring_to_front(self, activation_token: str = "") -> None:
        """Reliably raise and focus the window on KDE Plasma Wayland without interrupting recording."""
        if activation_token:
            os.environ["XDG_ACTIVATION_TOKEN"] = activation_token

        if self.isMinimized():
            self.setWindowState(
                (self.windowState() & ~Qt.WindowState.WindowMinimized)
                | Qt.WindowState.WindowActive
            )

        # On Wayland, KWin often ignores raise_() on an already-mapped background window.
        # Preserving geometry and briefly re-mapping forces KWin to stack it on top
        # without triggering closeEvent() or interrupting any active recording session.
        if self.isVisible() and not self.isActiveWindow():
            geo = self.saveGeometry()
            self.hide()
            self.show()
            self.restoreGeometry(geo)
        else:
            self.show()

        self.raise_()
        self.activateWindow()

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._last_raise_only_ts = 0.0
        super().changeEvent(event)

    def _handle_control_command(self, raw_cmd: str) -> None:
        parts = raw_cmd.split("\t", 1)
        cmd = parts[0].strip()
        token = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "toggle":
            if self._recording:
                needs_raise = (
                    self.isMinimized()
                    or not self.isVisible()
                    or not self.isActiveWindow()
                )
                just_raised = (time.monotonic() - self._last_raise_only_ts) < 4.0
                if needs_raise and not just_raised:
                    self._bring_to_front(token)
                    self._last_raise_only_ts = time.monotonic()
                    hk = self._global_hotkey or "F10"
                    self._set_status(f"窗口已置前，仍在录音中（再按 {hk} 结束会话并复制）")
                    return
                self._last_raise_only_ts = 0.0
                self._bring_to_front(token)
                self.stop_recording()
            else:
                self._last_raise_only_ts = 0.0
                self._bring_to_front(token)
                self.start_recording()
        elif cmd == "show":
            self._bring_to_front(token)
        elif cmd == "stop":
            self._last_raise_only_ts = 0.0
            if self._recording:
                self.stop_recording()

    def on_header_settings_clicked(self) -> None:
        if self.stack.currentIndex() == 2:
            self.btn_view_editor.setChecked(True)
            self.on_view_tab_clicked(0)
        else:
            self.on_view_tab_clicked(2)

    def on_view_tab_clicked(self, tab_id: int) -> None:
        self.header_settings_btn.setChecked(tab_id == 2)
        if tab_id == 1:
            self.sec_idx_label.setText("02 / ARCHIVE")
            self.sec_title_label.setText("历史记录")
            self._populate_history_cards()
            self.stack.setCurrentIndex(1)
        elif tab_id == 2:
            self.sec_idx_label.setText("03 / SETTINGS")
            self.sec_title_label.setText("参数与密钥设置")
            self._populate_settings_form()
            self.stack.setCurrentIndex(2)
        else:
            self.sec_idx_label.setText("01 / STREAM")
            self.sec_title_label.setText("实时手稿")
            self.stack.setCurrentIndex(0)

    def _populate_history_cards(self) -> None:
        while self.history_list_layout.count() > 0:
            item = self.history_list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        entries: list[HistoryEntry] = load_history(limit=80)
        self.hist_summary_label.setText(
            f"共 {len(entries)} 条本机保存记录（含长会话与 F9 失焦自动救援 · {history_jsonl_path().name}）"
        )

        if not entries:
            empty = QLabel("暂无历史记录。每次完成的语音会话或 F9 识别都会自动保存在此，永不丢失。")
            empty.setStyleSheet(f"color: {THEME['muted']}; font-size: 12.5px; padding: 24px 4px;")
            self.history_list_layout.addWidget(empty)
            self.history_list_layout.addStretch(1)
            return

        source_labels = {
            "fcitx5_f9_rescued": "F9 失焦自动救援",
            "fcitx5_f9": "F9 听写",
            "cloud_realtime": "云端长会话",
            "local_cpu": "本地 CPU 会话",
            "ai_polish": "科研润色",
            "live_window": "实时手稿",
        }

        for entry in entries:
            card = QFrame()
            card.setObjectName("EditorialCard")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(12, 9, 12, 9)
            c_lay.setSpacing(6)

            meta_row = QHBoxLayout()
            meta_row.setSpacing(8)
            tag_txt = source_labels.get(entry.source, entry.source)
            tag = QLabel(tag_txt)
            if entry.rescued or entry.source == "fcitx5_f9_rescued":
                tag.setStyleSheet(
                    f"color: {THEME['accent']}; background-color: {THEME['accent_tint']}; "
                    f"border: 1px solid #bfdbfe; border-radius: 2px; padding: 1px 6px; font-size: 11px; font-weight: 600;"
                )
            else:
                tag.setStyleSheet(
                    f"color: {THEME['muted']}; background-color: {THEME['band_alt']}; "
                    f"border-radius: 2px; padding: 1px 6px; font-size: 11px;"
                )
            meta_row.addWidget(tag)

            ts_lbl = QLabel(f"{entry.ts}  ·  {len(entry.text)} 字")
            ts_lbl.setStyleSheet(
                f"color: {THEME['muted']}; font-family: 'JetBrains Mono', monospace; font-size: 11px;"
            )
            meta_row.addWidget(ts_lbl)
            meta_row.addStretch(1)

            btn_copy = QPushButton("复制")
            btn_copy.setObjectName("FlatBtn")
            btn_copy.setFixedHeight(23)
            btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_copy.clicked.connect(
                lambda _=False, txt=entry.text: self._copy_history_item(txt)
            )
            meta_row.addWidget(btn_copy)

            btn_load = QPushButton("载入手稿")
            btn_load.setObjectName("FlatBtn")
            btn_load.setFixedHeight(23)
            btn_load.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_load.clicked.connect(
                lambda _=False, txt=entry.text: self._load_history_item(txt)
            )
            meta_row.addWidget(btn_load)
            c_lay.addLayout(meta_row)

            body = QLabel(entry.text)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.setStyleSheet(f"color: {THEME['ink']}; font-size: 12.5px; line-height: 1.45;")
            c_lay.addWidget(body)

            self.history_list_layout.addWidget(card)

        self.history_list_layout.addStretch(1)

    def _copy_history_item(self, text: str) -> None:
        if copy_to_clipboard(text):
            self.hist_summary_label.setText(f"✓ 已复制该条历史记录到剪贴板（{len(text)} 字）")

    def _load_history_item(self, text: str) -> None:
        self.transcript_edit.setPlainText(text)
        self.btn_view_editor.setChecked(True)
        self.on_view_tab_clicked(0)
        self._set_status(f"✓ 已从历史库载入文本（{len(text)} 字）")

    def on_engine_tab_clicked(self, tab_id: int) -> None:
        new_engine = "local_cpu" if tab_id == 1 else "cloud_realtime"
        if new_engine == self._cfg.engine:
            return
        if self._recording:
            self.stop_recording(trigger_auto_clear=False)
        self._cfg.engine = new_engine
        save_live_prefs(self._cfg)
        self.waveform_strip.set_context(self._cfg.vad_mode, self._cfg.engine)
        self._refresh_engine_controls()
        self._update_status_ready()

    def on_vad_changed(self) -> None:
        new_mode = str(self.vad_combo.currentData())
        if new_mode == self._cfg.vad_mode:
            return
        self._cfg.vad_mode = new_mode
        save_live_prefs(self._cfg)
        self.waveform_strip.set_context(self._cfg.vad_mode, self._cfg.engine)
        if self._recording:
            self._set_status("灵敏度已更新，正在重连会话…")
            self.stop_recording(trigger_auto_clear=False)
            QTimer.singleShot(250, self.start_recording)

    def on_scene_changed(self) -> None:
        new_scene = str(self.scene_combo.currentData() or "mixed")
        if new_scene not in SCENE_PRESETS or new_scene == self._cfg.scene_preset:
            return
        self._cfg.scene_preset = new_scene
        save_live_prefs(self._cfg)
        sc_idx = self.settings_scene_combo.findData(new_scene)
        if sc_idx >= 0:
            self.settings_scene_combo.setCurrentIndex(sc_idx)
        label = SCENE_PRESETS[new_scene][0]
        if self._recording and self._cfg.engine == "cloud_realtime":
            self._set_status(f"语境已切换为「{label}」，正在重连云端会话…")
            self.stop_recording(trigger_auto_clear=False)
            QTimer.singleShot(250, self.start_recording)
        else:
            self._update_status_ready()

    def on_meter_style_toggled(self, new_style: str) -> None:
        if new_style not in METER_STYLES or new_style == self._cfg.meter_style:
            return
        self._cfg.meter_style = new_style
        save_live_prefs(self._cfg)
        self.mic_meter.set_meter_style(new_style)
        self.waveform_strip.setVisible(new_style == "waveform_5s")
        ms_idx = self.meter_style_combo.findData(new_style)
        if ms_idx >= 0:
            self.meter_style_combo.setCurrentIndex(ms_idx)
        self._set_status(f"电平显示已切换为：{METER_STYLES[new_style]}")

    def on_auto_copy_toggled(self, checked: bool) -> None:
        self._cfg.auto_copy = checked
        save_live_prefs(self._cfg)

    def on_auto_copy_clear_toggled(self, checked: bool) -> None:
        self._cfg.auto_copy_and_clear = checked
        save_live_prefs(self._cfg)

    def on_top_toggled(self, checked: bool) -> None:
        self._cfg.always_on_top = checked
        save_live_prefs(self._cfg)
        self._apply_always_on_top(checked)

    def on_open_terms(self) -> None:
        path = terms_yaml_path()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("terms: []\nprotect: []\n", encoding="utf-8")
        try:
            subprocess.Popen(["xdg-open", str(path)], start_new_session=True)
        except Exception as exc:
            QMessageBox.information(self, "科研词表路径", f"请手动编辑:\n{path}\n({exc})")

    def on_reload_config(self) -> None:
        self._cfg = load_live_config()
        self._lexicon = load_academic_lexicon()
        self._global_hotkey = read_kde_global_shortcut() or self._global_hotkey
        s_idx = self.scene_combo.findData(self._cfg.scene_preset)
        if s_idx >= 0:
            self.scene_combo.blockSignals(True)
            self.scene_combo.setCurrentIndex(s_idx)
            self.scene_combo.blockSignals(False)
        self._update_toggle_btn_label()
        term_count = len(self._lexicon.rules) + len(self._lexicon.protect)
        self.terms_btn.setToolTip(f"编辑 {term_count} 条科研与编程词表: {terms_yaml_path()}")
        self._set_status(f"✓ 已重载配置与 {term_count} 条词表")

    def toggle_recording(self) -> None:
        if self._recording:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self) -> None:
        if self._recording:
            return
        if self.stack.currentIndex() != 0:
            self.btn_view_editor.setChecked(True)
            self.on_view_tab_clicked(0)

        self._pending_copy_on_stop = False
        self._pending_auto_clear_on_stop = False
        self._last_raise_only_ts = 0.0
        self._cfg = load_live_config()
        self._lexicon = load_academic_lexicon()

        if self._cfg.engine == "cloud_realtime":
            if not self._cfg.api_key or self._cfg.api_key.startswith("REPLACE_WITH"):
                self.on_view_tab_clicked(2)
                self.settings_feedback_label.setText("请先在上方填写有效的阿里云百炼 API Key 并保存")
                return

            cloud_corpus = build_cloud_corpus(
                self._cfg.scene_preset,
                self._lexicon,
                self._cfg.extra_corpus,
            )
            session: BailianRealtimeAsrSession | LocalStreamingAsrSession = BailianRealtimeAsrSession(
                cfg=self._cfg,
                corpus_text=cloud_corpus,
                on_interim=lambda txt: self._signals.interim_changed.emit(txt),
                on_completed=lambda txt: self._signals.completed_received.emit(txt),
                on_status=lambda st: self._signals.status_changed.emit(st),
                on_error=lambda err: self._signals.error_occurred.emit(err),
                on_closed=lambda: self._signals.session_closed.emit(),
            )
        else:
            session = LocalStreamingAsrSession(
                cfg=self._cfg,
                on_interim=lambda txt: self._signals.interim_changed.emit(txt),
                on_completed=lambda txt: self._signals.completed_received.emit(txt),
                on_status=lambda st: self._signals.status_changed.emit(st),
                on_error=lambda err: self._signals.error_occurred.emit(err),
                on_closed=lambda: self._signals.session_closed.emit(),
            )

        try:
            session.start()
        except Exception as exc:
            self._on_error_ui(str(exc))
            return

        self._asr_session = session
        self._audio = PipeWireAudioCapture(
            on_chunk=self._on_audio_chunk,
            on_rms_slices=lambda sl: self._signals.rms_slices_received.emit(sl),
            on_error=lambda err: self._signals.error_occurred.emit(err),
        )
        try:
            self._audio.start()
        except Exception as exc:
            self._audio = None
            self._asr_session = None
            threading.Thread(target=session.stop, daemon=True).start()
            self._on_error_ui(str(exc))
            return

        self._recording = True
        self._meter_model.reset()
        self._mic_device_label = get_default_mic_info()
        self.waveform_strip.set_context(self._cfg.vad_mode, self._cfg.engine, self._mic_device_label)
        self.mic_meter.set_active(True)
        self.waveform_strip.set_active(True)
        self.toggle_btn.setProperty("recording", True)
        self._update_toggle_btn_label()
        self._repolish(self.toggle_btn)
        self._refresh_engine_controls()

    def _on_audio_chunk(self, pcm: bytes) -> None:
        if not self._recording:
            return
        session = self._asr_session
        if session is not None:
            session.send_pcm(pcm)

    def on_commit_segment(self) -> None:
        if not self._recording or self._asr_session is None:
            return
        self._asr_session.commit_utterance()
        self._set_status("已触发立即分段，正在定稿并继续监听…")

    def stop_recording(self, trigger_auto_clear: bool = True) -> None:
        if not self._recording:
            return
        self._recording = False
        self._last_raise_only_ts = 0.0
        self._pending_copy_on_stop = trigger_auto_clear and (
            self.auto_copy_cb.isChecked() or self.auto_copy_clear_cb.isChecked()
        )
        self._pending_auto_clear_on_stop = trigger_auto_clear and self.auto_copy_clear_cb.isChecked()

        self.mic_meter.set_active(False)
        self.waveform_strip.set_active(False)
        self._meter_model.reset()
        self.toggle_btn.setProperty("recording", False)
        self._update_toggle_btn_label()
        self._repolish(self.toggle_btn)
        self._refresh_engine_controls()

        audio = self._audio
        self._audio = None
        if audio is not None:
            audio.stop()

        session = self._asr_session
        self._asr_session = None
        if session is not None:
            self._set_status("正在收尾最后一句…")
            threading.Thread(target=session.stop, daemon=True).start()
        else:
            self._on_session_closed_ui()

    def _on_rms_slices_ui(self, slices: list[float]) -> None:
        level, clip = self._meter_model.push_rms_slices(slices)
        self.mic_meter.set_level(level, clip=clip)
        if self.waveform_strip.isVisible():
            self.waveform_strip.update()

    def _on_interim_ui(self, text: str) -> None:
        active = bool(text)
        if active:
            normalized = self._lexicon.normalize(text)
            self.interim_label.setText(normalized)
        else:
            self.interim_label.setText("等待语音输入（说话时此处实时滚动显示未定稿半句）")

        for w in (self.stream_strip, self.stream_tag, self.interim_label):
            if w.property("active") != active:
                w.setProperty("active", active)
                self._repolish(w)

    def _on_completed_ui(self, text: str) -> None:
        normalized = self._lexicon.normalize(text).strip()
        if not normalized:
            return
        existing = self.transcript_edit.toPlainText()
        if not existing:
            new_text = normalized
        elif existing.endswith(("\n", " ", "\t")):
            new_text = existing + normalized
        else:
            joiner = " " if (existing[-1].isascii() and normalized[0].isascii()) else ""
            new_text = existing + joiner + normalized

        self.transcript_edit.setPlainText(new_text)
        cursor = self.transcript_edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.transcript_edit.setTextCursor(cursor)

        self._set_status(f"已落盘保存（当前 {len(new_text)} 字 · 停止会话后统一写入剪贴板 1 条）")

    def _on_error_ui(self, error: str) -> None:
        self._set_status(f"错误: {error}")
        if self._recording:
            self.stop_recording(trigger_auto_clear=False)

    def _copy_and_clear_text(self, text: str, reason: str, history_source: str = "") -> None:
        clean = text.strip()
        if not clean:
            return
        if history_source:
            append_history(clean, source=history_source)
        copied = copy_to_clipboard(clean)
        self._last_cleared_text = clean
        self.restore_btn.setEnabled(True)
        self.transcript_edit.clear()
        self._on_interim_ui("")
        snippet = clean[:22] + ("…" if len(clean) > 22 else "")
        if copied:
            self._set_status(f"✓ {reason}并清空（{len(clean)} 字：「{snippet}」· 已存档至历史）")
        else:
            self._set_status(f"✓ 已存档至历史并清空（{len(clean)} 字）")

    def _on_session_closed_ui(self) -> None:
        if self._recording:
            return
        self._on_interim_ui("")
        should_copy = self._pending_copy_on_stop
        should_clear = self._pending_auto_clear_on_stop
        self._pending_copy_on_stop = False
        self._pending_auto_clear_on_stop = False

        current = self.transcript_edit.toPlainText().strip()
        if current:
            append_history(current, source=self._cfg.engine)
            if should_clear:
                self._copy_and_clear_text(current, "整轮会话已复制")
                return
            if should_copy:
                if copy_to_clipboard(current):
                    self._set_status(f"✓ 整轮会话已写入剪贴板 1 条并存档至历史（{len(current)} 字）")
                    return
        self._update_status_ready()

    def on_copy_all(self) -> None:
        text = self.transcript_edit.toPlainText().strip()
        if not text:
            self._set_status("手稿为空，无可复制内容")
            return
        if self.auto_copy_clear_cb.isChecked():
            self._copy_and_clear_text(text, "已复制全文", history_source="live_window")
            return
        if copy_to_clipboard(text):
            self._set_status(f"✓ 已复制全文到剪贴板（{len(text)} 字）")

    def on_copy_and_clear(self) -> None:
        text = self.transcript_edit.toPlainText().strip()
        if not text:
            self._set_status("手稿为空，无可复制内容")
            return
        self._copy_and_clear_text(text, "已复制全文", history_source="live_window")

    def on_polish_and_copy(self) -> None:
        if self._polishing:
            return
        text = self.transcript_edit.toPlainText().strip()
        if not text:
            self._set_status("手稿为空，无法润色")
            return

        self._cfg = load_live_config()
        if not self._cfg.api_key or self._cfg.api_key.startswith("REPLACE_WITH"):
            self.on_view_tab_clicked(2)
            self.settings_feedback_label.setText("请先填写有效的阿里云百炼 API Key 并保存")
            return

        self._polishing = True
        self.polish_btn.setEnabled(False)
        self._set_status(f"正在调用百炼 {self._cfg.polish_model} 进行科研润色…")

        def worker() -> None:
            try:
                polished = polish_research_text(text, self._cfg)
                self._signals.polish_finished.emit(polished, "")
            except Exception as exc:
                self._signals.polish_finished.emit("", str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_polish_finished_ui(self, polished: str, error: str) -> None:
        self._polishing = False
        self.polish_btn.setEnabled(True)
        if error:
            self._set_status(f"润色失败: {error}")
            return
        if polished:
            append_history(polished, source="ai_polish")
            if self.auto_copy_clear_cb.isChecked():
                self._copy_and_clear_text(polished, "科研润色结果已复制")
            else:
                self.transcript_edit.setPlainText(polished)
                if copy_to_clipboard(polished):
                    self._set_status(f"✓ 科研润色完成，已复制并存档至历史（{len(polished)} 字）")
                else:
                    self._set_status("✓ 科研润色完成并存档至历史")

    def on_clear(self) -> None:
        existing = self.transcript_edit.toPlainText().strip()
        if existing:
            append_history(existing, source="live_window")
            self._last_cleared_text = existing
            self.restore_btn.setEnabled(True)
        self.transcript_edit.clear()
        self._on_interim_ui("")
        self._set_status("已清空手稿（原文已自动备份至「历史」与「恢复上次」）")

    def on_restore_last(self) -> None:
        if not self._last_cleared_text:
            return
        self.transcript_edit.setPlainText(self._last_cleared_text)
        cursor = self.transcript_edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.transcript_edit.setTextCursor(cursor)
        self._set_status(f"✓ 已恢复上次手稿（{len(self._last_cleared_text)} 字）")

    def closeEvent(self, event) -> None:  # noqa: N802
        save_live_draft(self.transcript_edit.toPlainText())
        self.stop_recording(trigger_auto_clear=False)
        self._control_server.stop()
        super().closeEvent(event)


def run_app(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    if "--toggle" in args:
        if send_control_command("toggle"):
            return 0
        start_immediately = True
    elif "--show" in args:
        if send_control_command("show"):
            return 0
        start_immediately = False
    elif "--stop" in args:
        send_control_command("stop")
        return 0
    else:
        if send_control_command("show"):
            return 0
        start_immediately = "--start" in args

    app = QApplication(sys.argv)
    app.setApplicationName("VoCoType · 实时听写")
    app.setDesktopFileName("vocotype-live")

    win = LiveVoiceWindow(start_immediately=start_immediately)
    win.show()
    return app.exec()
