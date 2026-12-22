"""Audit #6, #12, #14: long output goes to a log, oc-mirror does not
relabel its volumes, and assemble checks every pinned release."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
TASKS = ROOT / "collections" / "drive_builder" / "roles" / "btb" / "tasks"
RUN_LOGGED = ROOT / "scripts" / "run-logged.sh"


def _tasks(name: str) -> list[dict]:
    return yaml.safe_load((TASKS / name).read_text(encoding="utf-8"))


def _walk(tasks):
    for task in tasks:
        yield task
        for key in ("block", "rescue", "always"):
            if key in task:
                yield from _walk(task[key])


def _task(name: str, prefix: str) -> dict:
    return next(t for t in _walk(_tasks(name)) if str(t.get("name", "")).startswith(prefix))


def test_run_logged_tees_output_and_keeps_the_status(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "step.log"
    result = subprocess.run(
        ["bash", str(RUN_LOGGED), str(log), "--", "bash", "-c", "echo out; echo err >&2; exit 7"],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 7
    assert "out" in result.stdout and "err" in result.stdout
    text = log.read_text(encoding="utf-8")
    assert "out" in text and "err" in text and "== exit 7" in text
    again = subprocess.run(["bash", str(RUN_LOGGED), str(log), "--", "true"], check=False)
    assert again.returncode == 0
    assert log.read_text(encoding="utf-8").count("== exit") == 2


def test_run_logged_private_log_is_0600(tmp_path: Path) -> None:
    log = tmp_path / "ui-build.log"
    subprocess.run(["bash", str(RUN_LOGGED), str(log), "--private", "--", "true"], check=True)
    assert stat.S_IMODE(log.stat().st_mode) == 0o600


def test_run_logged_needs_the_separator(tmp_path: Path) -> None:
    result = subprocess.run(["bash", str(RUN_LOGGED), str(tmp_path / "x.log"), "true"], capture_output=True, check=False)
    assert result.returncode == 2


def test_oc_mirror_is_logged_not_hidden_and_not_relabeled() -> None:
    task = _task("imageset.yml", "Mirror each release with oc-mirror v2")
    argv = task["ansible.builtin.command"]["argv"]
    assert task.get("no_log") is not True
    assert argv[1].endswith("/scripts/run-logged.sh")
    assert argv[2].endswith("/logs/oc-mirror-{{ item.version }}.log")
    assert "label=disable" in argv
    volumes = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--volume"]
    assert len(volumes) == 5
    for volume in volumes:
        assert not volume.endswith((":Z", ",Z", ":z", ",z")), volume
    # The retries that resume from the cache are unchanged.
    assert task["retries"] == 3 and task["delay"] == 45


def test_ui_build_stays_no_log_but_writes_a_private_log() -> None:
    block = _task("build_images.yml", "Build the airgap UI image and remove the plaintext pull secret")
    assert block.get("no_log") is True
    build = _task("build_images.yml", "Build the airgap UI image and save its tar")
    argv = build["ansible.builtin.command"]["argv"]
    assert build.get("no_log") is True
    assert argv[1].endswith("/scripts/run-logged.sh")
    assert "--private" in argv
    note = _task("build_images.yml", "Say where the airgap UI build output goes")
    assert "ui-build.log" in note["ansible.builtin.debug"]["msg"]


def test_assemble_checks_every_pinned_release() -> None:
    text = (TASKS / "assemble.yml").read_text(encoding="utf-8")
    assert "imageset/4.20.36" not in text
    check = _task("assemble.yml", "Check the staged imageset archive for each release")
    assert check["loop"] == "{{ btb_assemble_releases }}"
    read = _task("assemble.yml", "Read the pinned OpenShift releases")
    assert read["ansible.builtin.command"]["argv"][-1] == "--pinned-releases"


def test_kickstart_imageset_version_matches_ks_cfg() -> None:
    defaults = yaml.safe_load((TASKS.parent / "defaults" / "main.yml").read_text(encoding="utf-8"))
    version = defaults["btb_kickstart_imageset_version"]
    ks = (ROOT / "payload" / "ks.cfg").read_text(encoding="utf-8")
    assert f"imageset_tar=$src/imageset/{version}/mirror_000001.tar" in ks


def _versions(tmp_path: Path, releases: str) -> subprocess.CompletedProcess[str]:
    fake = tmp_path / "repo"
    (fake / "scripts").mkdir(parents=True)
    (fake / "pins").mkdir()
    (fake / "scripts" / "versions.py").write_bytes((ROOT / "scripts" / "versions.py").read_bytes())
    (fake / "pins" / "catalog.yml").write_text("{}\n", encoding="utf-8")
    (fake / "pins" / "versions.yml").write_text(f"openshift_releases:\n{releases}", encoding="utf-8")
    env = os.environ.copy()
    # No network: a proxy that does not exist would make any fetch fail.
    env["https_proxy"] = env["http_proxy"] = "http://192.0.2.1:9"
    return subprocess.run(
        [sys.executable, str(fake / "scripts" / "versions.py"), "--pinned-releases"],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def test_pinned_releases_reads_offline(tmp_path: Path) -> None:
    result = _versions(tmp_path, '  - version: "4.20.36"\n  - version: "4.21.1"\n')
    assert result.returncode == 0, result.stderr
    assert yaml.safe_load(result.stdout) == ["4.20.36", "4.21.1"]


def test_pinned_releases_refuses_latest(tmp_path: Path) -> None:
    result = _versions(tmp_path, "  - version: latest\n")
    assert result.returncode == 1
    assert "Assemble runs offline" in result.stderr


def test_ui_build_failure_names_the_log_after_cleanup(tmp_path: Path) -> None:
    """Run the real UI block with a failing build script."""
    tasks = yaml.safe_load(
        (ROOT / "collections/drive_builder/roles/btb/tasks/build_images.yml").read_text(encoding="utf-8")
    )
    ui = next(t for t in tasks if t.get("name") == "Build the airgap UI image and remove the plaintext pull secret")
    ui = dict(ui)
    ui.pop("when", None)
    ui_src = tmp_path / "ui"
    ui_src.mkdir()
    (ui_src / "airgap-build-bundle.sh").write_text("#!/bin/bash\necho boom >&2\nexit 7\n", encoding="utf-8")
    cache = tmp_path / "cache"
    cache.mkdir()
    play = tmp_path / "play.yml"
    play.write_text(
        yaml.safe_dump([{
            "hosts": "localhost",
            "gather_facts": False,
            "vars": {
                "btb_root": str(ROOT),
                "airgap_ui_src": str(ui_src),
                "cache_dir": str(cache),
                "drive_stage": str(cache / "drive"),
                "pull_secret_file": str(tmp_path / "no-secret.json"),
            },
            "tasks": [ui],
        }]),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PATH"] = env["PATH"] + os.pathsep + "/usr/bin:/bin"
    result = subprocess.run(
        ["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
        text=True, capture_output=True, check=False, env=env, cwd=tmp_path, timeout=180,
    )
    out = result.stdout + result.stderr
    assert result.returncode != 0
    assert "The airgap UI build failed. Read" in out
    assert "ui-build.log" in out
    # The block's own failure is censored; the rescue message is not.
    rescue_at = out.index("TASK [Say where to read the failed airgap UI build]")
    assert "censored" not in out[rescue_at:]
    assert out.index("TASK [Remove the plaintext pull secret from the UI source tree]") > rescue_at
    assert "rescued=1" in out
