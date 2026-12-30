#!/usr/bin/env bash
# Save every branch and the status page where they outlive this machine.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
dest="${1:?give a folder outside this checkout}"
mkdir -p "$dest"
./scripts/secret_scan.sh
tmp="$(mktemp -d)"
git bundle create -q "$tmp/last-fix-standing.bundle" --all
git bundle verify -q "$tmp/last-fix-standing.bundle"
cp "$tmp/last-fix-standing.bundle" "$dest/last-fix-standing.bundle"
cp docs/STATUS.md "$dest/STATUS.md"
cat > "$dest/RESTORE.md" <<'T'
# Restore Last Fix Standing

    git clone -b main last-fix-standing.bundle lastfix
    cd lastfix
    git fetch origin '+refs/heads/*:refs/remotes/origin/*'
    uv sync --python 3.12
    (cd apps/web && npm ci)

Then read docs/STATUS.md and carry on from its first open row.
T
rm -rf -- "$tmp"
echo "saved $(git rev-parse --short main) to $dest"
