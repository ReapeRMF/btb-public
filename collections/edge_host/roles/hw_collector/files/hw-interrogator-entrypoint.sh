#!/bin/sh
# publish-iso writes the virtual-media ISO for this host.
# Any other command starts the collector.
set -eu

if [ "${1:-}" = "publish-iso" ]; then
  url=${COLLECTOR_URL:?COLLECTOR_URL is required}
  out=${ISO_OUTPUT:-/opt/hw-interrogator/hw-discovery.iso}
  mkdir -p "$(dirname "$out")"
  /opt/hw-interrogator/build-virtual-media-iso.sh \
    --vmlinuz /opt/hw-interrogator/vmlinuz \
    --initrd /opt/hw-interrogator/initrd.img \
    --collector-url "$url" \
    --output "$out"
  exit 0
fi

exec gunicorn --config /app/gunicorn.conf.py collector:app
