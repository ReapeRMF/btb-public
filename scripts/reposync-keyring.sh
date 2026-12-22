#!/bin/bash
# Build the private rpm keyring that `dnf reposync --gpgcheck` checks
# packages against, then prove it holds exactly the pinned key.
#
# dnf reposync --gpgcheck (dnf4 and dnf5) checks each package against
# the rpm database under --installroot. It never imports the repo's
# gpgkey= file. Against the host rpmdb, EPEL packages fail with "No
# corresponding key was found." (dnf5) or "Public key ... is not
# installed" (dnf4) unless someone imported the EPEL key into the host
# as root. This keyring is owned by the operator, lives under the cache,
# needs no root, and leaves the host rpmdb alone. It trusts only the
# one pinned key for this repository, so it is stricter than the host
# rpmdb.
#
# The directory is scratch. It holds the keyring and dnf's metadata
# cache for the installroot, never staged packages. It is rebuilt on
# every run so no stale or extra key can stay in it.
#
# Usage: reposync-keyring.sh KEYRING_DIR KEYFILE PIN REPO_ROOT
# KEYRING_DIR must be <something>/reposync-keyring/<repo id>.
set -euo pipefail

keyring=${1:?keyring directory}
keyfile=${2:?key file}
pin=${3:?key pin name}
root=${4:?repository root}

fail() {
    echo "Reposync key preflight failed: $*" >&2
    exit 1
}

# The guard before the rm -rf resolves the path. Text checks alone let
# <...>/reposync-keyring/x/../../../victim/etc2 through, and a symlinked
# reposync-keyring parent could point anywhere. The parent directory is
# checked before anything is created: only missing directories whose
# names contain no "." or ".." part are created, deepest existing
# ancestor first, after that ancestor is resolved with pwd -P. Then the
# parent is resolved with pwd -P and its real basename must be
# reposync-keyring. So a refused path leaves nothing behind. The last
# part must be a plain repository id, and the keyring itself must not be
# a symlink.
not_keyring="$keyring is not a reposync-keyring/<repo id> directory. Refusing to rebuild it."
leaf=${keyring%/}
leaf=${leaf##*/}
case "$leaf" in
    ''|.|..|*/*) fail "$not_keyring" ;;
esac
if [[ ! "$leaf" =~ ^[A-Za-z0-9._-]+$ ]]; then
    fail "$not_keyring"
fi
parent_arg=${keyring%/}
parent_arg=${parent_arg%/*}
[ -n "$parent_arg" ] || parent_arg=/
if [ -L "$parent_arg" ]; then
    fail "$parent_arg is a symlink. $not_keyring"
fi
# Find the deepest existing ancestor without creating anything.
existing=$parent_arg
missing=()
while [ ! -e "$existing" ]; do
    part=${existing%/}
    part=${part##*/}
    case "$part" in
        ''|.|..) fail "$not_keyring" ;;
    esac
    missing=("$part" "${missing[@]}")
    # Walk up one level. A relative path with no "/" left continues from the
    # current directory, not from "/", so "zz/reposync-keyring/x" never plans
    # "mkdir /zz".
    case "$existing" in
        */*)
            next=${existing%/*}
            [ -n "$next" ] || next=/
            ;;
        *) next=. ;;
    esac
    existing=$next
done
[ -d "$existing" ] || fail "$existing is not a directory. $not_keyring"
existing=$(cd -- "$existing" && pwd -P) || fail "could not resolve $existing."
# The directories that would be created, in order. The parent itself must
# be named reposync-keyring.
planned=$existing
for part in "${missing[@]}"; do
    planned="${planned%/}/$part"
done
[ "$(basename -- "$planned")" = reposync-keyring ] || fail "$not_keyring"
for part in "${missing[@]}"; do
    existing="${existing%/}/$part"
    mkdir -- "$existing" || fail "could not create $existing."
done
parent=$(cd -- "$parent_arg" && pwd -P) || fail "could not resolve $parent_arg."
[ "$(basename -- "$parent")" = reposync-keyring ] || fail "$not_keyring"
keyring="$parent/$leaf"
[ ! -L "$keyring" ] || fail "$keyring is a symlink. Refusing to rebuild it."

for tool in rpm rpmkeys gpg python3; do
    command -v "$tool" >/dev/null || fail "$tool is not installed. Install the rpm and gnupg2 packages."
done
[ -s "$keyfile" ] || fail "$keyfile is missing or empty."

if ! fingerprint=$(python3 "$root/scripts/require_pinned_key.py" "$keyfile" "$pin" 2>&1); then
    fail "$keyfile is not the pinned $pin key. $fingerprint"
fi
fingerprint=$(printf '%s' "$fingerprint" | tr '[:upper:]' '[:lower:]')

rm -rf -- "$keyring"
mkdir -p -- "$keyring"
if ! out=$(rpmkeys --root "$keyring" --import "$keyfile" 2>&1); then
    fail "rpmkeys could not import $keyfile into $keyring. $out"
fi

# rpm 4.x names a key gpg-pubkey-<short id>; rpm 6 uses the full
# fingerprint. Accept either form, and only one key.
set +e
keys=$(rpm --root "$keyring" -q gpg-pubkey --qf '%{VERSION}\n' 2>&1)
rc=$?
set -e
[ "$rc" -eq 0 ] || fail "$keyring has no readable key after import. $keys"
keys=$(printf '%s\n' "$keys" | tr '[:upper:]' '[:lower:]' | sed '/^$/d')
count=$(printf '%s\n' "$keys" | wc -l)
count=${count//[[:space:]]/}
[ "$count" -eq 1 ] || fail "$keyring holds $count keys, not just $pin: $keys"
case "$keys" in
    "$fingerprint"|"${fingerprint: -8}") ;;
    *) fail "$keyring holds key $keys, not $pin ($fingerprint)." ;;
esac
echo "Keyring $keyring trusts only $pin $fingerprint"
