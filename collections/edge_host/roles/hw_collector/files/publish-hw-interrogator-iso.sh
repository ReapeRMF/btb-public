#!/bin/bash
# Publish the virtual-media ISO before the collector listens.
# Runs as root from the hw-interrogator unit.
set -euo pipefail

ROOT=/var/lib/hw-interrogator
TAR="${ROOT}/hw-interrogator-image.tar"
IMAGE=local/hw-interrogator:latest
DEST=/var/www/html/pub/discovery
PORT="${COLLECTOR_PORT:-5000}"

if [ "$(id -u)" -ne 0 ]; then
  echo "publish-hw-interrogator-iso.sh must run as root." >&2
  exit 1
fi
if [ ! -s "$TAR" ]; then
  echo "hw-interrogator image tar is missing: ${TAR}" >&2
  exit 1
fi

host_ip=${BASTION_IP:-}
if [ -z "$host_ip" ]; then
  host_ip=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{
    for (i = 1; i <= NF; i++) if ($i == "src") { print $(i + 1); exit }
  }')
fi
if [ -z "$host_ip" ]; then
  echo "The host address is unset, so the virtual-media ISO was not published." >&2
  exit 1
fi

install -d -m 0755 "$DEST"
if ! podman image exists "$IMAGE"; then
  podman load -i "$TAR"
fi
podman run --rm --network none \
  -e "COLLECTOR_URL=http://${host_ip}:${PORT}/api/inventory" \
  -e ISO_OUTPUT=/out/hw-discovery.iso \
  -v "${DEST}:/out:Z" \
  "$IMAGE" \
  publish-iso
if [ ! -s "${DEST}/hw-discovery.iso" ]; then
  echo "hw-interrogator did not write the virtual-media ISO." >&2
  exit 1
fi
chmod 0644 "${DEST}/hw-discovery.iso"
restorecon -R "$DEST" >/dev/null 2>&1 || true
echo "Virtual media ISO is at ${DEST}/hw-discovery.iso"
