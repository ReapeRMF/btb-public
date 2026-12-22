#!/usr/bin/env python3
"""Read tar archives through to the last byte.

A header listing seeks past member bodies, so a short last member still
looks complete. This reads every byte. An unchanged file that already
passed is recorded under the stamp directory and is not read again.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import sys
import tarfile
from pathlib import Path

SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")
CHUNK = 1024 * 1024


def is_archive(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith(SUFFIXES)


def discover(roots: list[Path]) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        if not root.is_dir():
            raise SystemExit(f"FAIL  {root}  is not a directory")
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            for name in sorted(filenames):
                path = Path(dirpath) / name
                if path.is_file() and is_archive(path):
                    found.append(path)
    return found


def stamp_file(stamp_dir: Path, archive: Path) -> Path:
    key = hashlib.sha256(str(archive.resolve()).encode()).hexdigest()
    return stamp_dir / key


def recorded(stamp_dir: Path | None, archive: Path) -> bool:
    if stamp_dir is None:
        return False
    path = stamp_file(stamp_dir, archive)
    if not path.is_file():
        return False
    stat = archive.stat()
    return path.read_text().strip() == f"{stat.st_size} {stat.st_mtime_ns}"


def remember(stamp_dir: Path | None, archive: Path) -> None:
    if stamp_dir is None:
        return
    stamp_dir.mkdir(parents=True, exist_ok=True)
    stat = archive.stat()
    path = stamp_file(stamp_dir, archive)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(f"{stat.st_size} {stat.st_mtime_ns}\n")
    os.replace(temporary, path)


def read_through(archive: Path) -> None:
    raw = archive.open("rb")
    try:
        magic = raw.read(2)
        raw.seek(0)
        compressed = None
        if magic == b"\x1f\x8b":
            compressed = gzip.GzipFile(fileobj=raw)
            source = compressed
        else:
            source = raw
        end = 0
        with tarfile.open(fileobj=source, mode="r|") as tar:
            for member in tar:
                end = member.offset_data + member.size
                if not member.isreg():
                    continue
                body = tar.extractfile(member)
                if body is None:
                    continue
                while body.read(CHUNK):
                    pass
        if compressed is None:
            padded = (end + 511) & ~511
            if archive.stat().st_size < padded + 1024:
                raise tarfile.ReadError(
                    "archive ends before the terminating tar blocks"
                )
        if compressed is not None:
            leftover = compressed.read()
            if leftover:
                raise tarfile.ReadError("bytes follow the end of the archive")
            compressed.close()
    finally:
        raw.close()


def check_one(archive: Path, stamp_dir: Path | None) -> bool:
    if not archive.is_file():
        print(f"FAIL  {archive}  is not a file")
        return False
    if not is_archive(archive):
        print(f"FAIL  {archive}  is not a tar archive")
        return False
    if recorded(stamp_dir, archive):
        print(f"ok  {archive.stat().st_size}  {archive}  cached")
        return True
    try:
        read_through(archive)
    except (tarfile.TarError, gzip.BadGzipFile, EOFError, OSError) as error:
        print(f"FAIL  {archive}  {error}")
        return False
    remember(stamp_dir, archive)
    print(f"ok  {archive.stat().st_size}  {archive}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        action="append",
        default=[],
        type=Path,
        help="directory to scan for tar archives",
    )
    parser.add_argument(
        "--stamp",
        type=Path,
        help="directory that records size and mtime of archives that passed",
    )
    parser.add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args()
    archives = discover(args.root)
    archives.extend(args.paths)
    if not archives:
        print("ok  no archives")
        return 0
    failed = False
    for archive in archives:
        if not check_one(archive, args.stamp):
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
