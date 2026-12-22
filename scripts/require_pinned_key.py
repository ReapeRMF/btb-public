#!/usr/bin/env python3
"""Refuse to import an OpenPGP key whose primary fingerprints are not pinned.

Subkey fingerprints are ignored. ``gpg --show-keys`` does not import the key.
The only pins are Red Hat release key 2 and the EPEL 9 key.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

PINS = {
    "redhat-release-2": "567E347AD0044ADE55BA8A5F199E2F91FD431D51",
    "epel-9": "FF8AD1344597106ECE813B918A3872BF3228467C",
}


def primary_fingerprints(colon_text: str) -> list[str]:
    """Return primary-key fingerprints from ``gpg --with-colons`` output."""
    fingerprints: list[str] = []
    want = False
    for raw in colon_text.splitlines():
        fields = raw.split(":")
        tag = fields[0]
        if tag == "pub":
            want = True
        elif tag == "fpr" and want:
            if len(fields) < 10 or not fields[9]:
                raise ValueError("fpr record has no fingerprint")
            fingerprints.append(fields[9].upper())
            want = False
        elif tag in {"sub", "sec", "ssb"}:
            want = False
    return fingerprints


def show_keys(path: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="btb-gpg-") as home:
        completed = subprocess.run(
            [
                "gpg",
                "--batch",
                "--homedir",
                home,
                "--show-keys",
                "--with-colons",
                str(path),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        raise SystemExit(f"could not read {path}: {detail}")
    return completed.stdout


def require(path: Path, pin_name: str) -> None:
    if pin_name not in PINS:
        raise SystemExit(f"unknown key pin {pin_name}")
    expected = PINS[pin_name]
    found = primary_fingerprints(show_keys(path))
    if found != [expected]:
        raise SystemExit(
            f"{path} primary fingerprints are {found or ['none']}, not {expected}"
        )
    print(expected)


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: require_pinned_key.py KEYFILE redhat-release-2|epel-9")
    require(Path(sys.argv[1]), sys.argv[2])


if __name__ == "__main__":
    main()
