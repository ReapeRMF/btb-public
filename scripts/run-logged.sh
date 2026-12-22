#!/bin/bash
# Run a long command and copy its output to a log the operator can tail.
# Usage: run-logged.sh LOG [--private] -- COMMAND [ARG...]
# The output still goes to stdout, so the play shows it when the task
# ends. --private makes the log mode 0600 (for a build script this repo
# does not own). The exit status is the command's.
set -uo pipefail

log=${1:?usage: run-logged.sh LOG [--private] -- COMMAND...}
shift
private=0
if [ "${1:-}" = "--private" ]; then
    private=1
    shift
fi
if [ "${1:-}" != "--" ]; then
    echo "usage: run-logged.sh LOG [--private] -- COMMAND..." >&2
    exit 2
fi
shift
if [ "$#" -eq 0 ]; then
    echo "usage: run-logged.sh LOG [--private] -- COMMAND..." >&2
    exit 2
fi
mkdir -p "$(dirname "$log")"
if [ "$private" -eq 1 ]; then
    (umask 077 && touch "$log")
    chmod 0600 "$log"
else
    touch "$log"
fi
# Append, so retries of the same task stay in one log.
printf '== %s %s\n' "$(date '+%Y-%m-%d %H:%M:%S %z')" "$1" >> "$log"
"$@" 2>&1 | tee -a "$log"
status=${PIPESTATUS[0]}
printf '== exit %s\n' "$status" >> "$log"
exit "$status"
