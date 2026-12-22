#!/usr/bin/env python3
"""Hash payload/ks.cfg with the password blocks removed.

Password handling sits between `# EDGE-SECRET-BEGIN` and
`# EDGE-SECRET-END`. Those blocks may change. Everything else is
locked by payload/ks.cfg.normalized.sha256. grub.cfg and syslinux.cfg
are not hashed here; check-boot-blobs.sh compares those blobs to the
base ref.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

BEGIN = "# EDGE-SECRET-BEGIN"
END = "# EDGE-SECRET-END"


def normalize(text: str) -> str:
    skip = False
    blocks = 0
    kept: list[str] = []
    for line in text.splitlines(keepends=True):
        token = line.strip()
        if token == BEGIN:
            if skip:
                raise ValueError("nested EDGE-SECRET marker")
            skip = True
            blocks += 1
            continue
        if token == END:
            if not skip:
                raise ValueError("EDGE-SECRET-END without BEGIN")
            skip = False
            continue
        if not skip:
            kept.append(line)
    if skip:
        raise ValueError("unclosed EDGE-SECRET marker")
    if blocks == 0:
        raise ValueError("no EDGE-SECRET markers")
    return "".join(kept)


def normalized_sha256(text: str) -> str:
    return hashlib.sha256(normalize(text).encode()).hexdigest()


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] != "check":
        print("usage: kickstart_identity.py check ks.cfg hashfile", file=sys.stderr)
        return 2
    source = Path(argv[1])
    expected_path = Path(argv[2])
    try:
        got = normalized_sha256(source.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"{source}: {exc}", file=sys.stderr)
        return 1
    expected = ""
    for line in expected_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            expected = line.split()[0]
            break
    if got != expected:
        print(f"normalized ks.cfg hash mismatch got={got} expected={expected}", file=sys.stderr)
        print("Password blocks are the EDGE-SECRET markers. Other edits need a new hash.", file=sys.stderr)
        return 1
    print(f"{source} normalized {got}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
