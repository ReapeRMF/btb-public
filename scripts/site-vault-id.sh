#!/bin/bash
# Ansible vault-id client. The password is read from an inherited fd, a
# 0600 file, or a prompt on /dev/tty. It is never read from argv or from
# an environment variable. The prompt has no timeout.
set +x
set -euo pipefail

while [ $# -gt 0 ]; do
    case "$1" in
        --vault-id)
            shift
            [ $# -gt 0 ] && shift
            ;;
        *)
            shift
            ;;
    esac
done

emit_password() {
    python3 -c 'import sys; data = sys.stdin.read().split("\n", 1)[0]; sys.stdout.write(data + "\n")' <<EOF
$password
EOF
}

if [ -n "${SITE_VAULT_FD:-}" ]; then
    IFS= read -r password <&"$SITE_VAULT_FD"
    emit_password
    exit 0
fi

if [ -n "${SITE_VAULT_PASS_FILE:-}" ] && [ -s "${SITE_VAULT_PASS_FILE}" ]; then
    cat -- "${SITE_VAULT_PASS_FILE}"
    exit 0
fi

if [ -s /run/site-vault.pass ]; then
    cat /run/site-vault.pass
    exit 0
fi

if [ -s /root/.edge-secret ]; then
    cat /root/.edge-secret
    exit 0
fi

# The parent (./btb or ansible-shared-vault.sh) owns this path and deletes
# the directory. This script does not create /tmp/site-vault.<pid>.
if [ -n "${SITE_VAULT_CACHE:-}" ] && [ -s "${SITE_VAULT_CACHE}" ]; then
    cat -- "${SITE_VAULT_CACHE}"
    exit 0
fi

if [ ! -r /dev/tty ]; then
    echo "No shared password. Re-run on a terminal so the vault-id script can prompt once." >&2
    echo "The prompt has no timeout." >&2
    exit 1
fi

read -rs -p "Shared password: " password </dev/tty
printf '\n' >&2
if [ -n "${SITE_VAULT_CACHE:-}" ]; then
    umask 077
    cache_dir=$(dirname "$SITE_VAULT_CACHE")
    mkdir -p "$cache_dir"
    chmod 0700 "$cache_dir"
    emit_password > "$SITE_VAULT_CACHE"
    chmod 0600 "$SITE_VAULT_CACHE"
    cat -- "$SITE_VAULT_CACHE"
    exit 0
fi
emit_password
