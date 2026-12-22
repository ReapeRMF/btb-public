#!/bin/bash
# Run ansible-playbook with the shared-password vault-id client.
# The client prompts once for this process. The password is not argv.
# Do not exec: the EXIT trap has to remove the cache directory.
set +x
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
cleanup() {
    if [ -n "${vault_dir:-}" ]; then
        if [ -n "${SITE_VAULT_CACHE:-}" ] && [ -f "$SITE_VAULT_CACHE" ]; then
            shred -u "$SITE_VAULT_CACHE" 2>/dev/null || rm -f "$SITE_VAULT_CACHE"
        fi
        rm -rf "$vault_dir"
    fi
}
trap cleanup EXIT

if [ -z "${SITE_VAULT_CACHE:-}" ]; then
    vault_dir=$(mktemp -d)
    chmod 0700 "$vault_dir"
    SITE_VAULT_CACHE="$vault_dir/password"
    export SITE_VAULT_CACHE
fi

set +e
ansible-playbook --vault-id "edge@${root}/scripts/site-vault-id.sh" "$@"
status=$?
set -e
cleanup
vault_dir=""
exit "$status"
