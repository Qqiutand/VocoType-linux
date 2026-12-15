#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
LIVE_MAIN="$ROOT/src/live_window/main.py"
USER_BIN="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"

mkdir -p "$USER_BIN" "$APP_DIR"
chmod +x "$LIVE_MAIN"

{
  printf '%s\n' '#!/usr/bin/env bash' 'set -euo pipefail'
  printf 'exec python3 %q "$@"\n' "$LIVE_MAIN"
} > "$USER_BIN/vocotype-live"
chmod 0755 "$USER_BIN/vocotype-live"

cat > "$APP_DIR/vocotype-live.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=VoCoType 实时科研语音窗
GenericName=Real-time Voice Dictation
Comment=独立实时流式语音浮窗（阿里云百炼 Qwen3-ASR + 本地纯 CPU FunASR 备用）
Exec=$USER_BIN/vocotype-live
Icon=audio-input-microphone
Terminal=false
Categories=Utility;AudioVideo;
StartupWMClass=vocotype-live
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

# Register default KDE Plasma 6 global shortcut (F10) if not already set
if command -v kwriteconfig6 >/dev/null 2>&1; then
  QT_QPA_PLATFORM=offscreen python3 -c "
import sys
sys.path.insert(0, '$ROOT/src/live_window')
from vocotype_live.shortcuts import read_kde_global_shortcut, apply_kde_global_shortcut
if not read_kde_global_shortcut():
    ok, msg = apply_kde_global_shortcut('F10')
    print(msg)
" 2>/dev/null || true
fi

echo "✓ Installed $USER_BIN/vocotype-live and $APP_DIR/vocotype-live.desktop"
