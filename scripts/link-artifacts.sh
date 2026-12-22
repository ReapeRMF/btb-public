#!/bin/bash
# Put payload pieces under artifacts/ and leave the USB stage paths in place.
# The kickstart reads html/pub and imageset on the install drive. Those
# stage paths become symlinks. assemble-drive.sh copies the link targets.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
artifacts=$root/artifacts
stage=$root/cache/drive

mkdir -p "$artifacts"/{images,repos,iso,imagesets,secrets,rpms,collections,openshift,semaphore}

relink() {
    local usb_path=$1
    local dest_name=$2
    local src=$stage/$usb_path
    local dest=$artifacts/$dest_name
    local parent
    parent=$(dirname "$src")
    mkdir -p "$parent"
    if [ -L "$src" ]; then
        return 0
    fi
    if [ -d "$src" ]; then
        if [ -d "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null || true)" ]; then
            echo "Both exist, leaving them: $src and $dest" >&2
            exit 1
        fi
        rm -rf "$dest"
        mv "$src" "$dest"
    elif [ ! -d "$dest" ]; then
        mkdir -p "$dest"
    fi
    ln -s "$(realpath --relative-to="$parent" "$dest")" "$src"
}

relink html/pub/images images
relink html/pub/repos repos
relink html/pub/openshift-v4 openshift
relink html/pub/rpms rpms
relink html/pub/semaphoreui semaphore
relink html/pub/ansible/collections collections
relink imageset imagesets

# Secret files live in artifacts/secrets. pull-secret.json is still
# linked. The retired vault password file is not.
#
# The link goes into the site secrets directory: $BTB_SITE_DIR/secrets when
# BTB_SITE_DIR is set, else the legacy <repo>/secrets (scripts/site-dir.sh),
# the same as assemble-drive.sh. Secrets then stay in the overlay and never
# land in the repo's secrets/.
# shellcheck source=scripts/site-dir.sh
source "$root/scripts/site-dir.sh"
btb_resolve_site_dir "$root"
secrets_dir=$BTB_SITE_SECRETS_DIR

for name in pull-secret.json ks.cfg.working ks.cfg.49428 ks.cfg.53479; do
    src=$secrets_dir/$name
    dest=$artifacts/secrets/$name
    if [ -L "$src" ]; then
        continue
    fi
    if [ -e "$src" ]; then
        if [ -e "$dest" ]; then
            echo "Both exist, leaving them: $src and $dest" >&2
            exit 1
        fi
        mv "$src" "$dest"
    fi
    if [ -e "$dest" ] && [ ! -e "$src" ]; then
        mkdir -p "$secrets_dir"
        ln -s "$(realpath --relative-to="$secrets_dir" "$dest")" "$src"
    fi
done
chmod 0700 "$artifacts/secrets"

rhcos=$(find "$artifacts/openshift" -name 'rhcos-*-live-iso*.iso' -print -quit || true)
if [ -n "$rhcos" ]; then
    base=$(basename "$rhcos")
    if [ ! -e "$artifacts/iso/$base" ]; then
        ln -s "$(realpath --relative-to="$artifacts/iso" "$rhcos")" "$artifacts/iso/$base"
    fi
fi
