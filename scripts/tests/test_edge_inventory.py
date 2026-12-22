"""The baked edge inventory lists the first-boot groups."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOSTS = ROOT / "collections" / "edge_host" / "hosts.yml"
CONFIG = ROOT / "collections" / "edge_host" / "ansible.cfg"
GROUPS = (
    "seed",
    "mirror_registry_pickup",
    "central_mirror_registry",
    "edge_mirror_registry",
    "automation_hub",
    "ocp_operators",
)


def _inventory(path: Path) -> dict:
    env = os.environ.copy()
    env["ANSIBLE_CONFIG"] = str(CONFIG)
    result = subprocess.run(
        ["ansible-inventory", "-i", str(path), "--list"],
        check=False,
        text=True,
        capture_output=True,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_repo_seed_inventory_lists_the_edge_groups() -> None:
    listed = _inventory(HOSTS)
    for name in GROUPS:
        assert name in listed, name
    edge = listed["edge_mirror_registry"]["hosts"]
    assert edge == ["edge"]
    hostvars = listed["_meta"]["hostvars"]["edge"]
    assert "ansible_connection" not in hostvars
    assert "ansible_remote_tmp" not in hostvars
    assert hostvars["ansible_host"] == "192.0.2.14"
    assert "edge" in listed["ocp_operators"]["hosts"]
    text = HOSTS.read_text(encoding="utf-8")
    assert "192.0.2.0/24" in text
    assert "WARNING" in text
