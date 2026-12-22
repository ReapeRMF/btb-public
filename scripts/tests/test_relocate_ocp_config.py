"""The configurator relocate helper runs against temporary trees."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "relocate-ocp-config.sh"


def _script(media: Path, sysimage: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), str(media), str(sysimage)],
        text=True,
        capture_output=True,
        check=False,
    )


def _tree(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; relocate_ocp_config_tree "$2"',
            "_",
            str(SCRIPT),
            str(root),
        ],
        text=True,
        capture_output=True,
        check=False,
    )


def test_no_rpm_is_success(tmp_path: Path) -> None:
    media = tmp_path / "media"
    (media / "ocp-rpms").mkdir(parents=True)
    sysimage = tmp_path / "sys"
    sysimage.mkdir()
    result = _script(media, sysimage)
    assert result.returncode == 0, result.stderr
    assert "No configurator RPM on the install media." in result.stdout
    assert not (sysimage / "var" / "ocp-config").exists()


def test_two_rpms_and_an_unreadable_rpm_fail(tmp_path: Path) -> None:
    media = tmp_path / "media"
    rpms = media / "ocp-rpms"
    rpms.mkdir(parents=True)
    sysimage = tmp_path / "sys"
    sysimage.mkdir()
    (rpms / "ocp-configurator-a.rpm").write_bytes(b"not-an-rpm")
    one = _script(media, sysimage)
    assert one.returncode == 1
    assert "unreadable" in one.stderr
    (rpms / "ocp-configurator-b.rpm").write_bytes(b"also-not")
    two = _script(media, sysimage)
    assert two.returncode == 1
    assert "more than one configurator RPM" in two.stderr


def test_one_profile_keeps_extra_children_and_a_second_run_is_stable(tmp_path: Path) -> None:
    root = tmp_path / "var" / "ocp-config"
    tree = root / "ocp" / "dev" / "only"
    (tree / "infra").mkdir(parents=True)
    (tree / "infra" / "global_vars.yaml").write_text("network: {}\n")
    (tree / "imageset").mkdir()
    (tree / "cluster-install").mkdir()
    (tree / "docs").mkdir()
    (tree / "docs" / "note.txt").write_text("keep\n")
    moved = _tree(root)
    assert moved.returncode == 0, moved.stderr
    assert (root / "infra" / "global_vars.yaml").is_file()
    assert (root / "imageset").is_dir()
    assert (root / "cluster-install").is_dir()
    assert (root / "docs" / "note.txt").read_text() == "keep\n"
    assert not (root / "ocp").exists()
    again = _tree(root)
    assert again.returncode == 0, again.stderr
    assert (root / "docs" / "note.txt").read_text() == "keep\n"


def test_two_profile_trees_fail(tmp_path: Path) -> None:
    root = tmp_path / "var" / "ocp-config"
    (root / "ocp" / "dev" / "one" / "infra").mkdir(parents=True)
    (root / "ocp" / "dev" / "two" / "infra").mkdir(parents=True)
    result = _tree(root)
    assert result.returncode == 1
    assert "more than one profile tree" in result.stderr


def test_empty_dev_directory_is_removed(tmp_path: Path) -> None:
    root = tmp_path / "var" / "ocp-config"
    (root / "ocp" / "dev").mkdir(parents=True)
    result = _tree(root)
    assert result.returncode == 0, result.stderr
    assert not (root / "ocp").exists()
