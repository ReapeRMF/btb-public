#!/bin/bash
# Read rpmkeys --checksig lines on stdin.
# Exit 0 only when every line's status field, the text after the final
# ": ", is exactly "digests signatures OK". A path that contains that
# phrase does not count.
set -euo pipefail

found=0
while IFS= read -r line || [ -n "$line" ]; do
    [ -n "$line" ] || continue
    found=1
    case "$line" in
        *": "*) ;;
        *) exit 1 ;;
    esac
    status=${line##*: }
    if [ "$status" != "digests signatures OK" ]; then
        exit 1
    fi
done
[ "$found" -eq 1 ]
