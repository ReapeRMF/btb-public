#!/usr/bin/env python3
"""Print the recorded sha256 digest for an image reference.

manifest/image-digests.txt lines are '<reference> sha256:<hex>'.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def lookup(path: Path, ref: str) -> str:
    """Return the recorded digest for ref. Exit with a message when there is none."""
    if not path.is_file():
        raise SystemExit(f"{path} is missing. Run ./btb site.yml and review the digests.")
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2 or parts[0] != ref:
            continue
        digest = parts[1]
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            raise SystemExit(f"bad digest for {ref} in {path}")
        return digest
    raise SystemExit(
        f"no digest for {ref} in {path}. Run ./btb site.yml and commit the reviewed digest."
    )


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: image_digest.py DIGESTS REF")
    print(lookup(Path(sys.argv[1]), sys.argv[2]))


if __name__ == "__main__":
    main()
