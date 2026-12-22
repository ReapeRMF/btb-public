#!/usr/bin/env bash
# Start the hw-interrogator collector. The unit publishes the virtual-media
# ISO before this script runs. The collector does not listen without it.
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
TAR="${ROOT}/hw-interrogator-image.tar"
LOADED="local/hw-interrogator:latest"
NAME="hw-interrogator"
PORT="${COLLECTOR_PORT:-5000}"
PXE_HTTP_PORT="${PXE_HTTP_PORT:-8080}"
BUILDER_API_URL="${BUILDER_API_URL:-http://127.0.0.1:3003}"
ISO="${HW_ISO_PATH:-/var/www/html/pub/discovery/hw-discovery.iso}"
if [ -z "${BASTION_IP:-}" ]; then
  BASTION_IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{
    for (i = 1; i <= NF; i++) if ($i == "src") { print $(i + 1); exit }
  }')
fi
if [ -z "${BASTION_IP:-}" ]; then
  echo "The host address is unset, so the collector was not started." >&2
  exit 1
fi

if [ "$PORT" = "$PXE_HTTP_PORT" ]; then
  echo "Collector port ${PORT} is the virtual-media port. Reports and the ISO use different ports." >&2
  exit 1
fi
if ! command -v podman >/dev/null 2>&1; then
  echo "podman is required." >&2
  exit 1
fi
if [ ! -s "$TAR" ]; then
  echo "Missing image: ${TAR}" >&2
  exit 1
fi
if [ ! -s "$ISO" ]; then
  echo "Virtual-media ISO is not published at ${ISO}. The collector will not start." >&2
  exit 1
fi

if [ "${COLLECTOR_FOREGROUND:-}" = 1 ]; then
  podman rm -f "$NAME" >/dev/null 2>&1 || true
fi

if ss -ltn | awk -v port=":${PORT}" '$4 ~ (port "$") { found = 1 } END { exit !found }'; then
  echo "Port ${PORT} is already in use." >&2
  ss -ltnp | awk -v port=":${PORT}" 'NR == 1 || $4 ~ (port "$")' >&2 || true
  exit 1
fi

if ! podman image exists "$LOADED"; then
  podman load -i "$TAR"
fi

mkdir -p "${ROOT}/data" "${ROOT}/nextboot"

CA_MOUNT=()
if [ -n "${UI_CA_FILE:-}" ]; then
  if [ ! -f "$UI_CA_FILE" ]; then
    echo "UI certificate is missing: ${UI_CA_FILE}" >&2
    exit 1
  fi
  CA_MOUNT=(
    -v "${UI_CA_FILE}:/etc/hw-interrogator/ui-ca.crt:ro,Z"
    -e SSL_CERT_FILE=/etc/hw-interrogator/ui-ca.crt
  )
fi

echo "Virtual media ISO: http://${BASTION_IP}:${PXE_HTTP_PORT}/pub/discovery/hw-discovery.iso"
echo "Collector is listening on ${BASTION_IP}:${PORT}/api/inventory"

if [ "${COLLECTOR_FOREGROUND:-}" = 1 ]; then
  exec podman run --rm \
    --name "$NAME" \
    --network host \
    --read-only \
    --cap-drop=ALL \
    --security-opt=no-new-privileges \
    --tmpfs /tmp:rw,noexec,nosuid,size=64m \
    -e "COLLECTOR_BIND=0.0.0.0" \
    -e "COLLECTOR_PORT=${PORT}" \
    -e "BUILDER_API_URL=${BUILDER_API_URL}" \
    -e "BASTION_IP=${BASTION_IP}" \
    -v "${ROOT}/data:/var/lib/hardware-inventory:Z" \
    -v "${ROOT}/nextboot:/var/www/html/nextboot:Z" \
    "${CA_MOUNT[@]}" \
    "$LOADED"
fi

podman rm -f "$NAME" >/dev/null 2>&1 || true
podman run -d \
  --name "$NAME" \
  --restart unless-stopped \
  --network host \
  --read-only \
  --cap-drop=ALL \
  --security-opt=no-new-privileges \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  -e "COLLECTOR_BIND=${BASTION_IP}" \
  -e "COLLECTOR_PORT=${PORT}" \
  -e "BUILDER_API_URL=${BUILDER_API_URL}" \
  -e "BASTION_IP=${BASTION_IP}" \
  -v "${ROOT}/data:/var/lib/hardware-inventory:Z" \
  -v "${ROOT}/nextboot:/var/www/html/nextboot:Z" \
  "${CA_MOUNT[@]}" \
  "$LOADED"
echo "Stop it with: podman rm -f ${NAME}"
