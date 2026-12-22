#!/usr/bin/env python3
"""Move Quay's nginx listeners from 8080/8443 to the host ports.

Quay runs on the host network. The UI owns host port 8080, so Quay's
HTTP listener becomes 80 and its HTTPS listener becomes 443.
7443 and 55443 are left alone.
"""

import sys

REPLACEMENTS = (
    ("listen 8080 ", "listen {http} "),
    ("listen [::]:8080 ", "listen [::]:{http} "),
    ("listen 8443 ", "listen {https} "),
    ("listen [::]:8443 ", "listen [::]:{https} "),
)


def retarget(text, http_port, https_port):
    ports = {"http": http_port, "https": https_port}
    for old, new in REPLACEMENTS:
        text = text.replace(old, new.format(**ports))
    return text


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: quay-listen-ports.py HTTP_PORT HTTPS_PORT")
    sys.stdout.write(retarget(sys.stdin.read(), sys.argv[1], sys.argv[2]))


if __name__ == "__main__":
    main()
