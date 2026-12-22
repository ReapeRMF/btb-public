"""Audit #9 and #13: the discovery build uses the in-repo hw_discovery role
and checks for containers.podman, and a saved image this project builds is
rebuilt when what built it changed."""
from __future__ import annotations

import io
import json
import shutil
import shlex
import pytest
import os
import subprocess
import sys
import tarfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build_inputs.py"
ROLE = ROOT / "collections" / "drive_builder" / "roles" / "btb"
TASKS = ROLE / "tasks"


def _tool(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *args], text=True,
                          capture_output=True, check=False)


def _tree(base: Path) -> Path:
    ctx = base / "ctx"
    ctx.mkdir(parents=True)
    (ctx / "Containerfile").write_text("FROM example@sha256:00\n", encoding="utf-8")
    (ctx / "app.sh").write_text("echo hi\n", encoding="utf-8")
    return ctx


def test_write_then_check_matches(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    stamp = tmp_path / "a.tar.inputs"
    assert _tool("write", "--stamp", str(stamp), str(ctx), "release=stream9").returncode == 0
    result = _tool("check", "--stamp", str(stamp), str(ctx), "release=stream9")
    assert result.returncode == 0, result.stdout
    assert "unchanged" in result.stdout


def test_missing_stamp_records_the_current_inputs_without_a_rebuild(tmp_path: Path) -> None:
    """First run: images saved before records existed count as up to date."""
    ctx = _tree(tmp_path)
    stamp = tmp_path / "a.tar.inputs"
    result = _tool("check", "--stamp", str(stamp), str(ctx))
    assert result.returncode == 0, result.stdout
    assert "adopted" in result.stdout
    assert "rebuild" not in result.stdout
    assert stamp.read_text(encoding="utf-8").startswith("sha256 ")
    # The adopted record matches, and a later change still rebuilds.
    assert _tool("check", "--stamp", str(stamp), str(ctx)).returncode == 0
    (ctx / "Containerfile").write_text("FROM example@sha256:11\\n", encoding="utf-8")
    changed = _tool("check", "--stamp", str(stamp), str(ctx))
    assert changed.returncode == 1
    assert f"changed {ctx}" in changed.stdout


def test_missing_stamp_with_a_missing_input_is_an_error_and_writes_nothing(tmp_path: Path) -> None:
    stamp = tmp_path / "a.tar.inputs"
    result = _tool("check", "--stamp", str(stamp), str(tmp_path / "gone"))
    assert result.returncode == 2
    assert not stamp.exists()


def test_missing_stamp_with_dry_run_writes_nothing(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    stamp = tmp_path / "records" / "a.tar.inputs"
    result = _tool("check", "--dry-run", "--stamp", str(stamp), str(ctx))
    assert result.returncode == 0, result.stdout
    assert "would adopt" in result.stdout
    assert not stamp.exists()
    assert not stamp.parent.exists(), "--dry-run must not create the records directory"
    # Other --dry-run checks never write either.
    _tool("write", "--stamp", str(stamp), str(ctx))
    before = stamp.read_bytes()
    assert _tool("check", "--dry-run", "--stamp", str(stamp), str(ctx)).returncode == 0
    (ctx / "Containerfile").write_text("FROM example@sha256:11\n", encoding="utf-8")
    assert _tool("check", "--dry-run", "--stamp", str(stamp), str(ctx)).returncode == 1
    assert stamp.read_bytes() == before
    gone = tmp_path / "b.tar.inputs"
    assert _tool("check", "--dry-run", "--stamp", str(gone), str(tmp_path / "missing")).returncode == 2
    assert not gone.exists()
    assert _tool("write", "--dry-run", "--stamp", str(gone), str(ctx)).returncode == 2
    assert not gone.exists()


def test_a_changed_containerfile_names_the_input(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    stamp = tmp_path / "a.tar.inputs"
    _tool("write", "--stamp", str(stamp), str(ctx), "release=stream9")
    (ctx / "Containerfile").write_text("FROM example@sha256:11\n", encoding="utf-8")
    result = _tool("check", "--stamp", str(stamp), str(ctx), "release=stream9")
    assert result.returncode == 1
    assert f"changed {ctx}" in result.stdout
    assert "release=stream9" not in result.stdout


def test_a_changed_setting_and_mode_count(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    stamp = tmp_path / "a.tar.inputs"
    _tool("write", "--stamp", str(stamp), str(ctx), "release=stream9")
    result = _tool("check", "--stamp", str(stamp), str(ctx), "release=stream10")
    assert result.returncode == 1
    assert "changed release=stream10" in result.stdout
    assert "no longer an input release=stream9" in result.stdout
    _tool("write", "--stamp", str(stamp), str(ctx))
    (ctx / "app.sh").chmod(0o755)
    assert _tool("check", "--stamp", str(stamp), str(ctx)).returncode == 1


def test_a_missing_input_is_an_error_exit_2(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    stamp = tmp_path / "a.tar.inputs"
    _tool("write", "--stamp", str(stamp), str(ctx))
    result = _tool("check", "--stamp", str(stamp), str(tmp_path / "gone"))
    assert result.returncode == 2
    assert "error: cannot read" in result.stdout
    assert "does not exist" in result.stdout
    result = _tool("write", "--stamp", str(tmp_path / "a.tar.inputs"), str(tmp_path / "gone"))
    assert result.returncode == 2


def test_git_checkout_skips_ignored_files(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    (ctx / ".gitignore").write_text("node_modules/\ndist/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(ctx)], check=True)
    stamp = tmp_path / "ui.tar.inputs"
    _tool("write", "--stamp", str(stamp), str(ctx))
    (ctx / "node_modules").mkdir()
    (ctx / "node_modules" / "x.js").write_text("1", encoding="utf-8")
    (ctx / "dist").mkdir()
    (ctx / "dist" / "out.js").write_text("1", encoding="utf-8")
    assert _tool("check", "--stamp", str(stamp), str(ctx)).returncode == 0
    (ctx / "new.ts").write_text("export {}\n", encoding="utf-8")
    assert _tool("check", "--stamp", str(stamp), str(ctx)).returncode == 1


def test_plain_directory_skips_node_modules_and_git(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    stamp = tmp_path / "a.tar.inputs"
    _tool("write", "--stamp", str(stamp), str(ctx))
    for skipped in ("node_modules", ".git", "__pycache__"):
        (ctx / skipped).mkdir()
        (ctx / skipped / "f").write_text("1", encoding="utf-8")
    assert _tool("check", "--stamp", str(stamp), str(ctx)).returncode == 0


def _tar(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w") as tar:
        data = b"example"
        info = tarfile.TarInfo("manifest.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))


def _ready_play(tmp_path: Path, ctx: Path, enabled: bool = True, write: bool = False,
                check: bool = False) -> subprocess.CompletedProcess[str]:
    archive = "html/pub/images/example/example.tar"
    tasks = []
    if write:
        tasks.append({"name": "Stamp", "ansible.builtin.include_role": {
            "name": "btb", "tasks_from": "build_inputs_stamp.yml"}})
    tasks += [
        {"name": "Check", "ansible.builtin.include_role": {"name": "btb", "tasks_from": "archive_ready.yml"}},
        {"name": "Show", "ansible.builtin.debug": {"msg": "READY={{ btb_archive_ready }}"}},
    ]
    play = tmp_path / "play.yml"
    play.write_text(yaml.safe_dump([{
        "hosts": "localhost",
        "gather_facts": False,
        "vars": {
            "btb_root": str(ROOT),
            "cache_dir": str(tmp_path / "cache"),
            "drive_stage": str(tmp_path / "cache" / "drive"),
            "archive_list": [archive],
            "archive_inputs": [str(ctx), "release=stream9"],
            "btb_build_inputs_check_enabled": enabled,
        },
        "tasks": tasks,
    }]), encoding="utf-8")
    _tar(tmp_path / "cache" / "drive" / archive)
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(ROLE.parent)
    env["ANSIBLE_LOCAL_TMP"] = str(tmp_path / "atmp")
    args = ["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)]
    if check:
        args.append("--check")
    return subprocess.run(args, text=True, capture_output=True, check=False, env=env, cwd=tmp_path,
                          timeout=180)


def test_archive_ready_check_mode_does_not_write_the_adoption_record(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    stamp = tmp_path / "cache" / "build-inputs" / "html__pub__images__example__example.tar.inputs"
    result = _ready_play(tmp_path, ctx, check=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "READY=True" in result.stdout, result.stdout
    assert not stamp.exists(), "--check must not write the adoption record"
    # A real run then adopts and writes it.
    real = _ready_play(tmp_path, ctx)
    assert "READY=True" in real.stdout, real.stdout
    assert stamp.read_text(encoding="utf-8").startswith("sha256 ")


def test_archive_ready_rebuilds_when_inputs_change(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    first = _ready_play(tmp_path, ctx)
    assert first.returncode == 0, first.stdout + first.stderr
    # No record yet: the complete archive is adopted, not rebuilt.
    assert "READY=True" in first.stdout, first.stdout
    # The check prints "adopted" on stdout; the play shows it only for rc 1.
    stamp = tmp_path / "cache" / "build-inputs" / "html__pub__images__example__example.tar.inputs"
    assert stamp.read_text(encoding="utf-8").startswith("sha256 ")

    stamped = _ready_play(tmp_path, ctx, write=True)
    assert stamped.returncode == 0, stamped.stdout + stamped.stderr
    assert "READY=True" in stamped.stdout
    stamp = tmp_path / "cache" / "build-inputs" / "html__pub__images__example__example.tar.inputs"
    assert stamp.read_text(encoding="utf-8").startswith("sha256 ")
    beside = list((tmp_path / "cache" / "drive").rglob("*.inputs"))
    assert beside == [], "no build-input record may sit in the drive stage"

    again = _ready_play(tmp_path, ctx)
    assert "READY=True" in again.stdout, again.stdout

    (ctx / "Containerfile").write_text("FROM example@sha256:22\n", encoding="utf-8")
    changed = _ready_play(tmp_path, ctx)
    assert changed.returncode == 0, changed.stdout + changed.stderr
    assert "READY=False" in changed.stdout
    assert f"changed {ctx}" in changed.stdout


def test_archive_ready_old_rule_when_disabled(tmp_path: Path) -> None:
    ctx = _tree(tmp_path)
    result = _ready_play(tmp_path, ctx, enabled=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "READY=True" in result.stdout


def _load(name: str) -> list[dict]:
    return yaml.safe_load((TASKS / name).read_text(encoding="utf-8"))


def _flatten(tasks: list[dict]) -> list[dict]:
    out: list[dict] = []
    for task in tasks:
        out.append(task)
        for key in ("block", "rescue", "always"):
            out.extend(_flatten(task.get(key, [])))
    return out


BUILT = {
    "html/pub/images/ui/ocp-metal-ui-engine-bundle.tar": "btb_build_inputs_ui",
    "html/pub/images/hw-discovery/ipa-builder-image.tar": "btb_build_inputs_ipa_builder",
    "html/pub/images/services/bind-latest.tar": "btb_build_inputs_services",
    "html/pub/images/hw-interrogator/hw-interrogator-image.tar": "btb_build_inputs_hw_interrogator",
}


def test_every_built_archive_is_checked_and_stamped_after_its_save() -> None:
    seen_check: dict[str, int] = {}
    seen_stamp: dict[str, int] = {}
    for name in ("build_images.yml", "discovery.yml"):
        tasks = _flatten(_load(name))
        for index, task in enumerate(tasks):
            include = task.get("ansible.builtin.include_tasks")
            first = (task.get("vars") or {}).get("archive_list", [None])[0]
            if first not in BUILT:
                continue
            assert BUILT[first] in task["vars"].get("archive_inputs", ""), (name, task["name"])
            if include == "archive_ready.yml":
                seen_check[first] = seen_check.get(first, 0) + 1
            elif include == "build_inputs_stamp.yml":
                seen_stamp[first] = seen_stamp.get(first, 0) + 1
                saves = [t for t in tasks[:index] if "save" in json.dumps(t.get("ansible.builtin.command", {}))
                         or "airgap-build-bundle" in json.dumps(t)
                         or "seed_build-services" in json.dumps(t)]
                assert saves, (name, task["name"])
    assert set(seen_check) == set(BUILT)
    assert set(seen_stamp) == set(BUILT)


def test_default_inputs_exist_in_the_repo() -> None:
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text(encoding="utf-8"))
    assert defaults["btb_build_inputs_check_enabled"] is True
    for key in ("btb_build_inputs_ipa_builder", "btb_build_inputs_services"):
        for item in defaults[key]:
            assert (ROOT / item.replace("{{ btb_root }}/", "")).is_dir(), item
    hw = defaults["btb_build_inputs_hw_interrogator"]
    assert "{{ btb_root }}/build/hw-interrogator" in hw
    assert "{{ btb_hw_discovery_role_dir }}" in hw
    assert any(item.startswith("centos_stream_version=") for item in hw)


def test_discovery_uses_the_in_repo_hw_discovery_role() -> None:
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text(encoding="utf-8"))
    role_dir = defaults["btb_hw_discovery_role_dir"]
    assert role_dir == "{{ btb_root }}/collections/edge_host/roles/hw_discovery"
    assert (ROOT / "collections/edge_host/roles/hw_discovery/tasks/build-ipa.yml").is_file()
    text = (TASKS / "discovery.yml").read_text(encoding="utf-8")
    assert "ansible_src }}/roles/hw_discovery" not in text
    tasks = _flatten(_load("discovery.yml"))
    names = [t.get("name") for t in tasks]
    include = next(t for t in tasks if t.get("name") == "Build the discovery ramdisk")
    assert include["ansible.builtin.include_role"]["name"].startswith("{{ btb_hw_discovery_role_dir }}")
    check = names.index("Require the containers.podman collection for the ramdisk build")
    stop = names.index("Stop when containers.podman is not installed")
    assert check < stop < names.index("Build the discovery ramdisk")
    stop_task = tasks[stop]
    assert "collections/edge_host/requirements.yml" in stop_task["ansible.builtin.assert"]["fail_msg"]


def test_offline_ipa_repo_gpgcheck_is_unchanged() -> None:
    """#9 asked for a review of gpgcheck=0, not a change. Keep it as on main."""
    text = (ROOT / "collections/edge_host/roles/hw_discovery/tasks/build-ipa.yml").read_text(encoding="utf-8")
    assert text.count("gpgcheck=0") == 2


def _stage_copy_args() -> list[str]:
    """The rsync that copies the builder stage onto the disk (assemble)."""
    text = (ROOT / "scripts" / "assemble-drive.sh").read_text(encoding="utf-8")
    start = text.index('progress "Copying the stage onto $device. This is the long step."')
    block = text[text.index("rsync ", start):]
    block = block[:block.index('"$stage"/ "$mnt"/') + len('"$stage"/ "$mnt"/')]
    joined = block.replace("\\\n", " ")
    return shlex.split(joined)


def test_records_are_written_outside_the_stage() -> None:
    for name in ("archive_ready.yml", "build_inputs_stamp.yml"):
        text = (TASKS / name).read_text(encoding="utf-8")
        assert "cache_dir ~ '/build-inputs/'" in text, name
        assert "drive_stage ~ '/' ~ archive_list[0] ~ '.inputs'" not in text, name


@pytest.mark.skipif(shutil.which("rsync") is None, reason="rsync is not installed")
def test_assemble_stage_copy_never_puts_inputs_on_the_drive(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    (stage / "html" / "pub" / "images" / "ui").mkdir(parents=True)
    (stage / "html" / "pub" / "images" / "ui" / "ui.tar").write_bytes(b"tar")
    # A record beside an archive, as the first version of #55 wrote it.
    (stage / "html" / "pub" / "images" / "ui" / "ui.tar.inputs").write_text(
        "sha256 x\n/home/example/build-the-builder/build/x\n", encoding="utf-8")
    (stage / "build-inputs").mkdir()
    (stage / "build-inputs" / "ui.tar.inputs").write_text("sha256 y\n", encoding="utf-8")
    dest = tmp_path / "mnt"
    dest.mkdir()
    args = _stage_copy_args()
    args = [a.replace("$stage/", f"{stage}/").replace("$mnt/", f"{dest}/") for a in args]
    assert args[-2:] == [f"{stage}/", f"{dest}/"], args
    result = subprocess.run(args, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    copied = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    assert "html/pub/images/ui/ui.tar" in copied
    assert not [p for p in copied if p.endswith(".inputs")], copied


def test_an_unreadable_file_in_an_input_is_an_error_exit_2(tmp_path: Path) -> None:
    if os.getuid() == 0:
        pytest.skip("root reads mode 000 files")
    ctx = _tree(tmp_path)
    stamp = tmp_path / "a.tar.inputs"
    assert _tool("write", "--stamp", str(stamp), str(ctx)).returncode == 0
    locked = ctx / "locked"
    locked.write_text("x", encoding="utf-8")
    locked.chmod(0)
    try:
        result = _tool("check", "--stamp", str(stamp), str(ctx))
        assert result.returncode == 2, result.stdout
        assert "cannot read" in result.stdout
        assert "rebuild" not in result.stdout
    finally:
        locked.chmod(0o644)


def test_relative_record_keys_survive_a_moved_repository(tmp_path: Path) -> None:
    base = tmp_path / "repo"
    ctx = _tree(base)
    stamp = tmp_path / "a.tar.inputs"
    assert _tool("write", "--stamp", str(stamp), "--base", str(base), str(ctx)).returncode == 0
    assert " ctx" in stamp.read_text(encoding="utf-8")
    moved = tmp_path / "moved"
    base.rename(moved)
    result = _tool("check", "--stamp", str(stamp), "--base", str(moved), str(moved / "ctx"))
    assert result.returncode == 0, result.stdout


def _inputs_play(tmp_path: Path, locked: bool) -> subprocess.CompletedProcess[str]:
    archive = "html/pub/images/example/example.tar"
    _tar(tmp_path / "cache" / "drive" / archive)
    ctx = _tree(tmp_path)
    records = tmp_path / "cache" / "build-inputs"
    records.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(SCRIPT), "write", "--stamp",
                    str(records / "html__pub__images__example__example.tar.inputs"), str(ctx)], check=True)
    if locked:
        (ctx / "locked").write_text("x", encoding="utf-8")
        (ctx / "locked").chmod(0)
    play = tmp_path / "play.yml"
    play.write_text(yaml.safe_dump([{
        "hosts": "localhost",
        "gather_facts": False,
        "vars": {
            "btb_root": str(ROOT),
            "cache_dir": str(tmp_path / "cache"),
            "drive_stage": str(tmp_path / "cache" / "drive"),
            "archive_list": [archive],
            "archive_inputs": [str(ctx)],
            "btb_build_inputs_check_enabled": True,
        },
        "tasks": [
            {"name": "Check", "ansible.builtin.include_role": {"name": "btb", "tasks_from": "archive_ready.yml"}},
        ],
    }]), encoding="utf-8")
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(ROLE.parent)
    env["ANSIBLE_LOCAL_TMP"] = str(tmp_path / "atmp")
    try:
        return subprocess.run(["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
                              text=True, capture_output=True, check=False, env=env, cwd=tmp_path,
                              timeout=180)
    finally:
        if locked:
            (ctx / "locked").chmod(0o644)


def test_archive_ready_fails_the_play_when_the_checker_errors(tmp_path: Path) -> None:
    if os.getuid() == 0:
        pytest.skip("root reads mode 000 files")
    result = _inputs_play(tmp_path, locked=True)
    out = result.stdout + result.stderr
    assert result.returncode != 0, out
    assert "cannot read" in out
    assert "READY=" not in out
