#!/bin/bash
# Print a stable manifest of a directory, one line per path, for diff -u.
# Usage: oemdrv-manifest.sh <dir> [--output FILE]
#        oemdrv-manifest.sh --diff <dir-a> <dir-b>
#
# Fields, space-separated: mode type size sha256 path
#   file:      mode f size sha256 path
#   directory: mode d -    -      path
#   symlink:   mode l -    -      path -> target  (readlink, not resolved)
# Paths are relative, have no leading ./, and are sorted by path.
# Directories are included so a mode-only directory change shows up.
# Directory modes follow the creating process's umask. uid and gid are
# omitted, so compare trees built the same way. This is not an identity
# for a tree built under a different umask or owner.
#
# Bulk trees are listed with mode, type, and size, and their sha256 is
# "-": html/, images/, repodata/, ocp-rpms/, imageset/*/mirror_*.tar,
# and *.rpm at the dest root. Those trees are large, often absent in
# CI, and are not the repo overlay. Everything the stager copies from
# the repo is hashed.
#
# No network. Does not modify the scanned directory. --diff uses
# temporary files outside that directory and removes them.
set -euo pipefail

usage() {
    echo "Usage: oemdrv-manifest.sh <dir> [--output FILE]" >&2
    echo "       oemdrv-manifest.sh --diff <dir-a> <dir-b>" >&2
    exit 2
}

# Already-known bulk prefixes. Package files at the dest root are rpms.
bulk_path() {
    case "$1" in
        html|html/*|images|images/*|repodata|repodata/*|ocp-rpms|ocp-rpms/*)
            return 0
            ;;
        imageset/*/mirror_*.tar)
            return 0
            ;;
    esac
    case "$1" in
        */*)
            ;;
        *.rpm)
            return 0
            ;;
    esac
    return 1
}

manifest_dir() {
    local dir=$1
    local rel abs kind mode size hash target list error

    if [ ! -d "$dir" ]; then
        echo "Not a directory: $dir" >&2
        return 1
    fi
    dir=$(realpath -- "$dir")
    # A failed find inside a process substitution can still look like an
    # empty tree, and two empty trees diff as identical. Save the list
    # and refuse to print a manifest when the listing fails.
    # Do not install or clear an EXIT trap here. diff_dirs owns the trap
    # for its own temps, and a RETURN trap would also fire on the way back
    # to that caller. stat and sha256sum are checked explicitly because
    # --diff invokes this function in a context where set -e is off.
    list=$(mktemp)
    if ! find "$dir" -mindepth 1 -printf '%P\0' | LC_ALL=C sort -z > "$list"; then
        rm -f "$list"
        echo "Failed to list $dir." >&2
        return 1
    fi
    error=""
    while IFS= read -r -d '' rel; do
        if [ -z "$rel" ]; then
            continue
        fi
        case "$rel" in
            *" "*|*"	"*|*$'\n'*)
                error="Refusing a path that contains whitespace."
                break
                ;;
        esac
        abs=$dir/$rel
        if [ -L "$abs" ]; then
            kind=l
        elif [ -d "$abs" ]; then
            kind=d
        elif [ -f "$abs" ]; then
            kind=f
        else
            error="Unsupported file type: $rel"
            break
        fi
        if ! mode=$(stat -c '%a' -- "$abs"); then
            error="Failed to stat $rel."
            break
        fi
        printf -v mode '%04d' "$mode"
        if [ "$kind" = "f" ]; then
            if ! size=$(stat -c '%s' -- "$abs"); then
                error="Failed to stat $rel."
                break
            fi
            if bulk_path "$rel"; then
                hash=-
            else
                if ! hash=$(sha256sum -- "$abs"); then
                    error="Failed to hash $rel."
                    break
                fi
                hash=${hash%% *}
            fi
            printf '%s %s %s %s %s\n' "$mode" "$kind" "$size" "$hash" "$rel"
        elif [ "$kind" = "l" ]; then
            if ! target=$(readlink -- "$abs"); then
                error="Failed to read link $rel."
                break
            fi
            printf '%s %s %s %s %s -> %s\n' "$mode" "$kind" - - "$rel" "$target"
        else
            printf '%s %s %s %s %s\n' "$mode" "$kind" - - "$rel"
        fi
    done < "$list"
    rm -f "$list"
    if [ -n "$error" ]; then
        echo "$error" >&2
        return 1
    fi
}

diff_dirs() {
    local dir_a=$1
    local dir_b=$2
    local left
    local right
    local status

    left=$(mktemp)
    right=$(mktemp)
    # One EXIT trap for both temps. manifest_dir must not replace or clear
    # it. A RETURN trap would also fire when manifest_dir returns.
    # Expand the paths now so the trap does not depend on this function's
    # locals after it returns.
    # shellcheck disable=SC2064
    trap "rm -f $(printf '%q' "$left") $(printf '%q' "$right")" EXIT
    status=0
    manifest_dir "$dir_a" > "$left" || status=$?
    if [ "$status" -eq 0 ]; then
        manifest_dir "$dir_b" > "$right" || status=$?
    fi
    if [ "$status" -eq 0 ]; then
        diff -u --label "$dir_a" --label "$dir_b" "$left" "$right" || status=$?
    fi
    rm -f "$left" "$right"
    trap - EXIT
    return "$status"
}

if [ $# -lt 1 ]; then
    usage
fi

case "$1" in
    --diff)
        if [ $# -ne 3 ]; then
            usage
        fi
        status=0
        diff_dirs "$2" "$3" || status=$?
        exit "$status"
        ;;
    --output)
        usage
        ;;
esac

dir=$1
output=""
shift
while [ $# -gt 0 ]; do
    case "$1" in
        --output)
            if [ $# -ne 2 ]; then
                usage
            fi
            output=$2
            shift 2
            ;;
        *)
            echo "Unknown argument: $1" >&2
            usage
            ;;
    esac
done

if [ -n "$output" ]; then
    out_real=$(realpath -m -- "$output")
    dir_real=$(realpath -m -- "$dir")
    case "$out_real" in
        "$dir_real"|"$dir_real"/*)
            echo "--output must not be inside the scanned directory." >&2
            exit 1
            ;;
    esac
    manifest_dir "$dir" > "$output"
else
    manifest_dir "$dir"
fi
