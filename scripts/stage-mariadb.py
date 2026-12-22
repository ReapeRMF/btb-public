#!/usr/bin/env python3
"""Stage the non-modular MariaDB RPMs the first boot installs.

The builder owns this set. Fetch copies it from a synced AppStream tree
when that tree is present, and from the RHEL Binary DVD otherwise.
Assemble copies it again from the repository on the drive. Do not copy
these RPMs onto a drive by hand.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WANTED = {
    "mariadb",
    "mariadb-server",
    "mariadb-common",
    "mariadb-errmsg",
    "mariadb-connector-c",
    "mariadb-connector-c-config",
    "python3-PyMySQL",
}

CANDIDATE = re.compile(
    r"^(?:mariadb-10\.|mariadb-server-10\.|mariadb-common-10\.|"
    r"mariadb-errmsg-10\.|mariadb-connector-c-3\.|"
    r"mariadb-connector-c-config-|python3-PyMySQL-).+\.rpm$"
)


def refuse_dest(dest: Path) -> None:
    real = dest.resolve()
    blocked = {Path("/"), Path("/home"), Path("/usr"), Path("/boot"), Path("/var")}
    if real in blocked or real.parent in {Path("/"), Path("/home")}:
        raise SystemExit(f"Refusing to stage MariaDB into {real}")


def candidates_in(root: Path) -> list[Path]:
    found = []
    if not root.is_dir():
        return found
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if "module" in name or not CANDIDATE.match(name):
                continue
            found.append(Path(dirpath) / name)
    return found


def iso_candidates(iso: Path, scratch: Path) -> list[Path]:
    listed = subprocess.run(
        ["xorriso", "-indev", str(iso), "-find", "/AppStream", "-name", "*.rpm"],
        check=True,
        capture_output=True,
        text=True,
    )
    paths = []
    for line in listed.stdout.splitlines():
        name = line.strip().strip("'")
        base = name.rsplit("/", 1)[-1]
        if "module" in base or not CANDIDATE.match(base):
            continue
        paths.append(name)
    if not paths:
        return []
    command = ["xorriso", "-osirrox", "on", "-indev", str(iso)]
    for path in paths:
        command.extend(["-extract", path, str(scratch / Path(path).name)])
    subprocess.run(command, check=True, capture_output=True, text=True)
    return [scratch / Path(path).name for path in paths]


def identity(path: Path) -> tuple[str, str, str, str, str]:
    out = subprocess.check_output(
        [
            "rpm",
            "-qp",
            "--nosignature",
            "--queryformat",
            "%{NAME}\\t%{EPOCH}\\t%{VERSION}\\t%{RELEASE}\\t%{ARCH}\\n",
            str(path),
        ],
        text=True,
    ).strip()
    name, epoch, version, release, arch = out.split("\t")
    if epoch in {"", "(none)"}:
        epoch = "0"
    return name, epoch, version, release, arch


def version_key(epoch: str, version: str, release: str) -> tuple:
    def parts(value: str) -> tuple:
        chunks = []
        for piece in re.split(r"[^0-9A-Za-z]+", value):
            if not piece:
                continue
            chunks.append((0, int(piece)) if piece.isdigit() else (1, piece))
        return tuple(chunks)

    return (int(epoch), parts(version), parts(release))


def select(paths: list[Path]) -> dict[str, Path]:
    chosen: dict[str, tuple[tuple, Path]] = {}
    for path in paths:
        name, epoch, version, release, arch = identity(path)
        if name not in WANTED or "module" in release:
            continue
        if arch not in {"x86_64", "noarch"}:
            continue
        key = version_key(epoch, version, release)
        current = chosen.get(name)
        if current is None or key > current[0]:
            chosen[name] = (key, path)
    missing = sorted(WANTED - set(chosen))
    if missing:
        raise SystemExit("MariaDB stage is missing: " + ", ".join(missing))
    return {name: item[1] for name, item in chosen.items()}


def package_lines(selected: dict[str, Path]) -> list[str]:
    lines = []
    for name in sorted(selected):
        _name, epoch, version, release, arch = identity(selected[name])
        epoch_text = "" if epoch == "0" else f"{epoch}:"
        lines.append(f"{name}-{epoch_text}{version}-{release}.{arch}")
    return lines


def stage(selected: dict[str, Path], dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    lines = package_lines(selected)
    text = "\n".join(lines) + "\n"
    record = dest / "PACKAGES.txt"
    present = record.is_file() and record.read_text() == text
    if present and all((dest / selected[name].name).is_file() for name in selected):
        print("unchanged")
        return
    for old in dest.glob("*.rpm"):
        old.unlink()
    for name in sorted(selected):
        source = selected[name]
        target = dest / source.name
        shutil.copy2(source, target)
        os.chmod(target, 0o644)
    record.write_text(text)
    os.chmod(record, 0o644)
    print("changed")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", required=True, type=Path)
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--iso", type=Path)
    args = parser.parse_args()
    refuse_dest(args.dest)
    paths: list[Path] = []
    if args.repo is not None:
        paths = candidates_in(args.repo)
    if not paths:
        if args.iso is None or not args.iso.is_file():
            raise SystemExit("No AppStream tree and no RHEL DVD to stage MariaDB from")
        with tempfile.TemporaryDirectory(prefix="btb-mariadb-") as scratch:
            paths = iso_candidates(args.iso, Path(scratch))
            stage(select(paths), args.dest)
            print(f"Staged MariaDB from {args.iso} into {args.dest}")
            return
    stage(select(paths), args.dest)
    source = args.repo if args.repo is not None else args.iso
    print(f"Staged MariaDB from {source} into {args.dest}")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.stderr or str(exc))
