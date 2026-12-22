#!/bin/bash
# Fail when a file under the stage secrets directory is not an Ansible vault.
# Plaintext and stamp files must not ride along to the drive.
set -euo pipefail

stage=${1:?stage directory}
mark="\$ANSIBLE_VAULT;"
dir="$stage/secrets"
[ -d "$dir" ] || exit 0

found=0
while IFS= read -r -d '' file; do
    if ! grep -q -F "$mark" "$file"; then
        echo "Refusing to assemble. $file is not an Ansible vault." >&2
        found=1
    fi
done < <(find "$dir" -type f -print0)

[ "$found" -eq 0 ]
