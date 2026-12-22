#!/bin/bash
# Make a cached DVD read-only and require its sha256 to match.
# Usage: verify-cache-iso.sh ISO EXPECTED_SHA256
set -euo pipefail

iso=${1:?iso}
expected=${2:?sha256}
if [ ! -s "$iso" ] && [ ! -b "$iso" ]; then
    echo "Cached DVD ${iso} is missing." >&2
    exit 1
fi
# A loop device is already read-only. chmod would change the device node.
if [ ! -b "$iso" ]; then
    chmod 0444 "$iso"
fi
got=$(python3 - "$iso" << 'PY'
import hashlib
import sys

digest = hashlib.sha256()
with open(sys.argv[1], "rb") as handle:
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
print(digest.hexdigest())
PY
)
if [ "$got" != "$expected" ]; then
    echo "Cached DVD ${iso} sha256 is ${got}, expected ${expected}." >&2
    exit 1
fi
echo "$got"
