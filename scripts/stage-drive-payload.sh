#!/bin/bash
# Stage the repo-sourced, non-secret OEMDRV overlay into a directory.
# Usage: stage-drive-payload.sh <repo-root> <dest-dir> [--refresh]
#
# Copies kickstart, site env, edge vault tools, docs, the imageset
# config, the Ansible tree, and version pins. ansible.cfg, hosts.yml,
# group_vars, and host_vars are installed at the ansible root. The
# playbooks copy does not carry them.
# --refresh is the refresh-automation.sh variant: rsync the Ansible
# trees (keeping the pyc excludes). It does not replace ks.cfg or RPMs.
#
# This script does not partition, mount, or touch a block device.
# It does not rsync the RHEL DVD or the builder stage tree (html/,
# imageset tars, image tars). It does not read secrets/, encrypt a
# vault, or copy .edge-secret.verify. It refuses a destination that is
# the repository, inside it, or a directory that contains it.
# grub.cfg and syslinux.cfg stay in assemble-drive.sh, including the
# OEMDRV copies, because those files are also written to the ESP. A
# manifest of this dest will not include those ESP copies.
set -euo pipefail

usage() {
    echo "Usage: stage-drive-payload.sh <repo-root> <dest-dir> [--refresh]" >&2
    exit 2
}

require_file() {
    if [ ! -f "$1" ]; then
        echo "Required source file is missing: $1" >&2
        exit 1
    fi
}

require_dir() {
    if [ ! -d "$1" ]; then
        echo "Required source directory is missing: $1" >&2
        exit 1
    fi
}

if [ $# -lt 2 ] || [ $# -gt 3 ]; then
    usage
fi

root=${1:?repository root}
dest=${2:?destination directory}
refresh=0
if [ $# -eq 3 ]; then
    if [ "$3" != "--refresh" ]; then
        echo "Unknown argument: $3" >&2
        usage
    fi
    refresh=1
fi

if [ -z "$dest" ] || [ "$dest" = "/" ]; then
    echo "Refusing to stage into '${dest:-}'." >&2
    exit 1
fi
if [ ! -d "$root" ]; then
    echo "Repository root is not a directory: $root" >&2
    exit 1
fi
root=$(realpath -- "$root")
dest=$(realpath -m -- "$dest")
if [ "$dest" = "/" ]; then
    echo "Refusing to stage into /." >&2
    exit 1
fi
# rm -rf "$dest/ansible" must not be able to touch the checkout. Refuse
# before any write when dest is the repo, a path inside it, or a parent
# of it.
case "$dest" in
    "$root"|"$root"/*)
        echo "Refusing to stage into $dest. It is the repository or a path inside it." >&2
        exit 1
        ;;
esac
case "$root" in
    "$dest"/*)
        echo "Refusing to stage into $dest. It contains the repository." >&2
        exit 1
        ;;
esac

# Where the site lives (scripts/site-dir.sh). An invalid BTB_SITE_DIR stops
# here, before dest is written.
# shellcheck source=scripts/site-dir.sh
source "$root/scripts/site-dir.sh"
btb_resolve_site_dir "$root"

require_file "$root/scripts/edge_secret.py"
require_file "$root/scripts/site-vault-id.sh"
require_file "$root/scripts/stage-version-pins.sh"
require_file "$root/payload/apply-site.sh"
require_file "$root/scripts/relocate-ocp-config.sh"
require_file "$root/payload/README.md"
require_file "$root/payload/RUN-UI-AND-COLLECTOR.md"
require_file "$root/payload/edge/ocp-install-runner"
require_file "$root/payload/edge/ocp-install-runner.path"
require_file "$root/payload/edge/ocp-install-runner.service"
require_file "$root/payload/edge/ocp-install-runner.sysconfig"
require_file "$root/collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml"
require_file "$root/pins/versions.yml"
require_dir "$root/collections/edge_host/roles"
require_dir "$root/collections/edge_host/playbooks"
require_dir "$root/collections/edge_host/group_vars"
require_dir "$root/collections/edge_host/host_vars"
require_file "$root/collections/edge_host/ansible.cfg"
require_file "$root/collections/edge_host/hosts.yml"
require_file "$root/collections/edge_host/group_vars/all/site.yml"
require_file "$root/collections/edge_host/group_vars/all/edge_vars.yaml"
if [ -e "$root/collections/edge_host/playbooks/group_vars" ] \
    || [ -e "$root/collections/edge_host/playbooks/host_vars" ] \
    || [ -e "$root/collections/edge_host/playbooks/hosts" ]; then
    echo "collections/edge_host/playbooks still has the old inventory layout." >&2
    exit 1
fi

stage_edge_vars_mode() {
    local edge_vars="$dest/ansible/group_vars/all/edge_vars.yaml"
    if [ ! -f "$edge_vars" ]; then
        echo "Baked edge vars are missing: $edge_vars" >&2
        exit 1
    fi
    # Git stores this file as 0644. The media copy stays 0600.
    chmod 0600 "$edge_vars"
}

if [ "$refresh" -eq 0 ]; then
    require_file "$root/payload/ks.cfg"
fi

mkdir -p -- "$dest"

# Shared file installs. Assemble and refresh both write these modes.
stage_common_files() {
    local site_file
    install -m 0755 "$root/scripts/edge_secret.py" "$dest/edge_secret.py"
    install -m 0755 "$root/scripts/site-vault-id.sh" "$dest/site-vault-id.sh"
    site_file=$(bash "$root/scripts/site-env-path.sh" "$root")
    install -m 0644 "$site_file" "$dest/site.env"
    install -m 0755 "$root/payload/apply-site.sh" "$dest/apply-site.sh"
    install -m 0755 "$root/scripts/relocate-ocp-config.sh" "$dest/relocate-ocp-config.sh"
    install -m 0644 "$root/payload/README.md" "$dest/README.md"
    install -m 0644 "$root/payload/RUN-UI-AND-COLLECTOR.md" "$dest/RUN-UI-AND-COLLECTOR.md"
    install -D -m 0644 "$root/collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml" \
        "$dest/imageset/4.20.36/ocp-isc.yaml"
    stage_install_runner
}

# The OpenShift install runner and its units. They are on the media so a
# kickstart that installs them can copy them. Staging them changes nothing
# on the installed host: payload/ks.cfg does not read edge/ yet.
stage_install_runner() {
    install -d -m 0755 "$dest/edge"
    install -m 0750 "$root/payload/edge/ocp-install-runner" "$dest/edge/ocp-install-runner"
    install -m 0644 "$root/payload/edge/ocp-install-runner.path" "$dest/edge/ocp-install-runner.path"
    install -m 0644 "$root/payload/edge/ocp-install-runner.service" "$dest/edge/ocp-install-runner.service"
    install -m 0644 "$root/payload/edge/ocp-install-runner.sysconfig" "$dest/edge/ocp-install-runner.sysconfig"
}

# Site overlay (only when BTB_SITE_DIR is set). The public edge tree is
# copied first, then $BTB_SITE_DIR/edge/* is laid over it file by file, so
# overlay files win and files the overlay does not ship stay as copied.
# $BTB_SITE_DIR/roles/* is copied into ansible/roles. Both are optional.
# $BTB_SITE_DIR/vault/*.yml (vault-encrypted site secrets) is staged into
# ansible/group_vars/all/, where the installed host loads group_vars.
#
# Marker check on the staged group_vars:
#   env     BTB_SITE_DIR is set: fail if btb_site_example_marker remains.
#   legacy  old in-repo site files, no BTB_SITE_DIR: warn loudly, because
#           the legacy files do not carry the cluster keys any more and
#           the example cluster.yml (example MACs, eth0) was staged.
#   example site-example: allowed (site-dir.sh already warns).
MARKER_RE=$"^[[:space:]]*[\"']?btb_site_example_marker[\"']?[[:space:]]*:"

stage_site_vault() {
    local vault_dir="$BTB_SITE_DIR_RESOLVED/vault"
    local vault_file base target first bad=0
    local vault_header="\$ANSIBLE_VAULT;"
    [ -d "$vault_dir" ] || return 0
    local -a vault_files=()
    shopt -s nullglob
    vault_files=("$vault_dir"/*.yml)
    shopt -u nullglob
    [ "${#vault_files[@]}" -gt 0 ] || return 0
    # Check every file before copying any, so a plaintext file never lands.
    for vault_file in "${vault_files[@]}"; do
        if [ ! -f "$vault_file" ]; then
            echo "ERROR: $vault_file is not a regular file. Refusing to stage it." >&2
            bad=1
            continue
        fi
        first=$(head -n 1 -- "$vault_file" 2>/dev/null || true)
        case "$first" in
            "$vault_header"*) ;;
            *)
                echo "ERROR: $vault_file is not Ansible Vault encrypted (the first line must start with \$ANSIBLE_VAULT;)." >&2
                echo "Refusing to stage plaintext site secrets. Encrypt it in place: ansible-vault encrypt \"$vault_file\"" >&2
                bad=1
                ;;
        esac
    done
    if [ "$bad" -ne 0 ]; then
        exit 1
    fi
    mkdir -p "$dest/ansible/group_vars/all"
    for vault_file in "${vault_files[@]}"; do
        base=$(basename -- "$vault_file")
        target="$dest/ansible/group_vars/all/$base"
        if [ -e "$target" ] && ! cmp -s -- "$vault_file" "$target"; then
            echo "ERROR: $vault_file would overwrite a different staged file, $target." >&2
            echo "Rename the vault file so it does not clash with a group_vars file." >&2
            exit 1
        fi
        install -m 0600 "$vault_file" "$target"
    done
}

stage_site_overlay() {
    local overlay="$BTB_SITE_DIR_RESOLVED/edge"
    local marker_hits=""
    if [ "$BTB_SITE_SOURCE" = "env" ]; then
        if [ -d "$overlay" ]; then
            cp -a "$overlay/." "$dest/ansible/"
        fi
        if [ -d "$BTB_SITE_DIR_RESOLVED/roles" ]; then
            mkdir -p "$dest/ansible/roles"
            cp -a "$BTB_SITE_DIR_RESOLVED/roles/." "$dest/ansible/roles/"
        fi
        stage_edge_vars_mode
        stage_site_vault
    fi
    if [ "$BTB_SITE_SOURCE" = "example" ]; then
        return 0
    fi
    if [ -d "$dest/ansible/group_vars" ]; then
        marker_hits=$(grep -rlE "$MARKER_RE" "$dest/ansible/group_vars" || true)
    fi
    [ -n "$marker_hits" ] || return 0
    if [ "$BTB_SITE_SOURCE" = "env" ]; then
        echo "ERROR: BTB_SITE_DIR is set ($BTB_SITE_DIR_RESOLVED), but the staged Ansible tree still carries btb_site_example_marker:" >&2
        printf '  %s\n' "$marker_hits" >&2
        echo "Provide a real $BTB_SITE_DIR_RESOLVED/edge/group_vars/all/cluster.yml without btb_site_example_marker." >&2
        exit 1
    fi
    # legacy
    echo "WARNING: legacy site layout in use (old in-repo site files, BTB_SITE_DIR is not set)," >&2
    echo "WARNING: but the staged group_vars still carry btb_site_example_marker:" >&2
    printf 'WARNING:   %s\n' "$marker_hits" >&2
    echo "WARNING: the staged cluster.yml is the site-example file (example MACs, eth0). The legacy" >&2
    echo "WARNING: files no longer supply the cluster keys. Move them into" >&2
    echo "WARNING: \$BTB_SITE_DIR/edge/group_vars/all/cluster.yml (without the marker) and set BTB_SITE_DIR," >&2
    echo "WARNING: or the edge play will write DHCP reservations with example MACs." >&2
}

if [ "$refresh" -eq 1 ]; then
    # refresh-automation.sh deletes stale automation files and keeps
    # bytecode its excludes already skipped. It does not replace ks.cfg.
    if ! command -v rsync >/dev/null 2>&1; then
        echo "rsync is required to refresh the Ansible trees and was not found." >&2
        exit 1
    fi
    mkdir -p "$dest/ansible"
    rsync -a --delete \
        --exclude '__pycache__/' \
        --exclude '*.pyc' \
        "$root/collections/edge_host/roles/" "$dest/ansible/roles/"
    rsync -a --delete \
        --exclude '__pycache__/' \
        --exclude '*.pyc' \
        "$root/collections/edge_host/playbooks/" "$dest/ansible/playbooks/"
    rsync -a --delete \
        --exclude '__pycache__/' \
        --exclude '*.pyc' \
        "$root/collections/edge_host/group_vars/" "$dest/ansible/group_vars/"
    rsync -a --delete \
        --exclude '__pycache__/' \
        --exclude '*.pyc' \
        "$root/collections/edge_host/host_vars/" "$dest/ansible/host_vars/"
    install -m 0644 "$root/collections/edge_host/ansible.cfg" "$dest/ansible/ansible.cfg"
    install -m 0644 "$root/collections/edge_host/hosts.yml" "$dest/ansible/hosts.yml"
    bash "$root/scripts/stage-version-pins.sh" "$root" "$dest/ansible"
    stage_edge_vars_mode
    stage_common_files
    stage_site_overlay
    exit 0
fi

install -m 0644 "$root/payload/ks.cfg" "$dest/ks.cfg"
stage_common_files

rpm_src="$root/reference/old-edge/ocp-rpms"
if [ -d "$rpm_src" ]; then
    echo "Copying reference RPMs from reference/old-edge/ocp-rpms"
    mkdir -p "$dest/ocp-rpms"
    cp -a "$rpm_src/." "$dest/ocp-rpms/"
else
    echo "reference/old-edge/ocp-rpms is absent. The RPMs are the manual path." >&2
fi
rm -rf "$dest/ansible"
mkdir -p "$dest/ansible"
cp -a "$root/collections/edge_host/roles" "$dest/ansible/roles"
cp -a "$root/collections/edge_host/playbooks" "$dest/ansible/playbooks"
cp -a "$root/collections/edge_host/group_vars" "$dest/ansible/group_vars"
cp -a "$root/collections/edge_host/host_vars" "$dest/ansible/host_vars"
install -m 0644 "$root/collections/edge_host/ansible.cfg" "$dest/ansible/ansible.cfg"
install -m 0644 "$root/collections/edge_host/hosts.yml" "$dest/ansible/hosts.yml"
bash "$root/scripts/stage-version-pins.sh" "$root" "$dest/ansible"
stage_edge_vars_mode
stage_site_overlay
