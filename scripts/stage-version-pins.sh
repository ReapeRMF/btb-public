#!/bin/bash
# Copy the checksum pins onto the edge Ansible tree as a regular file.
# pins/versions.yml is the repo copy of the hashes.
# The checkout symlink would dangle after the tree is copied to the drive.
# Usage: stage-version-pins.sh ROOT DEST_ANSIBLE
set -euo pipefail

root=${1:?repository root}
dest=${2:?ansible directory}
src="$root/pins/versions.yml"
if [ ! -s "$src" ]; then
    echo "Missing version pins: $src" >&2
    exit 1
fi
install -D -m 0644 "$src" "$dest/group_vars/all/versions.yml"
if [ -L "$dest/group_vars/all/versions.yml" ]; then
    echo "Version pins at $dest are still a symlink." >&2
    exit 1
fi
# apply-site.sh rewrites group_vars/all/site.yml. Everything the edge
# play loads lives under group_vars/all/. There is no all.yaml sibling
# and no profile.yaml shim.
site="$dest/group_vars/all/site.yml"
if [ -L "$site" ] || [ ! -f "$site" ]; then
    echo "Missing baked group vars: $site" >&2
    exit 1
fi
if [ -e "$dest/group_vars/all.yaml" ] || [ -e "$dest/group_vars/all/profile.yaml" ] \
    || [ -e "$dest/playbooks/group_vars" ] || [ -e "$dest/playbooks/host_vars" ] \
    || [ -e "$dest/playbooks/hosts" ]; then
    echo "Old inventory layout is still present under $dest" >&2
    exit 1
fi
