#!/bin/bash
# Verify every RPM in a reposync stage.
# A repository is accepted only when .btb-reposync-ok says packages=N
# and that N matches the current RPM count and is not zero.
# Usage: check-staged-repos.sh STAGE ROOT
set -euo pipefail

stage=${1:?stage}
root=${2:?repository root}
repos="$stage/html/pub/repos"
if [ ! -d "$repos" ]; then
    echo "No staged yum repositories to check."
    exit 0
fi

need_keys=0
while IFS= read -r repo; do
    [ -n "$repo" ] || continue
    if [ ! -s "$repo/.btb-reposync-ok" ]; then
        leftover=$(find "$repo" -type f -name '*.rpm' -print -quit)
        if [ -n "$leftover" ]; then
            echo "Refusing ${repo}. reposync did not record a clean sync." >&2
            exit 1
        fi
        continue
    fi
    marker=$(tr -d '\r' < "$repo/.btb-reposync-ok")
    marker=${marker%$'\n'}
    if [[ ! "$marker" =~ ^packages=([0-9]+)$ ]]; then
        echo "Refusing ${repo}. .btb-reposync-ok has no packages=N count." >&2
        exit 1
    fi
    expected=${BASH_REMATCH[1]}
    actual=$(find "$repo" -type f -name '*.rpm' -print | wc -l)
    actual=${actual//[[:space:]]/}
    if [ "$expected" -eq 0 ] || [ "$actual" -ne "$expected" ]; then
        echo "Refusing ${repo}. marker packages=${expected}, staged rpms=${actual}." >&2
        exit 1
    fi
    need_keys=1
done < <(find "$repos" -mindepth 1 -maxdepth 1 -type d -print | sort)

if [ "$need_keys" -eq 0 ]; then
    echo "No synced RPM repositories are on the stage."
    exit 0
fi
if ! command -v rpm >/dev/null || ! command -v rpmkeys >/dev/null; then
    echo "rpm and rpmkeys are required to check the staged repositories." >&2
    exit 1
fi
if ! command -v gpg >/dev/null; then
    echo "gpg is required to check the staged repository signing keys." >&2
    exit 1
fi

python3 "$root/scripts/require_pinned_key.py" \
    "$root/collections/drive_builder/roles/btb/files/keys/redhat-release-2.asc" \
    redhat-release-2 >/dev/null
python3 "$root/scripts/require_pinned_key.py" \
    "$root/collections/drive_builder/roles/btb/files/keys/RPM-GPG-KEY-EPEL-9" \
    epel-9 >/dev/null

rpmdb=$(mktemp -d)
trap 'rm -rf "$rpmdb"' EXIT
rpm --dbpath "$rpmdb" --import "$root/collections/drive_builder/roles/btb/files/keys/redhat-release-2.asc"
rpm --dbpath "$rpmdb" --import "$root/collections/drive_builder/roles/btb/files/keys/RPM-GPG-KEY-EPEL-9"

found=0
while IFS= read -r repo; do
    [ -n "$repo" ] || continue
    [ -s "$repo/.btb-reposync-ok" ] || continue
    while IFS= read -r rpm; do
        [ -n "$rpm" ] || continue
        found=1
        set +e
        sig=$(rpmkeys --dbpath "$rpmdb" --checksig "$rpm" 2>&1)
        rc=$?
        set -e
        if [ "$rc" -ne 0 ] || ! printf '%s\n' "$sig" | bash "$root/scripts/rpm_signature_ok.sh"; then
            echo "RPM signature check failed: ${rpm}" >&2
            printf '%s\n' "$sig" >&2
            exit 1
        fi
    done < <(find "$repo" -type f -name '*.rpm' -print | sort)
done < <(find "$repos" -mindepth 1 -maxdepth 1 -type d -print | sort)

if [ "$found" -eq 0 ]; then
    echo "No synced RPM repositories are on the stage." >&2
    exit 1
fi
echo "Staged RPM signatures match the vendored keys."
