#!/usr/bin/env bash
# Run inside the repository's Codespace for development and testing only.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v docker >/dev/null || { echo 'Docker is not installed in this Codespace.' >&2; exit 1; }
docker info >/dev/null
umask 077
state_dir="$HOME/.config/lx-manhwa-edit"
mkdir -p "$state_dir"
chmod 700 "$state_dir"
if [[ ! -s "$state_dir/server.env" ]]; then
    python3 -c 'import secrets; print("BT_TOKEN="+secrets.token_urlsafe(32))' > "$state_dir/server.env"
fi
chmod 600 "$state_dir/server.env"
docker build -f backend/Dockerfile.codespaces -t lx-manhwa-edit:codespaces .
if docker container inspect lx-manhwa-edit-test >/dev/null 2>&1; then
    docker start lx-manhwa-edit-test >/dev/null
else
    docker run -d --name lx-manhwa-edit-test --env-file "$state_dir/server.env" \
        -p 127.0.0.1:7860:7860 \
        -v lx-manhwa-edit-models:/opt/ballons/data/models \
        lx-manhwa-edit:codespaces >/dev/null
fi
for n in $(seq 1 45); do
    if curl -fsS http://127.0.0.1:7860/health; then
        echo; echo 'API is listening. Engine OCR and actual translation still need a smoke test.'
        echo 'Use the Ports panel to forward 7860. Keep the port private until the token and translation test are ready.'
        echo 'The connection token is stored locally at ~/.config/lx-manhwa-edit/server.env; do not commit it.'
        exit 0
    fi
    sleep 2
done
docker logs --tail 80 lx-manhwa-edit-test >&2
exit 1
