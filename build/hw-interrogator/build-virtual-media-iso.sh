#!/bin/bash
# Wrap the discovery ramdisk in a UEFI virtual-media ISO. An iLO mounts
# this ISO from the host. The kernel command line carries the collector
# URL, and the ramdisk posts its hardware report there.
#
# Secure Boot has to be off on the target. This ISO is not signed.
set -euo pipefail

usage() {
  echo "usage: build-virtual-media-iso.sh --vmlinuz FILE --initrd FILE --collector-url URL --output ISO" >&2
  exit 2
}

vmlinuz=""
initrd=""
url=""
output=""
while [ $# -gt 0 ]; do
  case "$1" in
    --vmlinuz) vmlinuz=${2:-}; shift 2 ;;
    --initrd) initrd=${2:-}; shift 2 ;;
    --collector-url) url=${2:-}; shift 2 ;;
    --output) output=${2:-}; shift 2 ;;
    *) usage ;;
  esac
done

if [ -z "$vmlinuz" ] || [ -z "$initrd" ] || [ -z "$url" ] || [ -z "$output" ]; then
  usage
fi
[ -f "$vmlinuz" ] || { echo "missing kernel: $vmlinuz" >&2; exit 2; }
[ -f "$initrd" ] || { echo "missing initrd: $initrd" >&2; exit 2; }

case "$url" in
  http://*|https://*) ;;
  *) echo "collector URL must start with http:// or https://" >&2; exit 2 ;;
esac
case "$url" in
  *[[:space:]]*|*"'"*)
    echo "collector URL cannot contain spaces or quotes" >&2
    exit 2
    ;;
esac

if command -v grub2-mkimage >/dev/null 2>&1; then
  grub_mkimage=grub2-mkimage
elif command -v grub-mkimage >/dev/null 2>&1; then
  grub_mkimage=grub-mkimage
else
  echo "missing grub2-mkimage or grub-mkimage" >&2
  exit 2
fi
for tool in mkfs.vfat mmd mcopy xorriso; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "missing $tool" >&2
    exit 2
  }
done
moddir=/usr/lib/grub/x86_64-efi
[ -d "$moddir" ] || { echo "missing GRUB EFI modules in $moddir" >&2; exit 2; }

workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT
mkdir -p "$workdir/iso/boot/grub" "$workdir/efi/EFI/BOOT"

cat > "$workdir/grub.cfg" << EOF
set default=0
set timeout=5
search --file --set=root /vmlinuz
menuentry 'Hardware discovery' {
  linux /vmlinuz collector=${url}
  initrd /initrd.img
}
EOF
cp -a "$workdir/grub.cfg" "$workdir/iso/boot/grub/grub.cfg"
cp -a "$workdir/grub.cfg" "$workdir/efi/EFI/BOOT/grub.cfg"
cp -a "$vmlinuz" "$workdir/iso/vmlinuz"
cp -a "$initrd" "$workdir/iso/initrd.img"

"$grub_mkimage" \
  -O x86_64-efi \
  -o "$workdir/efi/EFI/BOOT/BOOTX64.EFI" \
  -p /EFI/BOOT \
  -d "$moddir" \
  part_gpt part_msdos fat iso9660 \
  search search_fs_file search_label \
  configfile normal linux all_video echo test gzio

truncate -s 16M "$workdir/efiboot.img"
mkfs.vfat -n HWDISC "$workdir/efiboot.img" >/dev/null
mmd -i "$workdir/efiboot.img" ::/EFI ::/EFI/BOOT
mcopy -i "$workdir/efiboot.img" "$workdir/efi/EFI/BOOT/BOOTX64.EFI" ::/EFI/BOOT/
mcopy -i "$workdir/efiboot.img" "$workdir/grub.cfg" ::/EFI/BOOT/grub.cfg
cp -a "$workdir/efi/EFI" "$workdir/iso/EFI"
cp -a "$workdir/efiboot.img" "$workdir/iso/efiboot.img"

mkdir -p "$(dirname "$output")"
xorriso -as mkisofs \
  -o "$output" \
  -r -J \
  -V HWDISCOVERY \
  -e efiboot.img \
  -no-emul-boot \
  -append_partition 2 0xef "$workdir/efiboot.img" \
  "$workdir/iso" >/dev/null
echo "wrote $output"
