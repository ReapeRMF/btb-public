#!/usr/bin/env python3
"""Per-component size report for the drive stage (cache/drive).

Read-only and idempotent: it only runs `du` and prints. Missing paths
are reported as "missing", never as an error. Sizes are disk usage as
`du` counts it (allocated blocks, like `du -sh`), in GiB (2^30 bytes).

Components:
  rpm repos        html/pub/repos/<repo id>, one row per repository,
                   plus html/pub/rpms
  container images html/pub/images
  oc-mirror        imageset/
  ISOs/DVD         OpenShift client and RHCOS files under
                   html/pub/openshift-v4, and any *.iso elsewhere in the
                   stage. The RHEL DVD itself sits outside cache/drive
                   and is listed separately when --dvd is given.
  binaries/tools   html/pub/ansible, ansible/
  other            everything else in the stage

Usage: drive-size-report.py DRIVE_STAGE [--dvd ISO] [--json]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

GIB = 1024 ** 3


def human(size: int) -> str:
    if size >= GIB:
        return f"{size / GIB:.2f} GiB"
    return f"{size / 1024 ** 2:.1f} MiB"


def du_bytes(path: Path) -> int | None:
    if not path.exists():
        return None
    out = subprocess.run(["du", "-s", "-B1", str(path)], check=True,
                         capture_output=True, text=True).stdout
    return int(out.split()[0])


def classify(stage: Path) -> list[tuple[str, str, Path]]:
    """(component, label, path) rows, deepest known paths first."""
    rows: list[tuple[str, str, Path]] = []
    repos = stage / "html" / "pub" / "repos"
    if repos.is_dir():
        for child in sorted(p for p in repos.iterdir() if p.is_dir()):
            rows.append(("rpm repos", f"html/pub/repos/{child.name}", child))
    else:
        rows.append(("rpm repos", "html/pub/repos", repos))
    rows.append(("rpm repos", "html/pub/rpms", stage / "html" / "pub" / "rpms"))
    rows.append(("container images", "html/pub/images", stage / "html" / "pub" / "images"))
    rows.append(("oc-mirror imageset", "imageset", stage / "imageset"))
    rows.append(("ISOs/DVD", "html/pub/openshift-v4", stage / "html" / "pub" / "openshift-v4"))
    rows.append(("binaries/tools", "html/pub/ansible", stage / "html" / "pub" / "ansible"))
    rows.append(("binaries/tools", "ansible", stage / "ansible"))
    known = {r[2] for r in rows}
    known.add(repos)
    # *.iso files outside the OpenShift tree (for example a DVD copy).
    if stage.is_dir():
        ocp = stage / "html" / "pub" / "openshift-v4"
        for iso in sorted(stage.rglob("*.iso")):
            if ocp not in iso.parents:
                rows.append(("ISOs/DVD", str(iso.relative_to(stage)), iso))
                known.add(iso)
    if stage.is_dir():
        for child in sorted(stage.iterdir()):
            if child in known:
                continue
            if child == stage / "html":
                pub = child / "pub"
                if pub.is_dir():
                    for sub in sorted(pub.iterdir()):
                        if sub not in known:
                            rows.append(("other", f"html/pub/{sub.name}", sub))
                for sub in sorted(child.iterdir()):
                    if sub != pub:
                        rows.append(("other", f"html/{sub.name}", sub))
                continue
            rows.append(("other", child.name, child))
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("stage")
    parser.add_argument("--dvd")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    stage = Path(args.stage)
    rows = []
    for component, label, path in classify(stage):
        size = du_bytes(path)
        rows.append({"component": component, "path": label, "bytes": size,
                     "status": "measured" if size is not None else "missing"})
    if args.dvd:
        size = du_bytes(Path(args.dvd))
        rows.append({"component": "ISOs/DVD", "path": f"RHEL DVD ({args.dvd}, outside cache/drive)",
                     "bytes": size, "status": "measured" if size is not None else "missing"})
    total = du_bytes(stage)
    components: dict[str, int] = {}
    for row in rows:
        if row["bytes"] is not None and "outside" not in row["path"]:
            components[row["component"]] = components.get(row["component"], 0) + row["bytes"]
    if args.json:
        print(json.dumps({"stage": str(stage), "rows": rows, "components": components,
                          "total_bytes": total}, indent=2, sort_keys=True))
        return 0
    print(f"Drive stage sizes for {stage} (du disk usage):")
    for row in rows:
        size = "missing" if row["bytes"] is None else human(row["bytes"])
        print(f"  {row['component']:<20} {row['path']:<60} {size}")
    print("  by component:")
    for component, size in components.items():
        print(f"    {component:<20} {human(size)}")
    print(f"  total cache/drive: {'missing' if total is None else human(total)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
