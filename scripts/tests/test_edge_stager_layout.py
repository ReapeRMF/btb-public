"""The stager installs the flat edge Ansible tree."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
MANIFEST = ROOT / "scripts" / "oemdrv-manifest.sh"

PRESENT = (
    "ansible/ansible.cfg",
    "ansible/hosts.yml",
    "ansible/group_vars/all/site.yml",
    "ansible/group_vars/all/edge_vars.yaml",
    "ansible/group_vars/all/versions.yml",
    "ansible/host_vars/edge.yaml",
    "ansible/playbooks/edge-mirror-registry.yaml",
    "ansible/playbooks/ee-hosts.ini",
    "ansible/roles",
)
ABSENT = (
    "ansible/playbooks/group_vars",
    "ansible/playbooks/host_vars",
    "ansible/playbooks/hosts",
    "ansible/group_vars/all.yaml",
    "ansible/group_vars/all/profile.yaml",
)
FORBIDDEN = (
    "playbooks/group_vars",
    "playbooks/hosts",
    "ed" + "m-v" + "100-" + "D",
    "CONFIG" + "_PROFILE",
)


def _stage(dest: Path) -> None:
    dest.mkdir()
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    )


def test_staged_tree_is_flat_and_idempotent(tmp_path: Path) -> None:
    dest = tmp_path / "oem"
    _stage(dest)
    for rel in PRESENT:
        assert (dest / rel).exists(), rel
    for rel in ABSENT:
        assert not (dest / rel).exists(), rel
    pins = dest / "ansible/group_vars/all/versions.yml"
    assert pins.is_file()
    assert not pins.is_symlink()
    assert pins.read_bytes() == (ROOT / "pins" / "versions.yml").read_bytes()
    for rel in ("ansible/ansible.cfg", "ansible/hosts.yml"):
        mode = stat.S_IMODE((dest / rel).stat().st_mode)
        assert mode == 0o644, (rel, oct(mode))
    blob = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in dest.rglob("*")
        if path.is_file() and not path.is_symlink()
    )
    for needle in FORBIDDEN:
        assert needle not in blob, needle
    first = subprocess.run(
        ["bash", str(MANIFEST), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    )
    second = subprocess.run(
        ["bash", str(MANIFEST), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    assert first == second


def test_refresh_drops_a_stale_nested_inventory(tmp_path: Path) -> None:
    dest = tmp_path / "oem"
    _stage(dest)
    nested = dest / "ansible/playbooks/group_vars/all"
    nested.mkdir(parents=True)
    (nested / "stale.yaml").write_text("old: true\n", encoding="utf-8")
    (dest / "ansible/playbooks/hosts").write_text("[old]\nold\n", encoding="utf-8")
    host_vars = dest / "ansible/playbooks/host_vars"
    host_vars.mkdir()
    (host_vars / "edge.yaml").write_text("old: true\n", encoding="utf-8")
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest), "--refresh"],
        check=True,
        text=True,
        capture_output=True,
    )
    for rel in ABSENT:
        assert not (dest / rel).exists(), rel
    for rel in PRESENT:
        assert (dest / rel).exists(), rel
    first = subprocess.run(
        ["bash", str(MANIFEST), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest), "--refresh"],
        check=True,
        text=True,
        capture_output=True,
    )
    second = subprocess.run(
        ["bash", str(MANIFEST), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    assert first == second
