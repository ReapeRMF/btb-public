#!/bin/bash
# Unmount one mount point. A process can hold a new volume open for
# a short time after the copy finishes, so this waits and names the
# holder. It does not unmount the running system.
set -euo pipefail

mp=${1:?mount point}

case "$mp" in
    /|/home|/usr|/boot|/boot/efi)
        echo "Refusing to unmount $mp." >&2
        exit 1
        ;;
esac

if ! mountpoint -q "$mp" 2>/dev/null; then
    exit 0
fi

# Wait until no process has the volume open, then unmount once.
# Calling umount early only prints "target is busy".
for _ in $(seq 1 30); do
    if ! fuser -s -m "$mp" 2>/dev/null; then
        if umount "$mp" 2>/dev/null; then
            exit 0
        fi
    fi
    sleep 1
done

echo "Could not unmount $mp." >&2
fuser -vm "$mp" >&2 || true
exit 1
