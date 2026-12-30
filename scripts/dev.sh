#!/usr/bin/env bash
# Prepare a checkout and serve it on this machine. The mode defaults to a rehearsal.
#   scripts/dev.sh [local|rehearsal] [more options for `serve`]
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
mode="${1:-rehearsal}"
[ "$#" -gt 0 ] && shift
case "$mode" in local | rehearsal) ;; *) echo "the mode has to be local or rehearsal" >&2; exit 2 ;; esac

run=(uv run)
if [ -f .env ]; then run+=(--env-file .env); fi
uv sync --quiet
if [ ! -f apps/web/out/index.html ]; then
  (cd apps/web && npm ci && npm run build)
fi
if [ -z "${FORKCAST_OWNER_PASSPHRASE_SHA256:-}" ] && ! grep -qs '^FORKCAST_OWNER_PASSPHRASE_SHA256=.' .env; then
  made="$("${run[@]}" python -m forkcast hash-passphrase)"
  export FORKCAST_OWNER_PASSPHRASE_SHA256="${made##*=}"
  echo "Passphrase for this run only: $(sed -n 's/^Passphrase, shown only now: //p' <<<"$made")"
fi
"${run[@]}" python -m forkcast doctor --mode "$mode" || echo "Continuing, although something is missing."
exec "${run[@]}" python -m forkcast serve --mode "$mode" "$@"
