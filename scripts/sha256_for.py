#!/usr/bin/env python3
"""Print the SHA256 for one filename in a sha256sum file."""

from __future__ import annotations

import re
import sys
from pathlib import Path


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: sha256_for.py SUMS FILENAME")
    sums = Path(sys.argv[1])
    name = sys.argv[2]
    for line in sums.read_text().splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        filename = parts[-1].lstrip("*")
        if filename != name:
            continue
        digest = parts[0].lower()
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise SystemExit(f"bad digest for {name} in {sums}")
        print(digest)
        return
    raise SystemExit(f"no sha256 for {name} in {sums}")


if __name__ == "__main__":
    main()
