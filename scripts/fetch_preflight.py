#!/usr/bin/env python3
"""Checks that run at the top of fetch, before anything is downloaded.

Audit #3 and #4: fetch used to fail hours in, on a full disk, a missing
binary, a missing RHEL DVD, or an image with no recorded digest. Each
subcommand prints every problem it finds, not just the first, and exits 1
when there is one.

  tools    --require NAME... [--dnf-reposync] [--when-dvd NAME...]
  dvd      --appstream-marker PATH --cert-count N --dvd PATH
  digests  --digests FILE --ref REF...
  space    --item LABEL=PATH=GB[=USED_PATH] ... [--containers-estimate GB]

The space estimates are budgets, not measurements. Space already used under
an item's USED_PATH (default PATH) counts toward its budget, so a resumed
fetch needs only what is left.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

GIB = 1024**3
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def _fail(lines: list[str]) -> int:
    for line in lines:
        sys.stderr.write(line + "\n")
    return 1


def cmd_tools(args: argparse.Namespace) -> int:
    missing = [name for name in args.require if shutil.which(name) is None]
    if args.dnf_reposync and "dnf" not in missing:
        probe = subprocess.run(
            ["dnf", "reposync", "--help"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if probe.returncode != 0:
            missing.append("dnf reposync (dnf-plugins-core)")
    if missing:
        return _fail(
            [
                "Fetch needs these commands and they are not on PATH: " + ", ".join(missing) + ".",
                "Install them (see README, Dependencies) and run fetch again. Nothing was downloaded.",
            ]
        )
    print("tools ok: " + ", ".join(args.require))
    return 0


def cmd_dvd(args: argparse.Namespace) -> int:
    marker = Path(args.appstream_marker)
    if marker.is_file():
        print(f"AppStream is already synced ({marker}). The RHEL DVD is not read by fetch.")
        return 0
    if args.cert_count == 1:
        print("One entitlement certificate: AppStream is synced from the CDN. The RHEL DVD is not needed.")
        return 0
    problems = []
    dvd = Path(args.dvd)
    if not dvd.is_file() or dvd.stat().st_size == 0:
        problems.append(
            f"{dvd} is not a RHEL Binary DVD. Fetch copies the MariaDB RPMs from it "
            "because AppStream is not synced (no single entitlement certificate in "
            "/etc/pki/entitlement). Pass -e rhel_dvd_path=PATH or set RHEL_DVD."
        )
    if shutil.which("xorriso") is None:
        problems.append(
            "xorriso is not on PATH. Fetch reads the MariaDB RPMs out of the RHEL DVD with it. "
            "Install xorriso."
        )
    if problems:
        return _fail(problems + ["Nothing was downloaded."])
    print(f"RHEL DVD {dvd} and xorriso are present for the MariaDB RPMs.")
    return 0


def _recorded(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in found:
            found[parts[0]] = parts[1]
    return found


def cmd_digests(args: argparse.Namespace) -> int:
    path = Path(args.digests)
    if not path.is_file():
        return _fail([f"{path} is missing. Run ./btb site.yml and review the digests. Nothing was downloaded."])
    recorded = _recorded(path)
    missing = [ref for ref in args.ref if ref not in recorded]
    bad = [ref for ref in args.ref if ref in recorded and not DIGEST.fullmatch(recorded[ref])]
    lines = []
    if missing:
        lines.append(f"{len(missing)} pinned image(s) have no digest in {path}:")
        lines.extend(f"  {ref}" for ref in missing)
        lines.append("Run ./btb site.yml, review manifest/image-digests.txt, and run fetch again.")
    if bad:
        lines.append(f"{len(bad)} pinned image(s) have a malformed digest in {path}:")
        lines.extend(f"  {ref} {recorded[ref]}" for ref in bad)
    if lines:
        return _fail(lines + ["Nothing was downloaded."])
    print(f"digests ok: {len(args.ref)} pinned image(s)")
    return 0


def _existing(path: Path) -> Path:
    path = path.absolute()
    while not path.exists():
        path = path.parent
    return path


def _used_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    # du -sL counts the artifacts/ link targets, as assemble's rsync -L copies them.
    done = subprocess.run(
        ["du", "-sL", "--block-size=1", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return int(done.stdout.split()[0])
    except (IndexError, ValueError):
        return 0


def _graphroot() -> Path | None:
    if shutil.which("podman") is None:
        return None
    done = subprocess.run(
        ["podman", "info", "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        return None
    try:
        return Path(json.loads(done.stdout)["store"]["graphRoot"])
    except (KeyError, TypeError, ValueError):
        return None


def _gib(value: int) -> str:
    return f"{value / GIB:.1f} GiB"


def _number(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    if value != value or value < 0 or value in (float("inf"),):
        return None
    return value


def _parse_item(spec: str) -> tuple[str, Path, int, Path | None] | str:
    """LABEL=PATH=GB[=USED_PATH]. The label is the text before the first
    '='. The budget is the first number after it, so a path that contains
    '=' still parses. Returns an error message instead of raising."""
    label, sep, rest = spec.partition("=")
    parts = rest.split("=") if sep else []
    budget_at = next((i for i, part in enumerate(parts) if _number(part) is not None), None)
    shape_ok = (
        bool(sep)
        and budget_at is not None
        and budget_at >= 1
        and len(parts) - budget_at in (1, 2)
    )
    if not shape_ok:
        # Name the key when the budget itself is not a number.
        key = label.replace(" ", "_").replace("-", "_")
        bad = [part for part in parts[1:] if part not in ("", "-")]
        if bad and _number(bad[0]) is None and "=" not in bad[0] and not bad[0].startswith("/"):
            return f"btb_fetch_space_estimates_gb.{key} must be a number of GiB, not {bad[0]!r}."
        return f"bad --item {spec!r}; use LABEL=PATH=GB[=USED_PATH]"
    path = Path("=".join(parts[:budget_at]))
    budget = int(_number(parts[budget_at]) * GIB)
    tail = parts[budget_at + 1:]
    # USED_PATH "-" means scratch space: nothing already there counts.
    used = None if tail and tail[0] == "-" else Path(tail[0]) if tail else path
    return (label, path, budget, used)


def cmd_space(args: argparse.Namespace) -> int:
    items: list[tuple[str, Path, int, Path | None]] = []
    for spec in args.item:
        parsed = _parse_item(spec)
        if isinstance(parsed, str):
            return _fail([parsed])
        items.append(parsed)
    if args.containers_estimate is not None:
        root = _graphroot()
        if root is not None:
            items.append(("podman storage", root, int(args.containers_estimate * GIB), root))
    by_fs: dict[int, dict] = {}
    for label, path, budget, used_path in items:
        anchor = _existing(path)
        device = os.stat(anchor).st_dev
        left = budget if used_path is None else max(0, budget - _used_bytes(used_path))
        entry = by_fs.setdefault(device, {"anchor": anchor, "need": 0, "labels": []})
        entry["need"] += left
        entry["labels"].append(f"{label} ({path}): about {_gib(left)} more of a {_gib(budget)} estimate")
    short = []
    for entry in by_fs.values():
        stat = os.statvfs(entry["anchor"])
        free = stat.f_bavail * stat.f_frsize
        status = "ok" if free >= entry["need"] else "SHORT"
        print(f"{status}: {entry['anchor']} has {_gib(free)} free, needs about {_gib(entry['need'])}")
        for label in entry["labels"]:
            print(f"    {label}")
        if free < entry["need"]:
            short.append(entry)
    if short:
        lines = []
        for entry in short:
            stat = os.statvfs(entry["anchor"])
            free = stat.f_bavail * stat.f_frsize
            lines.append(
                f"Not enough free space on the filesystem holding {entry['anchor']}: "
                f"{_gib(free)} free, about {_gib(entry['need'])} needed."
            )
            lines.extend("    " + label for label in entry["labels"])
        lines.append(
            "Free space, move cache_dir, or lower the estimates in btb_fetch_space_estimates_gb. "
            "-e btb_fetch_space_check_enabled=false skips this check. Nothing was downloaded."
        )
        return _fail(lines)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    tools = sub.add_parser("tools")
    tools.add_argument("--require", nargs="+", default=[])
    tools.add_argument("--dnf-reposync", action="store_true")
    tools.set_defaults(func=cmd_tools)
    dvd = sub.add_parser("dvd")
    dvd.add_argument("--appstream-marker", required=True)
    dvd.add_argument("--cert-count", type=int, required=True)
    dvd.add_argument("--dvd", required=True)
    dvd.set_defaults(func=cmd_dvd)
    digests = sub.add_parser("digests")
    digests.add_argument("--digests", required=True)
    digests.add_argument("--ref", nargs="*", default=[])
    digests.set_defaults(func=cmd_digests)
    space = sub.add_parser("space")
    space.add_argument("--item", action="append", default=[])
    space.add_argument("--containers-estimate", type=float)
    space.set_defaults(func=cmd_space)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
