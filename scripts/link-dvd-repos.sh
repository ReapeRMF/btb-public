#!/bin/bash
# Hardlink the DVD BaseOS and AppStream trees into the kickstart
# repository paths. The destination has to stay on this same mounted
# filesystem. A repository that already has repodata is left as it is.
# This does not partition or wipe.
set -euo pipefail

mnt=${1:?OEMDRV mount}
here=$(cd "$(dirname "$0")" && pwd)

if [ "$(id -u)" -ne 0 ]; then
    echo "link-dvd-repos.sh must run as root." >&2
    exit 1
fi
if [ ! -d "$mnt" ]; then
    echo "Not a directory: $mnt" >&2
    exit 1
fi

case "$mnt" in
    /|/home|/usr|/boot|/boot/efi)
        echo "Refusing to change repositories on $mnt." >&2
        exit 1
        ;;
esac

src=$(findmnt -n -o SOURCE -T "$mnt" 2>/dev/null || true)
if [ -z "$src" ]; then
    echo "Refusing to link repositories. $mnt is not a mount." >&2
    exit 1
fi

kind=$(lsblk -d -no TYPE "$src" | awk 'NF { print; exit }')
if [ "$kind" = "disk" ]; then
    disk=$src
else
    parent=$(lsblk -d -no PKNAME "$src" | awk 'NF { print; exit }')
    if [ -z "$parent" ]; then
        echo "Refusing to link repositories. $src has no whole disk." >&2
        exit 1
    fi
    disk=/dev/$parent
fi
serial=$(lsblk -d -no SERIAL "$disk" | tr -d '[:space:]')
[ -n "$serial" ] || serial=-
bash "$here/system-disk.sh" --check "$disk" "$serial"

mnt_real=$(realpath -m "$mnt")
linked=0

link_tree() {
    local src_name=$1 dest_rel=$2
    local dest_path src_path
    dest_path=$(realpath -m "$mnt_real/$dest_rel")
    src_path=$(realpath -m "$mnt_real/$src_name")
    case "$dest_path" in
        "$mnt_real"/*) ;;
        *)
            echo "Refusing repository path $dest_path." >&2
            exit 1
            ;;
    esac
    case "$src_path" in
        "$mnt_real"/*) ;;
        *)
            echo "Refusing DVD path $src_path." >&2
            exit 1
            ;;
    esac
    if [ -s "$dest_path/repodata/repomd.xml" ]; then
        echo "OK $dest_rel"
        return 0
    fi
    if [ ! -s "$src_path/repodata/repomd.xml" ]; then
        echo "MISSING $src_path/repodata/repomd.xml" >&2
        exit 1
    fi
    rm -rf "$dest_path"
    mkdir -p "$(dirname "$dest_path")"
    cp -al "$src_path" "$dest_path"
    echo "LINKED $src_name -> $dest_rel"
    linked=1
}

link_tree BaseOS html/pub/repos/rhel-9-for-x86_64-baseos-rpms
link_tree AppStream html/pub/repos/rhel-9-for-x86_64-appstream-rpms

if [ "$linked" -eq 1 ]; then
    cat > "$mnt_real/html/pub/repos/DVD-SNAPSHOT.txt" << 'EOF'
BaseOS and AppStream under html/pub/repos are hardlinks of the
RHEL Binary DVD trees on this volume. They are the DVD snapshot,
not a Red Hat CDN sync. This host had no entitlement certificate
in /etc/pki/entitlement when the drive was written.
EOF
fi

test -s "$mnt_real/html/pub/repos/rhel-9-for-x86_64-baseos-rpms/repodata/repomd.xml"
test -s "$mnt_real/html/pub/repos/rhel-9-for-x86_64-appstream-rpms/repodata/repomd.xml"
echo "DVD repositories are on $mnt_real."
