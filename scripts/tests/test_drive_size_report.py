"""scripts/drive-size-report.py: per-component sizes of the drive stage."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "drive-size-report.py"


def _write(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True,
                          capture_output=True, check=False)


def test_components_are_split_and_summed(tmp_path: Path) -> None:
    stage = tmp_path / "drive"
    _write(stage / "html/pub/repos/epel/Packages/a.rpm", 1000)
    _write(stage / "html/pub/repos/baseos/Packages/b.rpm", 2000)
    _write(stage / "html/pub/images/ui/bundle.tar", 3000)
    _write(stage / "imageset/4.20.36/mirror_000001.tar", 4000)
    _write(stage / "html/pub/openshift-v4/x86_64/rhcos.iso", 5000)
    _write(stage / "html/pub/ansible/collections/c.tar.gz", 600)
    _write(stage / "secrets/pull-secret.json", 70)
    result = _run(str(stage), "--json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    comps = data["components"]
    assert comps["container images"] >= 3000
    assert comps["oc-mirror imageset"] >= 4000
    assert comps["ISOs/DVD"] >= 5000
    assert comps["binaries/tools"] >= 600
    assert comps["other"] >= 70
    labels = {row["path"] for row in data["rows"]}
    assert {"html/pub/repos/epel", "html/pub/repos/baseos"} <= labels
    # Nothing is counted twice: the component sums fit in the stage total.
    assert sum(comps.values()) <= data["total_bytes"] + 65536


def test_missing_paths_are_harmless_and_read_only(tmp_path: Path) -> None:
    result = _run(str(tmp_path / "absent"), "--dvd", str(tmp_path / "no.iso"))
    assert result.returncode == 0, result.stderr
    assert "missing" in result.stdout
    stage = tmp_path / "drive"
    _write(stage / "html/pub/repos/epel/a.rpm", 10)
    before = sorted(p.relative_to(stage) for p in stage.rglob("*"))
    first = _run(str(stage), "--json").stdout
    second = _run(str(stage), "--json").stdout
    assert first == second
    assert sorted(p.relative_to(stage) for p in stage.rglob("*")) == before
