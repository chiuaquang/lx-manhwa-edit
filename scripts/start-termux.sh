#!/usr/bin/env bash
# LX Manhwa Edit prototype: private, ARM64 Debian 13 in Termux (no root/Docker daemon).
set -euo pipefail
mode="${1:-start}"
case "$mode" in start|setup|token|check) ;; *) echo "Usage: bash $0 [start|setup|token|check]"; exit 2;; esac
if [[ ! -x "${PREFIX:-}/bin/pkg" ]] || [[ "$(uname -m)" != aarch64 ]]; then
    echo "Run this script from the native ARM64 Termux shell, not inside Debian." >&2
    exit 1
fi
if ! command -v proot-distro >/dev/null; then
    pkg update -y
    pkg install -y proot-distro
fi
container=lxmanhwa
if ! proot-distro login "$container" -- /bin/true >/dev/null 2>&1; then
    # PRoot-Distro 5.x: isolated container name, Debian 13 (trixie).
    proot-distro install debian:13 --name "$container"
fi
if [[ "$mode" == start ]] && command -v termux-wake-lock >/dev/null; then
    termux-wake-lock || true
    trap 'termux-wake-unlock >/dev/null 2>&1 || true' EXIT
fi
proot-distro login "$container" -- bash -s -- "$mode" <<'DEBIAN'
set -euo pipefail
umask 077
mode="$1"
repo=/opt/lx-manhwa-edit
venv=/opt/lxmanhwa-venv
state=/root/.config/lxmanhwa
mkdir -p "$state"
if [[ "$mode" == token ]]; then
  if [[ -s "$state/token" ]]; then cat "$state/token"; echo; else echo "Run setup first." >&2; exit 1; fi
  exit
fi
if [[ "$mode" == check ]]; then
  curl -fsS http://127.0.0.1:7860/health; echo
  exit
fi
. /etc/os-release
if [[ "${VERSION_ID:-}" != 13 || "$(dpkg --print-architecture)" != arm64 ]]; then
  echo "Debian 13 ARM64 is required. Existing data was not modified." >&2; exit 1
fi
export DEBIAN_FRONTEND=noninteractive
if [[ ! -f "$state/installed-v1" ]]; then
  apt-get update
  apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-por ca-certificates curl git python3 python3-venv python3-dev \
    build-essential pkg-config libgl1 libegl1 libglib2.0-0t64 libdbus-1-3 libfontconfig1 \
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
  QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=2 "$venv/bin/python" - <<'PY'
import torch, torchvision, cv2, fastapi, numba, PIL
from qtpy.QtWidgets import QApplication
app = QApplication([])
print("Imports OK:", torch.__version__, torchvision.__version__, cv2.__version__)
print("Qt offscreen OK")
PY
  touch "$state/installed-v1"
fi
if [[ ! -s "$state/token" ]]; then
  "$venv/bin/python" -c 'import secrets; print(secrets.token_urlsafe(32))' > "$state/token"
fi
if [[ ! -s "$state/engine.json" ]]; then
  "$venv/bin/python" - "$repo/backend/engine-config.cpu.json" "$state/engine.json" <<'PY'
import json, sys
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
# Preserve real OCR/Google translation while using lightweight OpenCV image cleanup on a phone.
cfg["module"]["inpainter"] = "opencv-tela"
Path(sys.argv[2]).write_text(json.dumps(cfg, ensure_ascii=False))
PY
fi
echo "Local API: http://127.0.0.1:7860/docs"
echo "Private token: $state/token (in Debian); use: bash start-termux.sh token"
echo "Models download on first actual translation; CPU can be slow. Keep Termux open."
if [[ "$mode" == setup ]]; then exit; fi
export BT_TOKEN="$(cat "$state/token")" BT_MODE=engine BT_ROOT="$repo/engine/source"
export BT_CONFIG="$state/engine.json" BT_PYTHON="$venv/bin/python"
export QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 NUMBA_NUM_THREADS=2
export XDG_RUNTIME_DIR="$state/runtime"
mkdir -p "$XDG_RUNTIME_DIR"; chmod 700 "$XDG_RUNTIME_DIR"
cd "$repo/backend"
exec "$venv/bin/python" -m uvicorn main:app --host 127.0.0.1 --port 7860 --workers 1
DEBIAN
