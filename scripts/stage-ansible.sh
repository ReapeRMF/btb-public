#!/bin/bash
# Copy the Ansible tree onto the drive stage. This copy is not the
# drive payload and it is not packed into an RPM.
# The RHEL 9.7 PXE kernel and initrd are not part of this installer.
set -euo pipefail

src=${1:?ansible source tree}
dest=${2:?destination directory}

if [ ! -d "$src/roles" ] || [ ! -d "$src/container" ]; then
    echo "Not the Ansible tree: $src" >&2
    exit 1
fi

mkdir -p "$dest"
rsync -a --delete \
    --exclude 'rhel-97-vmlinuz' \
    --exclude 'rhel-97-initrd.img' \
    --exclude '.git/' \
    "$src/" "$dest/"
echo "Staged Ansible tree at $dest"
