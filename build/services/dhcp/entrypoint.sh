#!/bin/bash
# Start dhcpd in the foreground, or run whatever command was passed.
# dhcpd stays root so it can bind port 67 and write the lease file.
set -euo pipefail

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

mkdir -p /var/lib/dhcpd
if [ ! -f /var/lib/dhcpd/dhcpd.leases ]; then
    touch /var/lib/dhcpd/dhcpd.leases
fi

# eno5 is the genesis NIC on 192.0.2.0/24. The unit passes the
# interface as an argument, which the branch above execs. This default
# is for a bare run of the image.
exec /usr/sbin/dhcpd -f --no-pid \
    -cf /etc/dhcp/dhcpd.conf \
    -lf /var/lib/dhcpd/dhcpd.leases \
    "${DHCPD_INTERFACE:-eno5}"
