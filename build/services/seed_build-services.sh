#!/bin/bash
# Build the BIND, DHCP, and TFTP images.
#   build/services/seed_build-services.sh
#   build/services/seed_build-services.sh --output /path/to/container_images
# Each image is separate. This does not start them.
#
# These images declare no USER and no VOLUME. The roles own the host
# directories and start the containers with --security-opt label=disable.
#   bind  uid 25 named   /var/named/chroot/{etc,var/named,var/log/named}
#                       etc is read-only, zones and logs are read-write
#                       /usr/share/extra_roles/dns/10-stig.conf is CM-6 V-257949
#                       (NetworkManager dns=none). The dns role copies it out.
#   dhcp  root           /etc/dhcp read-only, /var/lib/dhcpd read-write
#   tftp  root           /var/lib/tftpboot read-only
# Quay, PostgreSQL, and Valkey are vendor images. The host roles record
# their directories and start those containers. They do not build them.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
output=

while [ $# -gt 0 ]; do
    case "$1" in
        --output) output=${2:-}; shift 2 ;;
        *) echo "usage: $0 [--output DIR]" >&2; exit 1 ;;
    esac
done

if ! command -v podman >/dev/null 2>&1; then
    echo "podman is not installed" >&2
    exit 1
fi

build_one() {
    local name=$1
    local image=$2
    echo "Building ${image}"
    podman build \
        -f "${here}/${name}/Containerfile" \
        -t "$image" \
        "${here}/${name}"
}

build_one bind localhost/bind:latest
build_one dhcp localhost/dhcp:latest
build_one tftp localhost/tftp:latest

if [ -n "$output" ]; then
    mkdir -p "$output"
    echo "Saving ${output}/bind-latest.tar"
    podman save --output "${output}/bind-latest.tar" localhost/bind:latest
    echo "Saving ${output}/dhcp-latest.tar"
    podman save --output "${output}/dhcp-latest.tar" localhost/dhcp:latest
    echo "Saving ${output}/tftp-latest.tar"
    podman save --output "${output}/tftp-latest.tar" localhost/tftp:latest
fi

echo "Created localhost/bind:latest localhost/dhcp:latest localhost/tftp:latest"
echo "The dns, isc_dhcpd, and tftp roles start them after the images are loaded."
