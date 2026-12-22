"""Drive-builder collection staging: prune stale tarballs and check sha256.

collections/drive_builder/roles/btb/tasks/collections.yml is what writes
html/pub/ansible/collections on the drive. The kickstart then installs
every *.tar.gz in that directory. These tests run the real task file.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COLLECTIONS_YML = (
    ROOT
    / "collections"
    / "drive_builder"
    / "roles"
    / "btb"
    / "tasks"
    / "collections.yml"
)


def _ansible(command: str) -> str:
    found = shutil.which(command)
    return found or str(Path(sys.executable).with_name(command))


def _run_play(tmp: Path, extra: list[str], env_update: dict[str, str] | None = None):
    play = {
        "hosts": "localhost",
        "gather_facts": False,
        "tasks": [{"ansible.builtin.include_tasks": str(COLLECTIONS_YML)}],
    }
    playbook = tmp / "play.yml"
    playbook.write_text(yaml.safe_dump([play]), encoding="utf-8")
    env = os.environ.copy()
    for key in ("ANSIBLE_CONFIG", "ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_COLLECTIONS_PATHS"):
        env.pop(key, None)
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["ANSIBLE_PYTHON_INTERPRETER"] = sys.executable
    if env_update:
        env.update(env_update)
    return subprocess.run(
        [_ansible("ansible-playbook"), "-i", "localhost,", "-c", "local", str(playbook), *extra],
        cwd=str(tmp),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _tarball(path: Path, content: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return hashlib.sha256(content).hexdigest()


def _pins(*entries: tuple[str, str, str, str]) -> list[dict]:
    return [
        {"namespace": ns, "name": name, "version": ver, "sha256": sha256}
        for ns, name, ver, sha256 in entries
    ]


def _stage_dir(tmp: Path) -> Path:
    stage = tmp / "stage"
    (stage / "html" / "pub" / "ansible" / "collections").mkdir(parents=True)
    return stage


def _extra(tmp: Path, stage: Path, pins: list[dict]) -> list[str]:
    vars_file = tmp / "vars.yml"
    vars_file.write_text(
        yaml.safe_dump({"drive_stage": str(stage), "host_collections": pins}),
        encoding="utf-8",
    )
    return ["-e", f"@{vars_file}"]


def _col_dir(stage: Path) -> Path:
    return stage / "html" / "pub" / "ansible" / "collections"


def _names(stage: Path) -> set[str]:
    return {p.name for p in _col_dir(stage).glob("*.tar.gz")}


def test_collections_yml_prunes_before_it_downloads() -> None:
    text = COLLECTIONS_YML.read_text(encoding="utf-8")
    prune_at = text.index("Remove collection tarballs that are not in host_collections")
    download_at = text.index("Download host Ansible collections that are not already staged")
    assert prune_at < download_at
    assert "checksum_algorithm: sha256" in text
    assert "item.item.sha256" in text
    # The find task's arguments, not only the comment that names them.
    tasks = yaml.safe_load(text)
    finds = [task["ansible.builtin.find"] for task in tasks if "ansible.builtin.find" in task]
    assert len(finds) == 1, finds
    assert finds[0]["patterns"] == "*.tar.gz"
    assert finds[0]["file_type"] == "any"


def test_prune_removes_a_stale_tarball_and_keeps_the_pinned_ones(tmp_path: Path) -> None:
    stage = _stage_dir(tmp_path)
    keep = _col_dir(stage) / "community-general-8.3.0.tar.gz"
    other = _col_dir(stage) / "ansible-posix-1.5.4.tar.gz"
    stale = _col_dir(stage) / "community-general-9.5.13.tar.gz"
    also_stale = _col_dir(stage) / "kubernetes-core-6.5.0.tar.gz"
    keep_sha = _tarball(keep, b"pinned general")
    other_sha = _tarball(other, b"pinned posix")
    _tarball(stale, b"old general")
    _tarball(also_stale, b"old k8s")
    (_col_dir(stage) / "requirements.yml").write_text("keep-me\n", encoding="utf-8")
    pins = _pins(
        ("community", "general", "8.3.0", keep_sha),
        ("ansible", "posix", "1.5.4", other_sha),
    )
    result = _run_play(tmp_path, _extra(tmp_path, stage, pins))
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert _names(stage) == {"community-general-8.3.0.tar.gz", "ansible-posix-1.5.4.tar.gz"}
    assert keep.read_bytes() == b"pinned general"
    assert other.read_bytes() == b"pinned posix"
    assert not stale.exists()
    assert not also_stale.exists()
    # requirements.yml is not a tarball and must stay.
    assert (_col_dir(stage) / "requirements.yml").is_file()
    # The prune task reports the two stale files as changed.
    assert "community-general-9.5.13.tar.gz" in output
    assert "kubernetes-core-6.5.0.tar.gz" in output


def test_a_second_prune_run_changes_nothing(tmp_path: Path) -> None:
    stage = _stage_dir(tmp_path)
    keep = _col_dir(stage) / "community-general-8.3.0.tar.gz"
    keep_sha = _tarball(keep, b"pinned general")
    pins = _pins(("community", "general", "8.3.0", keep_sha))
    first = _run_play(tmp_path, _extra(tmp_path, stage, pins))
    assert first.returncode == 0, first.stdout + first.stderr
    second = _run_play(tmp_path, _extra(tmp_path, stage, pins))
    output = second.stdout + second.stderr
    assert second.returncode == 0, output
    assert _names(stage) == {"community-general-8.3.0.tar.gz"}
    recap = [line for line in output.splitlines() if "localhost" in line and "changed=" in line]
    assert recap, output
    changed = int(re.findall(r"changed=(\d+)", recap[-1])[-1])
    # The requirements.yml rewrite is identical on a second run, so
    # nothing reports changed.
    assert changed == 0, output


def test_prune_removes_a_stale_symlink_and_directory_named_tar_gz(tmp_path: Path) -> None:
    # The kickstart glob would also see these, so the prune must.
    stage = _stage_dir(tmp_path)
    keep = _col_dir(stage) / "community-general-8.3.0.tar.gz"
    keep_sha = _tarball(keep, b"pinned general")
    target = tmp_path / "outside" / "kept-target.tar.gz"
    _tarball(target, b"do not delete the symlink target")
    stale_link = _col_dir(stage) / "community-general-9.5.13.tar.gz"
    stale_link.symlink_to(target)
    stale_dir = _col_dir(stage) / "kubernetes-core-6.5.0.tar.gz"
    stale_dir.mkdir()
    (stale_dir / "inner.txt").write_text("nope\n", encoding="utf-8")
    pins = _pins(("community", "general", "8.3.0", keep_sha))
    result = _run_play(tmp_path, _extra(tmp_path, stage, pins))
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert not stale_link.exists(follow_symlinks=False)
    assert not stale_dir.exists()
    assert keep.read_bytes() == b"pinned general"
    assert target.read_bytes() == b"do not delete the symlink target"


def test_prune_removes_a_symlink_to_a_directory_and_a_directory_with_an_outward_link(
    tmp_path: Path,
) -> None:
    stage = _stage_dir(tmp_path)
    keep = _col_dir(stage) / "community-general-8.3.0.tar.gz"
    keep_sha = _tarball(keep, b"pinned general")
    outside = tmp_path / "outside"
    outside_dir = outside / "precious-dir"
    outside_dir.mkdir(parents=True)
    (outside_dir / "precious.txt").write_text("keep\n", encoding="utf-8")
    outside_file = outside / "precious-file.txt"
    outside_file.write_text("keep too\n", encoding="utf-8")
    # A symlink with a stale name that points at a directory.
    link_to_dir = _col_dir(stage) / "community-general-9.5.13.tar.gz"
    link_to_dir.symlink_to(outside_dir, target_is_directory=True)
    # A real directory with a stale name whose contents link outward.
    stale_dir = _col_dir(stage) / "kubernetes-core-6.5.0.tar.gz"
    (stale_dir / "nested").mkdir(parents=True)
    (stale_dir / "nested" / "to-dir").symlink_to(outside_dir, target_is_directory=True)
    (stale_dir / "to-file").symlink_to(outside_file)
    pins = _pins(("community", "general", "8.3.0", keep_sha))
    result = _run_play(tmp_path, _extra(tmp_path, stage, pins))
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert not link_to_dir.exists(follow_symlinks=False)
    assert not stale_dir.exists(follow_symlinks=False)
    assert _names(stage) == {"community-general-8.3.0.tar.gz"}
    # Nothing outside the collections directory was touched.
    assert (outside_dir / "precious.txt").read_text(encoding="utf-8") == "keep\n"
    assert outside_file.read_text(encoding="utf-8") == "keep too\n"


def test_a_pinned_name_that_is_a_symlink_or_directory_fails_and_says_so(tmp_path: Path) -> None:
    content = b"right bytes behind a link"
    target = tmp_path / "outside" / "real.tar.gz"
    sha = _tarball(target, content)
    pins = _pins(("community", "general", "8.3.0", sha))

    link_stage = _stage_dir(tmp_path / "link")
    (_col_dir(link_stage) / "community-general-8.3.0.tar.gz").symlink_to(target)
    result = _run_play(tmp_path, _extra(tmp_path, link_stage, pins))
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "community-general-8.3.0.tar.gz is a symlink;" in output
    assert "a symlink or directory is never accepted" in output
    assert target.read_bytes() == content

    # --check, so the download task (which treats a directory as absent)
    # does not reach Galaxy. The assert still runs on an entry that exists.
    dir_stage = _stage_dir(tmp_path / "dir")
    (_col_dir(dir_stage) / "community-general-8.3.0.tar.gz").mkdir()
    result = _run_play(tmp_path, _extra(tmp_path, dir_stage, pins) + ["--check"])
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "community-general-8.3.0.tar.gz is a directory;" in output


def test_a_missing_or_empty_collections_dir_is_ok_in_check_mode(tmp_path: Path) -> None:
    pins = _pins(("community", "general", "8.3.0", "0" * 64))
    missing = tmp_path / "missing-stage"
    result = _run_play(tmp_path, _extra(tmp_path, missing, pins) + ["--check"])
    assert result.returncode == 0, result.stdout + result.stderr
    empty = _stage_dir(tmp_path / "empty")
    result = _run_play(tmp_path, _extra(tmp_path, empty, pins) + ["--check"])
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_sha256_mismatch_fails(tmp_path: Path) -> None:
    stage = _stage_dir(tmp_path)
    keep = _col_dir(stage) / "community-general-8.3.0.tar.gz"
    _tarball(keep, b"tampered tarball")
    pins = _pins(("community", "general", "8.3.0", "0" * 64))
    result = _run_play(tmp_path, _extra(tmp_path, stage, pins))
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "not the pin" in output
    assert "0" * 64 in output
    assert "collections/ community-general-8.3.0.tar.gz" not in output
    assert "community-general-8.3.0.tar.gz is a file;" in output
    assert "If the entry is present" in output
    # Fail closed: the tampered file is still there, not replaced.
    assert keep.read_bytes() == b"tampered tarball"


def test_check_mode_reports_a_stale_tarball_and_does_not_remove_it(tmp_path: Path) -> None:
    stage = _stage_dir(tmp_path)
    keep = _col_dir(stage) / "community-general-8.3.0.tar.gz"
    stale = _col_dir(stage) / "community-general-9.5.13.tar.gz"
    keep_sha = _tarball(keep, b"pinned general")
    _tarball(stale, b"old general")
    pins = _pins(("community", "general", "8.3.0", keep_sha))
    result = _run_play(tmp_path, _extra(tmp_path, stage, pins) + ["--check"])
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert stale.exists()
    assert keep.exists()
    assert "community-general-9.5.13.tar.gz" in output
