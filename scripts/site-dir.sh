#!/bin/bash
# Resolve where the site lives: site.env, the builder inventory, and secrets.
#
# Usage:
#   source scripts/site-dir.sh   then call: btb_resolve_site_dir <repo-root>
#   scripts/site-dir.sh <repo-root> [dir|source|secrets|site-env|inventory]
#
# Order:
#   1. BTB_SITE_DIR, when set. It must be an existing directory.
#   2. Legacy in-repo site files (payload/site.env, real files in secrets/,
#      or inventory/ beside the old inventory/example). They keep winning,
#      and one deprecation warning is printed.
#   3. <repo-root>/site-example, with a loud "example site" warning.
#
# Sets (and exports):
#   BTB_SITE_SOURCE       env | legacy | example
#   BTB_SITE_DIR_RESOLVED the site directory (legacy: the repository root)
#   BTB_SITE_SECRETS_DIR  directory that holds pull-secret.json and friends
#   BTB_SITE_ENV_FILE     the site.env to stage ("" when none exists)
#   BTB_SITE_ENV_KIND     overlay | legacy | example (where site.env came from)
#   BTB_SITE_INVENTORY    default builder inventory ("" for legacy: none)
#
# Warnings go to stderr, once per process tree: BTB_SITE_WARNED is exported
# after the warning, so child scripts do not repeat it.

btb_site_has_legacy() {
    local root=$1 f
    [ -f "$root/payload/site.env" ] && return 0
    [ -f "$root/inventory/hosts.yml" ] && return 0
    # inventory/example and payload/site.env.example are compatibility
    # symlinks into site-example/. Only a real leftover copy counts.
    [ -d "$root/inventory/example" ] && [ ! -L "$root/inventory/example" ] && return 0
    [ -f "$root/payload/site.env.example" ] && [ ! -L "$root/payload/site.env.example" ] && return 0
    if [ -d "$root/secrets" ]; then
        for f in "$root"/secrets/* "$root"/secrets/.[!.]*; do
            [ -e "$f" ] || [ -L "$f" ] || continue
            case "${f##*/}" in
                README.md|*.example) ;;
                *) return 0 ;;
            esac
        done
    fi
    return 1
}

btb_site_warn_once() {
    if [ -n "${BTB_SITE_WARNED:-}" ]; then
        return 0
    fi
    printf '%s\n' "$@" >&2
    export BTB_SITE_WARNED=1
}

btb_resolve_site_dir() {
    local root=${1:?repository root}
    root=$(realpath -- "$root")
    local example="$root/site-example"

    if [ -n "${BTB_SITE_DIR:-}" ]; then
        if [ ! -d "$BTB_SITE_DIR" ]; then
            echo "BTB_SITE_DIR is set to '$BTB_SITE_DIR', which is not an existing directory." >&2
            return 1
        fi
        BTB_SITE_SOURCE="env"
        BTB_SITE_DIR_RESOLVED=$(realpath -- "$BTB_SITE_DIR")
        BTB_SITE_SECRETS_DIR="$BTB_SITE_DIR_RESOLVED/secrets"
        BTB_SITE_INVENTORY="$BTB_SITE_DIR_RESOLVED/inventory/hosts.yml"
        if [ -f "$BTB_SITE_DIR_RESOLVED/site.env" ]; then
            BTB_SITE_ENV_FILE="$BTB_SITE_DIR_RESOLVED/site.env"
            BTB_SITE_ENV_KIND="overlay"
        elif [ -f "$root/payload/site.env" ]; then
            # The overlay has no site.env yet. The legacy file keeps winning.
            BTB_SITE_ENV_FILE="$root/payload/site.env"
            BTB_SITE_ENV_KIND="legacy"
        else
            BTB_SITE_ENV_FILE="$example/site.env"
            BTB_SITE_ENV_KIND=example
        fi
    elif btb_site_has_legacy "$root"; then
        BTB_SITE_SOURCE=legacy
        BTB_SITE_DIR_RESOLVED=$root
        BTB_SITE_SECRETS_DIR="$root/secrets"
        BTB_SITE_INVENTORY=""
        if [ -f "$root/payload/site.env" ]; then
            BTB_SITE_ENV_FILE="$root/payload/site.env"
            BTB_SITE_ENV_KIND="legacy"
        else
            BTB_SITE_ENV_FILE="$example/site.env"
            BTB_SITE_ENV_KIND=example
        fi
        btb_site_warn_once \
            "WARNING: legacy in-repo site files are in use (payload/site.env, secrets/, or inventory/)." \
            "They still win, but they are deprecated. Move them into one site directory and set BTB_SITE_DIR to it."
    else
        BTB_SITE_SOURCE=example
        BTB_SITE_DIR_RESOLVED=$example
        BTB_SITE_SECRETS_DIR="$root/secrets"
        BTB_SITE_INVENTORY="$example/inventory/hosts.yml"
        BTB_SITE_ENV_FILE="$example/site.env"
        BTB_SITE_ENV_KIND=example
    fi

    if [ "$BTB_SITE_SOURCE" = example ] || [ "$BTB_SITE_ENV_KIND" = example ]; then
        btb_site_warn_once \
            "WARNING: example site, not a real site: $example" \
            "The example uses TEST-NET-1 192.0.2.0/24 and VLAN 1. Do not build a real drive from it." \
            "Set BTB_SITE_DIR to your site directory, or keep using the legacy payload/site.env."
    fi
    export BTB_SITE_SOURCE BTB_SITE_DIR_RESOLVED BTB_SITE_SECRETS_DIR
    export BTB_SITE_INVENTORY BTB_SITE_ENV_FILE BTB_SITE_ENV_KIND
}

# Print one resolved value when the script is run, not sourced.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    set -euo pipefail
    btb_resolve_site_dir "${1:?repository root}"
    case "${2:-dir}" in
        dir) printf '%s\n' "$BTB_SITE_DIR_RESOLVED" ;;
        source) printf '%s\n' "$BTB_SITE_SOURCE" ;;
        secrets) printf '%s\n' "$BTB_SITE_SECRETS_DIR" ;;
        site-env) printf '%s\n' "$BTB_SITE_ENV_FILE" ;;
        inventory) printf '%s\n' "$BTB_SITE_INVENTORY" ;;
        *)
            echo "Unknown field: $2 (dir, source, secrets, site-env, inventory)" >&2
            exit 2
            ;;
    esac
fi
