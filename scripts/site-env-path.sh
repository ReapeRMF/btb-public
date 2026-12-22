#!/bin/bash
# Print the site file assemble and refresh should copy.
# scripts/site-dir.sh decides where the site lives:
#   $BTB_SITE_DIR/site.env when BTB_SITE_DIR is set and has one,
#   else the legacy payload/site.env when it exists (it keeps winning),
#   else site-example/site.env, with a loud warning on stderr.
set -euo pipefail

root=${1:?repository root}
root=$(realpath -- "$root")
# shellcheck source=scripts/site-dir.sh
source "$root/scripts/site-dir.sh"
btb_resolve_site_dir "$root"

if [ "$BTB_SITE_ENV_KIND" != example ]; then
    printf '%s\n' "$BTB_SITE_ENV_FILE"
    exit 0
fi
if [ ! -f "$BTB_SITE_ENV_FILE" ]; then
    echo "site-example/site.env is missing." >&2
    exit 1
fi
if [ "$BTB_SITE_SOURCE" != example ]; then
    # The site was chosen (overlay or legacy files), but it has no site.env.
    cat >&2 <<WARN
WARNING: no site.env in the selected site.
Using site-example/site.env ($BTB_SITE_ENV_FILE).
The example is 192.0.2.10/24, gateway and nameserver in 192.0.2.0/24, VLAN 1, name edge.example.internal.
This is a documentation network (TEST-NET-1), not a site.
WARN
fi
printf '%s\n' "$BTB_SITE_ENV_FILE"
