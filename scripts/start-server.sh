#!/usr/bin/env bash
# CPU server install for Debian 12/13, no Docker daemon required.
set -euo pipefail
umask 077
mode="${1:-start}"
case "$mode" in start|setup|token|check) ;; *) exit 2;; esac
repo=/opt/lx-manhwa-edit
venv=/opt/lxmanhwa-venv
state=/root/.config/lxmanhwa
mkdir -p "$state"
if [[ "$mode" == token ]]; then
  if [[ -s "$state/token" ]]; then cat "$state/token"; echo; else echo "Run setup first." >&2; exit 1; fi
  exit
fi
if [[ "$mode" == check ]]; then
  curl -fsS "http://127.0.0.1:${LX_PORT:-7860}/health"; echo
  exit
fi
. /etc/os-release
if [[ "${ID:-}" != debian || ( "${VERSION_ID:-}" != 12 && "${VERSION_ID:-}" != 13 ) ]]; then
  echo "Debian 12/13 is required." >&2; exit 1
fi
if [[ "$(dpkg --print-architecture)" != amd64 && "${VERSION_ID:-}" == 12 ]]; then
  echo "Debian 12 requires amd64 Qt wheels." >&2; exit 1
fi
glib=libglib2.0-0; [[ "$VERSION_ID" == 13 ]] && glib=libglib2.0-0t64 || true
export DEBIAN_FRONTEND=noninteractive
if [[ ! -f "$state/installed-v1" ]]; then
  apt-get -o DPkg::Lock::Timeout=300 update
  apt-get -o DPkg::Lock::Timeout=300 install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-por ca-certificates curl git python3 python3-venv python3-dev \
    build-essential pkg-config libgl1 libegl1 "$glib" libdbus-1-3 libfontconfig1 \
    libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
    libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 libxcb-shape0 \
    libxcb-randr0 libxcb-xfixes0 libxcb-sync1 libxcb-glx0 libxcb1 libgomp1 fonts-noto-core fonts-noto-cjk
  if [[ ! -e "$repo" ]]; then git clone --depth 1 https://github.com/chiuaquang/lx-manhwa-edit.git "$repo"; fi
  [[ -f "$repo/backend/main.py" && -f "$repo/engine/source/requirements.txt" ]] || { echo "Invalid project directory: $repo"; exit 1; }
  python3 -m venv "$venv"
  "$venv/bin/python" -m pip install --upgrade pip setuptools wheel
  "$venv/bin/python" -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch torchvision
  "$venv/bin/python" -m pip install --no-cache-dir -r "$repo/engine/source/requirements.txt" -r "$repo/backend/requirements.txt"
  "$venv/bin/python" -m pip check
  QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=1 "$venv/bin/python" - <<'PY'
import torch, torchvision, cv2, fastapi, numba, PIL
from qtpy.QtWidgets import QApplication
app = QApplication([])
print("Imports OK:", torch.__version__, torchvision.__version__, cv2.__version__)
print("Qt offscreen OK")
PY
  touch "$state/installed-v1"
fi
# Install bundled OFL comic fonts for the headless Qt renderer.
if [[ -d "$repo/backend/fonts" ]]; then
  mkdir -p /usr/local/share/fonts/lxmanhwa
  install -m 0644 "$repo"/backend/fonts/*/*.ttf /usr/local/share/fonts/lxmanhwa/
  if command -v fc-cache >/dev/null; then fc-cache -f /usr/local/share/fonts/lxmanhwa; fi
fi
if [[ ! -s "$state/token" ]]; then
  "$venv/bin/python" -c 'import secrets; print(secrets.token_urlsafe(32))' > "$state/token"
fi
if [[ ! -s "$state/engine.json" ]]; then
  "$venv/bin/python" - "$repo/backend/engine-config.cpu.json" "$state/engine.json" <<'PY'
import json, sys
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
# Preserve real OCR/Google translation while using lightweight OpenCV image cleanup on a low-memory host.
cfg["module"]["inpainter"] = "opencv-tela"
Path(sys.argv[2]).write_text(json.dumps(cfg, ensure_ascii=False))
PY
fi
echo "Local API: http://127.0.0.1:${LX_PORT:-7860}/docs"
echo "Private token: $state/token; use: bash start-server.sh token"
echo "Models download on first actual translation; CPU can be slow. Keep the service running."
if [[ "$mode" == setup ]]; then exit; fi
export BT_TOKEN="$(cat "$state/token")" BT_MODE=engine BT_ROOT="$repo/engine/source"
export BT_CONFIG="$state/engine.json" BT_PYTHON="$venv/bin/python"
export QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NUMBA_NUM_THREADS=1
export XDG_RUNTIME_DIR="$state/runtime"
mkdir -p "$XDG_RUNTIME_DIR"; chmod 700 "$XDG_RUNTIME_DIR"
cd "$repo/backend"
exec "$venv/bin/python" -m uvicorn main:app --host "${LX_HOST:-127.0.0.1}" --port "${LX_PORT:-7860}" --workers 1
