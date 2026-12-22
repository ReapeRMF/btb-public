#!/bin/bash
# Disks that hold the running system. Build the Builder must not erase them.
# With --check DEVICE SERIAL, exit 1 when that disk is one of them.
# With no arguments, print one line per system disk: device serial.
# / has to resolve to a whole disk. Anything else stops the caller.
set -euo pipefail

disk_of() {
    local dev=$1 parent slave slave_dir kind guard=0
    dev=${dev%%\[*}
    case "$dev" in
        /dev/*) ;;
        *) return 1 ;;
    esac
    if [ -e "$dev" ]; then
        dev=$(readlink -f "$dev")
    fi
    while [ "$guard" -lt 20 ]; do
        guard=$((guard + 1))
        kind=$(lsblk -d -no TYPE "$dev" 2>/dev/null | awk 'NF { print; exit }')
        if [ "$kind" = "disk" ]; then
            printf '%s\n' "$dev"
            return 0
        fi
        parent=$(lsblk -d -no PKNAME "$dev" 2>/dev/null | awk 'NF { print; exit }')
        if [ -n "$parent" ]; then
            dev=/dev/$parent
            continue
        fi
        slave_dir=/sys/class/block/$(basename "$dev")/slaves
        slave=""
        if [ -d "$slave_dir" ]; then
            slave=$(find "$slave_dir" -mindepth 1 -maxdepth 1 -printf '%f\n' 2>/dev/null | awk 'NF { print; exit }')
        fi
        if [ -n "$slave" ]; then
            dev=/dev/$slave
            continue
        fi
        break
    done
    return 1
}

declare -A seen=()
found_root=0
disks=()
serials=()
for path in / /boot /boot/efi /usr /home; do
    [ -e "$path" ] || continue
    src=$(findmnt -nro SOURCE -T "$path" 2>/dev/null || true)
    [ -n "$src" ] || continue
    disk=$(disk_of "$src" || true)
    [ -n "$disk" ] || continue
    if [ -n "${seen[$disk]:-}" ]; then
        if [ "$path" = / ]; then
            found_root=1
        fi
        continue
    fi
    seen[$disk]=1
    serial=$(lsblk -d -no SERIAL "$disk" 2>/dev/null | tr -d '[:space:]')
    [ -n "$serial" ] || serial=-
    disks+=("$disk")
    serials+=("$serial")
    if [ "$path" = / ]; then
        found_root=1
    fi
done

if [ "$found_root" -ne 1 ]; then
    echo "Refusing to erase a disk. The disk that holds / could not be identified." >&2
    exit 1
fi

if [ "${1:-}" = "--check" ]; then
    device=${2:?device}
    serial=${3:?serial}
    device_disk=$(disk_of "$device" || true)
    [ -n "$device_disk" ] || device_disk=$device
    i=0
    while [ "$i" -lt "${#disks[@]}" ]; do
        if [ "$device_disk" = "${disks[$i]}" ] || [ "$device" = "${disks[$i]}" ] || { [ "$serial" != "-" ] && [ "${serials[$i]}" != "-" ] && [ "$serial" = "${serials[$i]}" ]; }; then
            echo "Refusing to erase $device serial $serial." >&2
            echo "That disk holds the running system (${disks[$i]} ${serials[$i]})." >&2
            exit 1
        fi
        i=$((i + 1))
    done
    exit 0
fi

i=0
while [ "$i" -lt "${#disks[@]}" ]; do
    printf '%s %s\n' "${disks[$i]}" "${serials[$i]}"
    i=$((i + 1))
done
