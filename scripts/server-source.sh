#!/usr/bin/env bash
# Recover or update the *tracked* LX source without exporting server secrets or models.
set -euo pipefail
repo="${LX_REPO:-/opt/lx-manhwa-edit}"
mode="${1:-status}"
if [[ $# -gt 2 ]]; then echo "Usage: $0 status|update|archive [output.tar.gz]" >&2; exit 2; fi
git -C "$repo" rev-parse --is-inside-work-tree >/dev/null
case "$mode" in
  status)
    printf 'Commit: '; git -C "$repo" rev-parse HEAD
    printf 'Branch: '; git -C "$repo" branch --show-current
    printf 'Tracked file changes (names only):\n'
    git -C "$repo" status --short --untracked-files=no
    printf 'Tracked source files: '; git -C "$repo" ls-files | wc -l
    ;;
  update)
    if [[ -n "$(git -C "$repo" status --porcelain --untracked-files=no)" ]]; then
      echo "Tracked local changes exist. Review them before updating; nothing was overwritten." >&2
      exit 1
    fi
    if [[ "$(git -C "$repo" branch --show-current)" != main ]]; then
      echo "Not on main. Switch branches explicitly before updating." >&2; exit 1
    fi
    # Use the fixed project URL, not a remote that may contain an embedded credential.
    before="$(git -C "$repo" rev-parse HEAD)"
    git -C "$repo" fetch https://github.com/chiuaquang/lx-manhwa-edit.git main
    git -C "$repo" merge --ff-only FETCH_HEAD
    after="$(git -C "$repo" rev-parse HEAD)"
    if ! git -C "$repo" diff --quiet "$before" "$after" -- backend/requirements.txt engine/source/requirements.txt; then
      echo "Requirements changed: update the server virtualenv before restarting the API."
    fi
    printf 'Updated source to %s. Restart the API manually after verification.\n' "$after"
    ;;
  archive)
    if [[ $# -ne 2 || "$2" != *.tar.gz ]]; then
      echo "Specify a new .tar.gz output path outside the project directory." >&2; exit 2
    fi
    out="$(realpath -m -- "$2")"
    root="$(git -C "$repo" rev-parse --show-toplevel)"
    if [[ "$out" == "$root" || "$out" == "$root/"* || -e "$out" || -L "$out" ]]; then
      echo "Refusing to overwrite or create an archive inside the project." >&2; exit 1
    fi
    # Only committed files at HEAD. No untracked config, weights, tokens or uploaded images.
    umask 077
    temp="$(mktemp -- "${out}.partial.XXXXXX")"
    trap 'rm -f -- "$temp"' EXIT
    git -C "$repo" archive --format=tar.gz --prefix=lx-manhwa-edit/ -o "$temp" HEAD
    ln -- "$temp" "$out"
    printf 'Source snapshot (HEAD only): %s\n' "$out"
    ;;
  *) echo "Usage: $0 status|update|archive [output.tar.gz]" >&2; exit 2;;
esac
