"""The removed profile name stays out of live files."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs" / "oemdrv-contract.md"


def test_profile_name_is_absent_from_the_public_tree() -> None:
    # The old site-specific profile name is spelled in pieces so this test
    # file itself does not contain it.
    pattern = "ed" + "m-v" + "100-" + "|" + "CONFIG" + "_PROFILE"
    probe = subprocess.run(
        ["git", "grep", "-nE", pattern],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert probe.returncode == 1, probe.stdout
    assert probe.stdout == ""


def test_ansible_tree_does_not_read_the_genesis_edge_vars_copy() -> None:
    probe = subprocess.run(
        ["git", "grep", "-n", "/etc/genesis/edge_vars.yaml", "--", "collections/edge_host"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert probe.returncode == 1
    assert probe.stdout == ""
