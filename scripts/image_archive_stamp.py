#!/usr/bin/env python3
"""Bind a saved image archive to its registry digest and its own sha256.

The stamp sits beside the archive as ``<archive>.digest``::

    registry sha256:<hex>
    archive <hex>

``check`` exits 0 only when both values match. ``write`` hashes the
archive and records the registry digest it was pulled from.

This does not read the digest from inside the archive. ``skopeo`` is not
installed in CI, and this script does not call it. Replacing the tar and
rewriting the stamp together is not detected. The follow-up is
``skopeo inspect docker-archive:<archive>`` and requiring its ``Digest``
to equal the pinned registry digest. See ``docs/lint-followups.md``.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stamp_for(archive: Path) -> Path:
    return Path(str(archive) + ".digest")


def check(archive: Path, registry_digest: str) -> None:
    stamp = stamp_for(archive)
    if not archive.is_file() or not stamp.is_file():
        raise SystemExit("archive stamp is missing")
    lines = stamp.read_text().splitlines()
    if len(lines) != 2 or not lines[0].startswith("registry ") or not lines[1].startswith("archive "):
        raise SystemExit("archive stamp is not registry plus archive sha256")
    recorded_registry = lines[0].split(" ", 1)[1].strip()
    recorded_archive = lines[1].split(" ", 1)[1].strip()
    if recorded_registry != registry_digest:
        raise SystemExit("archive stamp registry digest does not match the recorded digest")
    if recorded_archive != sha256(archive):
        raise SystemExit("archive sha256 does not match its stamp")
    print("ok")


def write(archive: Path, registry_digest: str) -> None:
    if not registry_digest.startswith("sha256:"):
        raise SystemExit("registry digest must start with sha256:")
    stamp_for(archive).write_text(
        f"registry {registry_digest}\narchive {sha256(archive)}\n"
    )


def main() -> None:
    if len(sys.argv) != 4 or sys.argv[1] not in {"check", "write"}:
        raise SystemExit("usage: image_archive_stamp.py check|write ARCHIVE REGISTRY_DIGEST")
    archive = Path(sys.argv[2])
    registry_digest = sys.argv[3].strip()
    if sys.argv[1] == "check":
        check(archive, registry_digest)
    else:
        write(archive, registry_digest)


if __name__ == "__main__":
    main()
