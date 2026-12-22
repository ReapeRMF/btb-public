#!/bin/bash
# Optional configurator RPM. Extract it under the sysimage and move every
# child of the unpacked tree up to /var/ocp-config/. No RPM is success.
# More than one RPM, an unreadable RPM, or more than one unpacked tree
# is a failure.
# Usage: relocate-ocp-config.sh <media-root> <sysimage-root>
# A status line is written to stdout. Errors go to stderr.
set -euo pipefail

usage() {
    echo "Usage: relocate-ocp-config.sh <media-root> <sysimage-root>" >&2
    exit 2
}

relocate_ocp_config_tree() {
    local cfg_root=$1
    if [ -z "$cfg_root" ] || [ "$cfg_root" = "/" ]; then
        echo "ERROR: refusing to relocate into an empty root." >&2
        return 1
    fi
    local dev="${cfg_root:?}/ocp/dev"
    local tree name child
    local -a trees=() children=()
    if [ ! -d "$dev" ]; then
        return 0
    fi
    shopt -s nullglob
    trees=("$dev"/*)
    shopt -u nullglob
    if [ "${#trees[@]}" -gt 1 ]; then
        rm -rf "${cfg_root:?}/ocp"
        echo "ERROR: the configurator RPM unpacked more than one profile tree." >&2
        return 1
    fi
    if [ "${#trees[@]}" -eq 1 ] && [ -d "${trees[0]}" ]; then
        tree=${trees[0]}
        shopt -s nullglob dotglob
        children=("$tree"/*)
        shopt -u dotglob
        shopt -u nullglob
        for child in "${children[@]}"; do
            name=$(basename "$child")
            case "$name" in
                .|..) continue ;;
                ocp)
                    echo "ERROR: the configurator tree contains a path named ocp." >&2
                    return 1
                    ;;
            esac
            rm -rf "${cfg_root:?}/${name:?}"
            mv "$child" "${cfg_root:?}/${name:?}"
        done
    fi
    rm -rf "${cfg_root:?}/ocp"
}

install_configurator_fallback() {
    local src=$1
    local sysimage=$2
    local rpm
    local -a cfg_rpm=()
    shopt -s nullglob
    cfg_rpm=("$src"/ocp-rpms/ocp-configurator*.rpm)
    shopt -u nullglob
    if [ "${#cfg_rpm[@]}" -eq 0 ]; then
        printf '%s\n' "No configurator RPM on the install media. Using baked group_vars."
        return 0
    fi
    if [ "${#cfg_rpm[@]}" -ne 1 ]; then
        echo "ERROR: the install media has more than one configurator RPM." >&2
        return 1
    fi
    rpm=${cfg_rpm[0]}
    if [ ! -f "$rpm" ] || [ ! -r "$rpm" ] || [ ! -s "$rpm" ]; then
        echo "ERROR: the configurator RPM is present but unreadable." >&2
        return 1
    fi
    printf '%s\n' "Extracting the configurator fallback."
    if ! rpm2cpio "$rpm" | (cd "$sysimage" && cpio -idm --quiet); then
        echo "ERROR: the configurator RPM is present but unreadable." >&2
        return 1
    fi
    relocate_ocp_config_tree "$sysimage/var/ocp-config"
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    if [ "$#" -ne 2 ]; then
        usage
    fi
    install_configurator_fallback "$1" "$2"
fi
