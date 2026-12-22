#!/bin/bash
# Fail when a tracked file still names the retired vault password file.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

pattern='secrets/vault_'"pass"'|\.vault_'"pass"
fail=0
while IFS= read -r hit; do
    [ -n "$hit" ] || continue
    printf '%s\n' "$hit" >&2
    fail=1
done < <(git grep -n -E "$pattern" -- . || true)

if [ "$fail" -ne 0 ]; then
    echo "The retired vault password file is still named. See secrets/README.md." >&2
    exit 1
fi
echo "no legacy vault password file references"
