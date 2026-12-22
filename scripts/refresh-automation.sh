#!/bin/bash
# Copy the automation source onto an existing OEMDRV volume.
# The disk already has its partitions, bootloader, kickstart, and archives.
# This script does not partition, mount the ESP, write ks.cfg, or copy
# tar, iso, or rpm files.
set -euo pipefail

device=${1:?device}
root=${2:?repository root}
ui_src=${3:?airgap-ui source}

progress() {
    printf '%s\n' "$*"
    if [ -n "${BTB_PROGRESS_LOG:-}" ]; then
        printf '%s\n' "$*" >> "$BTB_PROGRESS_LOG" 2>/dev/null || true
    fi
}
if [ -n "${BTB_PROGRESS_LOG:-}" ]; then
    mkdir -p "$(dirname "$BTB_PROGRESS_LOG")" 2>/dev/null || true
    : > "$BTB_PROGRESS_LOG" 2>/dev/null || true
fi

if [ "$(id -u)" -ne 0 ]; then
    echo "refresh-automation.sh must run as root." >&2
    exit 1
fi
if [ -z "${BTB_MOUNT_NS:-}" ]; then
    export BTB_MOUNT_NS=1
    exec unshare --mount --propagation private -- /bin/bash "$0" "$@"
fi
if [ ! -b "$device" ]; then
    echo "Not a block device: $device" >&2
    exit 1
fi

kind=$(lsblk -d -no TYPE "$device" | awk 'NF { print; exit }')
if [ "$kind" != "disk" ]; then
    echo "Refusing to write $device. It is a ${kind:-unknown}, not a whole disk." >&2
    exit 1
fi
serial=$(lsblk -d -no SERIAL "$device" | tr -d '[:space:]')
[ -n "$serial" ] || serial=-
for refused in ${BTB_REFUSED_SERIALS:-}; do
    if [ "$serial" = "$refused" ]; then
        echo "Refusing to write $device serial $serial." >&2
        exit 1
    fi
done
bash "$root/scripts/system-disk.sh" --check "$device" "$serial"

if [ ! -d "$root/collections/edge_host/roles" ] || [ ! -d "$root/collections/edge_host/playbooks" ]; then
    echo "collections/edge_host is absent. The drive automation comes from that tree." >&2
    exit 1
fi
if [ ! -s "$ui_src/airgap-deploy-bundle.sh" ]; then
    echo "UI deploy script is missing: $ui_src/airgap-deploy-bundle.sh" >&2
    exit 1
fi

mapfile -t parts < <(lsblk -ln -o PATH,LABEL,FSTYPE,START "$device")
esp=""
oem=""
for line in "${parts[@]}"; do
    read -r path label fstype start _ <<< "$line"
    if [ "${label:-}" = "ESP" ] && [ "${fstype:-}" = "vfat" ] && [ "${start:-}" = "2048" ]; then
        esp=$path
    fi
    if [ "${label:-}" = "OEMDRV" ] && [ "${fstype:-}" = "ext4" ] && [ "${start:-}" = "2099200" ]; then
        oem=$path
    fi
done
if [ -z "$esp" ] || [ -z "$oem" ]; then
    echo "Refusing to write $device serial $serial." >&2
    echo "OEMDRV is not an existing ESP at sector 2048 plus OEMDRV at sector 2099200." >&2
    exit 1
fi
if findmnt -S "$esp" >/dev/null 2>&1; then
    echo "Refusing to write while the ESP is mounted." >&2
    exit 1
fi
if findmnt -S "$oem" >/dev/null 2>&1; then
    echo "OEMDRV is already mounted. Unmount it, then run the refresh again." >&2
    exit 1
fi

mnt=$(mktemp -d)
trap 'umount "$mnt" 2>/dev/null || true; rmdir "$mnt" 2>/dev/null || true' EXIT
mount -o rw "$oem" "$mnt"

need=(
    "$mnt/ks.cfg"
    "$mnt/isolinux/isolinux.cfg"
    "$mnt/EFI/BOOT/grub.cfg"
    "$mnt/images/install.img"
    "$mnt/ansible"
    "$mnt/html/pub/images/ui"
    "$mnt/html/pub/images/hw-interrogator"
)
for path in "${need[@]}"; do
    if [ ! -e "$path" ]; then
        echo "Refusing to write. $path is not on this volume." >&2
        exit 1
    fi
done

stamp_of() {
    stat -c '%d %i %s %Y %n' "$1"
}
stamps=$(mktemp)
{
    stamp_of "$mnt/ks.cfg"
    stamp_of "$mnt/isolinux/isolinux.cfg"
    stamp_of "$mnt/EFI/BOOT/grub.cfg"
    stamp_of "$mnt/images/install.img"
    if [ -f "$mnt/html/pub/images/ui/ocp-metal-ui-engine-bundle.tar" ]; then
        stamp_of "$mnt/html/pub/images/ui/ocp-metal-ui-engine-bundle.tar"
    fi
    if [ -f "$mnt/html/pub/images/hw-interrogator/hw-interrogator-image.tar" ]; then
        stamp_of "$mnt/html/pub/images/hw-interrogator/hw-interrogator-image.tar"
    fi
    sha256sum "$mnt/ks.cfg"
} > "$stamps"

progress "Refreshing automation on $device serial $serial"
bash "$root/scripts/stage-drive-payload.sh" "$root" "$mnt" --refresh
# html/ scripts need the image tree already on the volume.
install -m 0755 "$ui_src/airgap-deploy-bundle.sh" \
    "$mnt/html/pub/images/ui/airgap-deploy-bundle.sh"
install -m 0755 \
    "$root/collections/edge_host/roles/hw_collector/files/run-hw-interrogator.sh" \
    "$mnt/html/pub/images/hw-interrogator/run-hw-interrogator.sh"
install -m 0755 \
    "$root/collections/edge_host/roles/hw_collector/files/publish-hw-interrogator-iso.sh" \
    "$mnt/html/pub/images/hw-interrogator/publish-hw-interrogator-iso.sh"

sync
after=$(mktemp)
{
    stamp_of "$mnt/ks.cfg"
    stamp_of "$mnt/isolinux/isolinux.cfg"
    stamp_of "$mnt/EFI/BOOT/grub.cfg"
    stamp_of "$mnt/images/install.img"
    if [ -f "$mnt/html/pub/images/ui/ocp-metal-ui-engine-bundle.tar" ]; then
        stamp_of "$mnt/html/pub/images/ui/ocp-metal-ui-engine-bundle.tar"
    fi
    if [ -f "$mnt/html/pub/images/hw-interrogator/hw-interrogator-image.tar" ]; then
        stamp_of "$mnt/html/pub/images/hw-interrogator/hw-interrogator-image.tar"
    fi
    sha256sum "$mnt/ks.cfg"
} > "$after"
if ! cmp -s "$stamps" "$after"; then
    echo "Kickstart, boot files, or an archive changed. The refresh is wrong." >&2
    diff -u "$stamps" "$after" >&2 || true
    exit 1
fi
rm -f "$stamps" "$after"
if findmnt -S "$esp" >/dev/null 2>&1; then
    echo "The ESP became mounted." >&2
    exit 1
fi

progress "Unmounting $device"
bash "$root/scripts/release-mount.sh" "$mnt"
rmdir "$mnt" 2>/dev/null || true
trap - EXIT
progress "Automation on $serial matches the builder. Partitions, boot, kickstart, and archives were left in place."
