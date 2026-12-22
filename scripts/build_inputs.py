#!/usr/bin/env python3
"""Hash what an image build reads, so a saved archive is rebuilt when its
Containerfile, build context, or source tree changes (audit #13).

The stamp is ``cache/build-inputs/<archive>.inputs`` in the builder's
cache, not beside the archive, so the drive never carries it. It holds one
sha256 and one line per input with its own hash, so a mismatch names what
changed. Input paths under ``--base`` (the repository root) are recorded
relative to it, so moving or cloning the repository keeps the record.

    build_inputs.py check --stamp STAMP [--base DIR] INPUT...
        exit 0 when it matches, 1 when the inputs changed, 2 on an error
        (an input cannot be read, a bad argument). When there is no record
        and the archive is complete, the current inputs are recorded and it
        exits 0: images saved before records existed count as up to date.
    build_inputs.py write --stamp STAMP [--base DIR] INPUT...
        record the inputs; exit 2 on an error

    --dry-run (with check) never writes. When there is no record it
    prints "would adopt" and exits 0. The play passes it under --check.

The record is written after the build. An edit made while a long build
runs is recorded as if the image had it.

An INPUT is a file, a directory, or ``name=value`` for a setting the build
uses. A directory inside a git checkout hashes the files git reports
(tracked plus untracked, not ignored), so node_modules and build output are
skipped. Other directories skip .git, node_modules, and __pycache__.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "__pycache__"}


def _git_files(directory: Path) -> list[Path] | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(directory), "ls-files", "-z", "--cached", "--others",
             "--exclude-standard", "--", "."],
            check=True, capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    files = [directory / name for name in out.decode().split("\0") if name]
    return [f for f in files if f.is_file()]


def _walk_files(directory: Path) -> list[Path]:
    found: list[Path] = []
    for current, dirs, names in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        found.extend(Path(current) / n for n in names)
    return [f for f in found if f.is_file()]


def _hash_file(digest: "hashlib._Hash", path: Path) -> None:
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)


def input_hash(item: str) -> str:
    if "=" in item and not Path(item).exists():
        return hashlib.sha256(("value\0" + item).encode()).hexdigest()
    path = Path(item)
    digest = hashlib.sha256()
    if path.is_file():
        digest.update(b"file\0")
        _hash_file(digest, path)
        return digest.hexdigest()
    if path.is_dir():
        files = _git_files(path)
        if files is None:
            files = _walk_files(path)
        digest.update(b"dir\0")
        for f in sorted(files, key=lambda p: p.relative_to(path).as_posix()):
            rel = f.relative_to(path).as_posix()
            digest.update(rel.encode() + b"\0")
            digest.update(b"x" if os.access(f, os.X_OK) else b"-")
            _hash_file(digest, f)
            digest.update(b"\0")
        return digest.hexdigest()
    raise FileNotFoundError(2, "build input does not exist", item)


def record_key(item: str, base: Path | None) -> str:
    if base is None or ("=" in item and not Path(item).exists()):
        return item
    path = Path(item)
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return item


def record(inputs: list[str], base: Path | None = None) -> dict[str, str]:
    return {record_key(item, base): input_hash(item) for item in inputs}


def render(entries: dict[str, str]) -> str:
    total = hashlib.sha256()
    for item in sorted(entries):
        total.update(f"{item}\0{entries[item]}\n".encode())
    lines = [f"sha256 {total.hexdigest()}"]
    lines += [f"{entries[item]} {item}" for item in sorted(entries)]
    return "\n".join(lines) + "\n"


def _read(stamp: Path) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in stamp.read_text(encoding="utf-8").splitlines()[1:]:
        value, _, item = line.partition(" ")
        if item:
            entries[item] = value
    return entries


def _explain(err: OSError) -> str:
    name = getattr(err, "filename", None) or ""
    return f"cannot read {name}: {err.strerror or err}" if name else f"cannot read: {err}"


def cmd_check(stamp: Path, inputs: list[str], base: Path | None = None,
             dry_run: bool = False) -> int:
    if not stamp.is_file():
        # No record: treat the current images as up to date. Record the
        # current inputs so a later change still rebuilds.
        if dry_run:
            try:
                record(inputs, base)
            except OSError as err:
                print(f"error: {_explain(err)}")
                return 2
            print(f"would adopt: {stamp.name} is missing (no record of what built this archive); "
                  "the current inputs would be recorded, the archive is treated as up to date")
            return 0
        written = cmd_write(stamp, inputs, base)
        if written != 0:
            return written
        print(f"adopted: {stamp.name} was missing (no record of what built this archive); "
              "recorded the current inputs, the archive is treated as up to date")
        return 0
    try:
        now = record(inputs, base)
        stamp_text = stamp.read_text(encoding="utf-8")
    except FileNotFoundError as err:
        print(f"error: {_explain(err)}")
        return 2
    except OSError as err:
        print(f"error: {_explain(err)}")
        return 2
    if stamp_text == render(now):
        print("unchanged: the build inputs match the stamp")
        return 0
    old = _read(stamp)
    changed = [i for i in sorted(now) if old.get(i) != now[i]]
    dropped = [i for i in sorted(old) if i not in now]
    reasons = [f"changed {i}" for i in changed] + [f"no longer an input {i}" for i in dropped]
    print("rebuild: " + "; ".join(reasons or ["the stamp format differs"]))
    return 1


def cmd_write(stamp: Path, inputs: list[str], base: Path | None = None) -> int:
    try:
        text = render(record(inputs, base))
        stamp.parent.mkdir(parents=True, exist_ok=True)
        partial = stamp.with_name(stamp.name + ".partial")
        partial.write_text(text, encoding="utf-8")
        os.chmod(partial, 0o644)
        partial.replace(stamp)
    except OSError as err:
        print(f"error: {_explain(err)}")
        return 2
    print(f"wrote {stamp}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["check", "write"])
    parser.add_argument("--stamp", required=True, type=Path)
    parser.add_argument("--base", type=Path, default=None,
                        help="record input paths under this directory relative to it")
    parser.add_argument("--dry-run", action="store_true",
                        help="with check, never write; a missing record prints 'would adopt'")
    parser.add_argument("inputs", nargs="+")
    try:
        args = parser.parse_args(argv)
    except SystemExit as err:
        # argparse exits 2 on a bad argument already; keep that.
        return 2 if err.code else 0
    if args.action == "check":
        return cmd_check(args.stamp, args.inputs, args.base, args.dry_run)
    if args.dry_run:
        print("error: --dry-run is only for check")
        return 2
    return cmd_write(args.stamp, args.inputs, args.base)


if __name__ == "__main__":
    sys.exit(main())
