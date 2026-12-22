#!/bin/bash
# Start named in the foreground, or run whatever command was passed
# (tsig-keygen, named -V). named starts as root so it can bind port 53,
# then drops to the named user.
set -euo pipefail

if [ "$#" -gt 0 ]; then
    exec "$@"
fi

mkdir -p /run/named
chown named:named /run/named
exec /usr/sbin/named -g -u named -c /etc/named/named.conf
