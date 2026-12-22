#!/bin/bash
# Link the DVD repositories on an OEMDRV that is already mounted,
# then unmount it. This does not partition or wipe.
set -euo pipefail

mnt=${1:?OEMDRV mount}
here=$(cd "$(dirname "$0")" && pwd)

if [ "$(id -u)" -ne 0 ]; then
    echo "finish-dvd-repos.sh must run as root." >&2
    exit 1
fi

src=$(findmnt -n -o SOURCE -T "$mnt" 2>/dev/null || true)
if [ -z "$src" ]; then
    echo "Refusing to finish. $mnt is not a mount." >&2
    exit 1
fi
label=$(lsblk -d -no LABEL "$src" | sed 's/[[:space:]]*$//')
if [ "$label" != "OEMDRV" ]; then
    echo "Refusing to finish. $src label is ${label:-empty}, not OEMDRV." >&2
    exit 1
fi

echo "Linking DVD repositories on $src"
bash "$here/link-dvd-repos.sh" "$mnt"
bash "$here/release-mount.sh" "$mnt"
if findmnt -T "$mnt" >/dev/null 2>&1; then
    echo "Could not unmount $mnt." >&2
    exit 1
fi
echo "DVD repositories are linked and $src is unmounted."
