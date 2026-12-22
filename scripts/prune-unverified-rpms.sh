#!/bin/bash
# Remove only the staged RPMs that fail their signature or digest
# check, so the next dnf reposync downloads just those again. Packages
# that pass stay, so an interrupted sync resumes instead of starting
# over. Each removal is printed as "Removed <path>: <rpmkeys status>"
# and appended, with the time, to AUDIT_LOG.
#
# KEYRING_DIR is the keyring reposync-keyring.sh built, so this trusts
# the same single pinned key as dnf reposync --gpgcheck.
# Usage: prune-unverified-rpms.sh REPO_DIR KEYRING_DIR AUDIT_LOG REPO_ROOT
set -euo pipefail

repo=${1:?repository directory}
keyring=${2:?keyring directory}
audit=${3:?audit log}
root=${4:?repository root}

if [ ! -d "$repo" ]; then
    echo "Kept 0 staged RPMs, removed 0."
    exit 0
fi
command -v rpmkeys >/dev/null || { echo "rpmkeys is required to check staged RPMs." >&2; exit 1; }

kept=0
removed=0
while IFS= read -r -d '' rpm; do
    set +e
    sig=$(rpmkeys --root "$keyring" --checksig "$rpm" 2>&1)
    rc=$?
    set -e
    if [ "$rc" -eq 0 ] && printf '%s\n' "$sig" | bash "$root/scripts/rpm_signature_ok.sh"; then
        kept=$((kept + 1))
        continue
    fi
    status=$(printf '%s' "$sig" | tr '\n' ' ')
    rm -f -- "$rpm"
    removed=$((removed + 1))
    echo "Removed ${rpm}: ${status}"
    mkdir -p -- "$(dirname -- "$audit")"
    printf '%s Removed %s: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$rpm" "$status" >> "$audit"
done < <(find "$repo" -type f -name '*.rpm' -print0 | sort -z)

echo "Kept ${kept} staged RPMs, removed ${removed}."
