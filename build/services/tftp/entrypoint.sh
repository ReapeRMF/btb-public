#!/bin/bash
# Serve /var/lib/tftpboot.
# 192.0.2.10 is genesis on 192.0.2.0/24. The unit passes
# --address as an argument, which the branch below execs. This default
# is for a bare run of the image.
set -euo pipefail

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

exec /usr/sbin/in.tftpd --foreground --secure \
    --address "${TFTP_ADDRESS:-192.0.2.10:69}" \
    /var/lib/tftpboot
