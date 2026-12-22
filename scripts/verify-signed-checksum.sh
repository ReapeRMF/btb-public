#!/bin/bash
# Verify a signed checksum published by mirror.openshift.com.
# sha256sum.txt.gpg is a compressed signed message, not a detached signature.
# The signer must be Red Hat release key 2, fingerprint
# 567E 347A D004 4ADE 55BA 8A5F 199E 2F91 FD43 1D51.
# Usage: verify-signed-checksum.sh PUBLIC_KEY SIGNED_FILE PLAIN_FILE
set -euo pipefail
export LC_ALL=C

key=${1:?public key}
signed=${2:?signed checksum}
plain=${3:?plain checksum}
release_key=567E347AD0044ADE55BA8A5F199E2F91FD431D51

if [ ! -s "$key" ] || [ ! -s "$signed" ] || [ ! -s "$plain" ]; then
    echo "checksum signature inputs are missing." >&2
    exit 1
fi

here=$(cd "$(dirname "$0")" && pwd)
python3 "$here/require_pinned_key.py" "$key" redhat-release-2 >/dev/null

home=$(mktemp -d)
trap 'rm -rf "$home"' EXIT
chmod 700 "$home"
verified="$home/verified.txt"

gpg --batch --homedir "$home" --import "$key" >/dev/null 2>&1
status=$(gpg --batch --homedir "$home" --trust-model always \
    --status-fd 1 --output "$verified" --decrypt "$signed" 2>"$home/gpg.err") || {
    cat "$home/gpg.err" >&2
    printf '%s\n' "$status" >&2
    exit 1
}
if ! printf '%s\n' "$status" | grep -Eq "^\\[GNUPG:\\] VALIDSIG ${release_key}( |$)"; then
    echo "checksum signature was not made by Red Hat release key 2." >&2
    printf '%s\n' "$status" >&2
    exit 1
fi
cmp -s "$verified" "$plain"
