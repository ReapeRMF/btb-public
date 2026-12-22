#!/bin/bash
# Run one command as root.
# Uses sudo when passwordless sudo works.
# Otherwise uses one pkexec prompt.
# pkexec keeps a minimal environment, so the disk writer variables
# are passed through env.
set -euo pipefail

if [ "$#" -eq 0 ]; then
    echo "Usage: as-root.sh COMMAND..." >&2
    exit 1
fi

if [ "$(id -u)" -eq 0 ]; then
    exec "$@"
fi

pass=(
    /usr/bin/env
    "RHEL_DVD=${RHEL_DVD:-}"
    "BTB_CONFIRM=${BTB_CONFIRM:-}"
    "BTB_REFUSED_SERIALS=${BTB_REFUSED_SERIALS:-}"
    "BTB_PROGRESS_LOG=${BTB_PROGRESS_LOG:-}"
    # pkexec keeps a minimal environment. Pass the site directory on.
    "BTB_SITE_DIR=${BTB_SITE_DIR:-}"
    # Keep the once-per-run warning guard, so site warnings do not repeat as root.
    "BTB_SITE_WARNED=${BTB_SITE_WARNED:-}"
)

if sudo -n true >/dev/null 2>&1; then
    exec sudo -n "${pass[@]}" "$@"
fi

if command -v pkexec >/dev/null 2>&1; then
    exec pkexec "${pass[@]}" "$@"
fi

echo "Root is required. sudo -n failed and pkexec is not available." >&2
echo "Allow this user passwordless sudo, or install polkit (pkexec), then run the same ./btb command again as yourself." >&2
echo "Do not run ./btb itself with sudo. The play would then leave root-owned files under cache/ that later runs as you cannot replace." >&2
exit 1
