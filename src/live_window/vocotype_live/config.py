"""Configuration, shared Bailian API key loading, and academic terms loader."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


DEFAULT_REALTIME_URL = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
)
DEFAULT_POLISH_ENDPOINT = (
    "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
)
DEFAULT_POLISH_MODEL = "qwen-plus"


def vocotype_config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "vocotype"


def shared_config_path() -> Path:
    return vocotype_config_dir() / "config.json"


def terms_yaml_path() -> Path:
    env_path = os.environ.get("VOCOTYPE_TERMS_FILE", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return vocotype_config_dir() / "terms.yaml"


def live_prefs_path() -> Path:
    return vocotype_config_dir() / "live_window.json"


def runtime_socket_path(name: str) -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if runtime and runtime.startswith("/"):
        return str(Path(runtime) / name)
    return f"/tmp/{name}-{os.getuid()}"


def vocotype_core_socket_path() -> str:
    for env_key in ("VOCOTYPE_FCITX5_SOCKET", "VOCOTYPE_SOCKET"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    return runtime_socket_path("vocotype-fcitx5.sock")


def live_control_socket_path() -> str:
    return runtime_socket_path("vocotype-live.sock")


@dataclass
class TermRule:
    canonical: str
    aliases: list[str] = field(default_factory=list)


@dataclass
class AcademicLexicon:
    rules: list[TermRule] = field(default_factory=list)
    protect: list[str] = field(default_factory=list)
    corpus_text: str = ""
    _compiled_aliases: list[tuple[re.Pattern[str], str]] = field(
        default_factory=list, repr=False
    )

    def normalize(self, text: str) -> str:
        """Apply deterministic case-insensitive longest-match alias normalization."""
        if not text or not self._compiled_aliases:
            return text
        out = text
        for pattern, canonical in self._compiled_aliases:
            out = pattern.sub(canonical, out)
        return out


def _is_ascii_word(s: str) -> bool:
    return bool(s) and all(ord(ch) < 128 for ch in s)


def load_academic_lexicon(path: Path | None = None) -> AcademicLexicon:
    p = path or terms_yaml_path()
    if not p.is_file():
        return AcademicLexicon()

    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception:
        return AcademicLexicon()

    rules: list[TermRule] = []
    corpus_tokens: list[str] = []
    seen_corpus: set[str] = set()
    alias_pairs: list[tuple[str, str]] = []

    for item in data.get("terms") or []:
        if not isinstance(item, dict):
            continue
        canonical = str(item.get("canonical", "")).strip()
        if not canonical:
            continue
        aliases = [
            str(a).strip()
            for a in (item.get("aliases") or [])
            if str(a).strip() and str(a).strip() != canonical
        ]
        rules.append(TermRule(canonical=canonical, aliases=aliases))
        if canonical.lower() not in seen_corpus:
            seen_corpus.add(canonical.lower())
            corpus_tokens.append(canonical)
        for a in aliases:
            alias_pairs.append((a, canonical))

    protect: list[str] = []
    for item in data.get("protect") or []:
        word = str(item).strip()
        if not word:
            continue
        protect.append(word)
        if word.lower() not in seen_corpus:
            seen_corpus.add(word.lower())
            corpus_tokens.append(word)

    # Longest-match first so "nebula u" matches before "nebula"
    alias_pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
    compiled: list[tuple[re.Pattern[str], str]] = []
    for alias, canonical in alias_pairs:
        escaped = re.escape(alias)
        prefix = r"(?<![A-Za-z0-9_])" if (alias and alias[0].isascii() and alias[0].isalnum()) else ""
        suffix = r"(?![A-Za-z0-9_])" if (alias and alias[-1].isascii() and alias[-1].isalnum()) else ""
        pat = re.compile(f"{prefix}{escaped}{suffix}", re.IGNORECASE)
        compiled.append((pat, canonical))

    # Build raw academic term list for deep-research preset (well within Bailian's 10k-token limit).
    corpus_text = "、".join(corpus_tokens)

    return AcademicLexicon(
        rules=rules,
        protect=protect,
        corpus_text=corpus_text,
        _compiled_aliases=compiled,
    )


SCENE_PRESETS: dict[str, tuple[str, str]] = {
    "mixed": ("科研+编程", "科研与编程双语境（默认，精炼高频词避免热词误偏置）"),
    "coding": ("编程 Vibe", "软件工程、Vibe Coding、AI Agent、Git 与 Linux 工作流"),
    "research": ("深度科研", "完整学科词表（光学/力学/物理/信息/数学/ML）+ 论文公式口述"),
}

_MIXED_SCENE_CORPUS = (
    "说话人是一位从事实验力学、光测力学、断裂力学与计算成像研究的科研人员，"
    "同时日常在 Linux 桌面环境下用 AI 工具进行编程开发（vibe coding），习惯中英夹杂口述技术思路、实验方案与代码修改。\n"
    "AI 与 Vibe Coding 高频词：vibe coding、Agent、subagent、主 Agent、Harness、Antigravity、Pi、"
    "Claude、Gemini、GPT、OpenAI、DeepSeek、Qwen、千问、Kimi、Codex、Cursor、Prompt、提示词、System Prompt、"
    "MCP、Skill、Workflow、Context、Token、API Key、WebSocket、Markdown、PPT、额度、上下文、工作流。\n"
    "编程与 Linux 高频词：Git、GitHub、commit、push、pull、fork、branch、merge、diff、PR、CLI、SSH、Docker、"
    "Linux、Arch Linux、KDE、Plasma、Wayland、Fcitx5、PipeWire、Python、PyTorch、NumPy、SciPy、C++、TypeScript、"
    "Qt、JSON、YAML、LaTeX、Overleaf、arXiv、Zotero、VoCoType、API、endpoint、SDK、"
    "bug、debug、refactor、socket、async、hook、plugin、UI、前端、后端、终端、快捷键、配置。\n"
    "语音与界面常用词（注意区分同音词）：剪贴板、会话、长会话、长文本、上屏、分段上屏、置前、置顶、润色、热词、词表、"
    "聚焦、失焦、F9、F10、Ctrl、Alt、Shift。\n"
    "科研高频词（力学、光学与成像）：断裂力学、断裂、断裂准则、裂纹、裂纹扩展、疲劳、疲劳寿命、奇异性、应力奇异性、"
    "应力强度因子、能量释放率、J积分、实验力学、光测力学、数字图像相关、DIC、云纹、光弹性、散斑、"
    "计算成像、单像素成像、single-pixel imaging、ghost imaging、压缩感知、Hadamard、相位恢复、衍射、干涉、全息、"
    "场强、nabla u、梯度、正问题、反问题、正则化、消融实验、灵敏度、观测、时间序列。"
)

_CODING_SCENE_CORPUS = (
    "说话人正在 Linux 桌面环境下使用 AI 编程工具进行开发（vibe coding），习惯中英夹杂口述需求、架构设计、排错、Git 操作与 Agent 工作流。\n"
    "AI 与 Agent 高频词：vibe coding、Agent、subagent、主 Agent、Harness、Antigravity、Pi、Claude、Gemini、GPT、"
    "OpenAI、DeepSeek、Qwen、千问、Kimi、Codex、Cursor、Prompt、提示词、System Prompt、MCP、Skill、Workflow、"
    "Context、Token、RAG、LLM、VLM、额度、上下文、工具调用。\n"
    "编程语言与工程高频词：Python、C++、TypeScript、JavaScript、Rust、Go、Bash、HTML、CSS、Qt、PySide6、"
    "React、Next.js、Node.js、FastAPI、PyTorch、NumPy、JSON、YAML、TOML、Markdown、SQL、Regex、"
    "API、API Key、REST、WebSocket、HTTP、HTTPS、localhost、port、socket、async、await、callback、"
    "hook、plugin、middleware、schema、config、env、log、debug、refactor、lint、unit test、benchmark。\n"
    "Git 与 Linux 高频词：Git、GitHub、commit、push、pull、fetch、rebase、merge、branch、checkout、stash、fork、"
    "PR、issue、diff、CLI、SSH、Docker、systemd、Linux、Arch Linux、KDE、Plasma、Wayland、KWin、Fcitx5、PipeWire、"
    "pacman、yay、conda、uv、pip、venv、tmux、vim、neovim、VS Code。\n"
    "界面与操作高频词：剪贴板、会话、长会话、长文本、上屏、分段上屏、置前、置顶、快捷键、弹窗、焦点、F9、F10、Ctrl、Alt、Shift、Esc。"
)

_RESEARCH_SCENE_HEADER = (
    "说话人是一位理工科科研人员，正在进行中英混合学术口述，涵盖实验力学、光测力学、断裂力学、连续介质力学、"
    "光学与计算成像、物理学、信息论与信号处理、数学优化、机器学习论文写作与 LaTeX 公式推导。\n"
    "核心高频词：断裂力学、断裂、断裂准则、奇异性、应力奇异性、应力强度因子、疲劳、裂纹、实验力学、光测力学、"
    "数字图像相关、DIC、单像素成像、single-pixel imaging、ghost imaging、压缩感知、Hadamard、相位恢复、散斑、"
    "全息、衍射、干涉、场强、nabla u、LaTeX、Overleaf、arXiv、BibTeX、PyTorch、消融实验、正则化、反问题。\n"
    "完整学科词表："
)


def build_cloud_corpus(
    scene_preset: str,
    lexicon: AcademicLexicon,
    extra_corpus: str = "",
) -> str:
    """Build focused Qwen3-ASR corpus.text for the chosen scene to prevent hotword over-biasing."""
    preset = scene_preset if scene_preset in SCENE_PRESETS else "mixed"
    if preset == "coding":
        base = _CODING_SCENE_CORPUS
    elif preset == "research":
        base = _RESEARCH_SCENE_HEADER + (lexicon.corpus_text or "")
    else:
        base = _MIXED_SCENE_CORPUS

    extra = extra_corpus.strip()
    if extra:
        return f"{base}\n用户补充语境与专有名词：\n{extra}"
    return base


METER_STYLES: dict[str, str] = {
    "waveform_5s": "5 秒全宽电平波形（含底噪、信噪比与触发线）",
    "bar": "顶部横向音量条（紧凑模式）",
}


@dataclass
class LiveConfig:
    api_key: str = ""
    realtime_url: str = DEFAULT_REALTIME_URL
    polish_endpoint: str = DEFAULT_POLISH_ENDPOINT
    polish_model: str = DEFAULT_POLISH_MODEL
    engine: str = "cloud_realtime"  # "cloud_realtime" | "local_cpu"
    scene_preset: str = "mixed"     # "mixed" | "coding" | "research"
    meter_style: str = "waveform_5s"  # "waveform_5s" | "bar"
    vad_mode: str = "whisper"       # "ultra_whisper" | "whisper" | "normal" | "manual"
    silence_ms: int = 800
    auto_copy: bool = True
    auto_copy_and_clear: bool = False
    always_on_top: bool = True
    extra_corpus: str = ""
    custom_polish_prompt: str = ""


VAD_PRESETS: dict[str, tuple[str, float | None]] = {
    "ultra_whisper": ("极轻语 (0.08)", 0.08),
    "whisper": ("轻语 (0.15)", 0.15),
    "normal": ("正常 (0.25)", 0.25),
    "manual": ("手动 (无VAD)", None),
}


def load_live_config() -> LiveConfig:
    cfg = LiveConfig()

    shared_path = shared_config_path()
    if shared_path.is_file():
        try:
            shared: dict[str, Any] = json.loads(shared_path.read_text(encoding="utf-8"))
            slm = shared.get("slm") or {}
            key = str(slm.get("api_key", "")).strip()
            key_env = str(slm.get("api_key_env", "")).strip()
            if not key and key_env:
                key = os.environ.get(key_env, "").strip()
            if not key:
                key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
            cfg.api_key = key

            endpoint = str(slm.get("endpoint", "")).strip()
            if endpoint:
                cfg.polish_endpoint = endpoint
            model = str(slm.get("model", "")).strip()
            if model:
                cfg.polish_model = model
        except Exception:
            pass
    else:
        cfg.api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()

    prefs_path = live_prefs_path()
    if prefs_path.is_file():
        try:
            prefs: dict[str, Any] = json.loads(prefs_path.read_text(encoding="utf-8"))
            if prefs.get("engine") in ("cloud_realtime", "local_cpu"):
                cfg.engine = prefs["engine"]
            if prefs.get("scene_preset") in SCENE_PRESETS:
                cfg.scene_preset = prefs["scene_preset"]
            if prefs.get("meter_style") in METER_STYLES:
                cfg.meter_style = prefs["meter_style"]
            if prefs.get("vad_mode") in VAD_PRESETS:
                cfg.vad_mode = prefs["vad_mode"]
            if isinstance(prefs.get("silence_ms"), int):
                cfg.silence_ms = max(300, min(3000, prefs["silence_ms"]))
            if isinstance(prefs.get("auto_copy"), bool):
                cfg.auto_copy = prefs["auto_copy"]
            if isinstance(prefs.get("auto_copy_and_clear"), bool):
                cfg.auto_copy_and_clear = prefs["auto_copy_and_clear"]
            if isinstance(prefs.get("always_on_top"), bool):
                cfg.always_on_top = prefs["always_on_top"]
            if isinstance(prefs.get("realtime_url"), str) and prefs["realtime_url"].strip():
                cfg.realtime_url = prefs["realtime_url"].strip()
            if isinstance(prefs.get("extra_corpus"), str):
                cfg.extra_corpus = prefs["extra_corpus"]
            if isinstance(prefs.get("custom_polish_prompt"), str):
                cfg.custom_polish_prompt = prefs["custom_polish_prompt"]
        except Exception:
            pass

    return cfg


def save_shared_api_settings(
    api_key: str,
    polish_endpoint: str,
    polish_model: str,
) -> None:
    """Atomically update slm.api_key / endpoint / model in ~/.config/vocotype/config.json (0600)."""
    path = shared_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
    slm = data.get("slm")
    if not isinstance(slm, dict):
        slm = {}
        data["slm"] = slm
    slm["api_key"] = api_key.strip()
    if polish_endpoint.strip():
        slm["endpoint"] = polish_endpoint.strip()
    if polish_model.strip():
        slm["model"] = polish_model.strip()
    if slm["api_key"] and not slm["api_key"].startswith("REPLACE_WITH"):
        slm["enabled"] = True

    tmp = path.with_suffix(".json.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def save_live_prefs(cfg: LiveConfig) -> None:
    """Persist live-window UI preferences (never writes API key here)."""
    prefs_path = live_prefs_path()
    prefs_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "engine": cfg.engine,
        "scene_preset": cfg.scene_preset,
        "meter_style": cfg.meter_style,
        "vad_mode": cfg.vad_mode,
        "silence_ms": cfg.silence_ms,
        "auto_copy": cfg.auto_copy,
        "auto_copy_and_clear": cfg.auto_copy_and_clear,
        "always_on_top": cfg.always_on_top,
        "realtime_url": cfg.realtime_url,
        "extra_corpus": cfg.extra_corpus,
        "custom_polish_prompt": cfg.custom_polish_prompt,
    }
    tmp = prefs_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(prefs_path)
