#!/usr/bin/env bash
# Private-loopback free preview gateway; make public only through an approved HTTPS proxy.
set -euo pipefail
umask 077
repo="${LX_REPO:-/opt/lx-manhwa-edit}"
venv="${LX_VENV:-/opt/lxmanhwa-venv}"
state="${LX_STATE:-/root/.config/lxmanhwa}"
[[ -s "$state/token" && -s "$state/engine.json" ]] || { echo "Run start-server.sh setup first" >&2; exit 1; }
export BT_TOKEN="$(cat "$state/token")" BT_MODE=engine BT_ROOT="$repo/engine/source"
# Optional provider credential is operator-supplied and never in an APK or source ZIP.
if [[ -z "${LX_GOOGLE_TRANSLATE_KEY:-}" && -s "$state/google_key" ]]; then
  export LX_GOOGLE_TRANSLATE_KEY="$(cat "$state/google_key")"
fi
# Public preview never uses an administrator's paid translation provider.
# On a measured CPU/RAM budget an operator may enable an already-installed
# LaMa model. No app/client can switch this setting or trigger downloads.
preview_inpainter="${LX_PREVIEW_INPAINTER:-}"
# Restore the quality preset automatically when the already-verified weight
# file survives a VPS restart. Never fetch weights as part of a client request.
if [[ -z "$preview_inpainter" ]]; then
  if [[ -s "$repo/engine/source/data/models/lama_large_512px.ckpt" ]]; then
    preview_inpainter=lama_large_512px
  else
    preview_inpainter=opencv-tela
  fi
fi
export LX_WARM_ENGINE="${LX_WARM_ENGINE:-1}"
export LX_NATIVE_INPAINT_RETRY="${LX_NATIVE_INPAINT_RETRY:-1}"
export LX_SCREENTONE_RESTORE="${LX_SCREENTONE_RESTORE:-1}"
export LX_PUBLIC_NEURAL_INPAINT="${LX_PUBLIC_NEURAL_INPAINT:-1}"
export LX_PUBLIC_MAX_PENDING="${LX_PUBLIC_MAX_PENDING:-1}"
case "$preview_inpainter" in
  opencv-tela) ;;
  lama_large_512px)
    [[ -s "$repo/engine/source/data/models/lama_large_512px.ckpt" ]] || {
      echo 'Install/verify the LaMa model before enabling it for preview' >&2; exit 1; }
    ;;
  *) echo 'Unsupported preview inpaint model' >&2; exit 1 ;;
esac
"$venv/bin/python" - "$repo/backend/engine-config.cpu.json" "$state/preview-engine.json" "$preview_inpainter" <<'PYCONFIG'
import json, sys
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text())
cfg['module']['inpainter'] = sys.argv[3]
cfg['module']['translator'] = 'google'
Path(sys.argv[2]).write_text(json.dumps(cfg, ensure_ascii=False))
PYCONFIG
export BT_CONFIG="$state/preview-engine.json" BT_PYTHON="$venv/bin/python"
export QT_QPA_PLATFORM=offscreen OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NUMBA_NUM_THREADS=1
export XDG_RUNTIME_DIR="$state/runtime"
mkdir -p "$XDG_RUNTIME_DIR"; chmod 700 "$XDG_RUNTIME_DIR"
cd "$repo/backend"
exec "$venv/bin/python" -m uvicorn public_gateway:app --host 127.0.0.1 --port "${LX_PREVIEW_PORT:-7861}" --workers 1 --limit-concurrency 64
