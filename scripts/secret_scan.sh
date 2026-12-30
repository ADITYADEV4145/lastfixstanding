#!/usr/bin/env bash
# Fails when a tracked file or any commit on any branch contains something shaped like a credential.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
pattern='gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-(ant-)?[A-Za-z0-9_-]{24,}|pcsk_[A-Za-z0-9_-]{20,}|fm[12]_[A-Za-z0-9+/=_-]{24,}|FlyV1 [A-Za-z0-9]|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
# Made-up values in tests, each by its exact text.
allow='sk-ant-" \+ "a"|"FlyV1 fm2_" \+ "c3" \* 20|\\bsk-|BEGIN \[A-Z'
found=0
if git grep -nIE "$pattern" -- ':!scripts/secret_scan.sh' | grep -vE "$allow"; then found=1; fi
if git log --all -p --no-color -- ':!scripts/secret_scan.sh' | grep -E '^\+' | grep -E "$pattern" | grep -vE "$allow"; then found=1; fi
if git ls-files | grep -E '(^|/)\.env($|\.)' | grep -v '\.env\.example$'; then found=1; fi
if [ "$found" -ne 0 ]; then echo "possible secret found"; exit 1; fi
echo "secret scan clean: $(git rev-list --all --count) commits"
