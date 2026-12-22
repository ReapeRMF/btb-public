"""Audit #3 and #4: fetch checks tools, the DVD, digests, and disk space
before it downloads anything."""
from __future__ import annotations

import pytest
import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "fetch_preflight.py"
ROLE = ROOT / "collections" / "drive_builder" / "roles" / "btb"
DIGEST = "sha256:" + "a" * 64


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )


def _path_with(tmp_path: Path, names: dict[str, str]) -> dict[str, str]:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for name, body in names.items():
        stub = bindir / name
        stub.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        stub.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir)
    return env


def test_tools_lists_every_missing_command(tmp_path: Path) -> None:
    env = _path_with(tmp_path, {"podman": "exit 0"})
    result = _run("tools", "--require", "podman", "gpg", "rpm", env=env)
    assert result.returncode == 1
    assert "not on PATH: gpg, rpm." in result.stderr
    assert "Nothing was downloaded." in result.stderr


def test_tools_probes_dnf_reposync(tmp_path: Path) -> None:
    env = _path_with(tmp_path, {"dnf": '[ "$1" = reposync ] && exit 1; exit 0'})
    result = _run("tools", "--dnf-reposync", "--require", "dnf", env=env)
    assert result.returncode == 1
    assert "dnf reposync (dnf-plugins-core)" in result.stderr
    env = _path_with(tmp_path, {"dnf": "exit 0"})
    assert _run("tools", "--dnf-reposync", "--require", "dnf", env=env).returncode == 0


def test_dvd_not_needed_when_appstream_is_synced(tmp_path: Path) -> None:
    marker = tmp_path / ".btb-reposync-ok"
    marker.write_text("packages=1\n", encoding="utf-8")
    result = _run("dvd", "--appstream-marker", str(marker), "--cert-count", "0", "--dvd", str(tmp_path / "none.iso"))
    assert result.returncode == 0, result.stderr


def test_dvd_not_needed_with_one_certificate(tmp_path: Path) -> None:
    result = _run("dvd", "--appstream-marker", str(tmp_path / "m"), "--cert-count", "1", "--dvd", str(tmp_path / "none.iso"))
    assert result.returncode == 0, result.stderr


def test_dvd_and_xorriso_required_without_appstream(tmp_path: Path) -> None:
    env = _path_with(tmp_path, {})
    result = _run(
        "dvd", "--appstream-marker", str(tmp_path / "m"), "--cert-count", "0", "--dvd", str(tmp_path / "none.iso"),
        env=env,
    )
    assert result.returncode == 1
    assert "is not a RHEL Binary DVD" in result.stderr
    assert "xorriso is not on PATH" in result.stderr
    dvd = tmp_path / "rhel.iso"
    dvd.write_bytes(b"x")
    env = _path_with(tmp_path, {"xorriso": "exit 0"})
    result = _run("dvd", "--appstream-marker", str(tmp_path / "m"), "--cert-count", "2", "--dvd", str(dvd), env=env)
    assert result.returncode == 0, result.stderr


def test_digests_lists_every_missing_image(tmp_path: Path) -> None:
    digests = tmp_path / "image-digests.txt"
    digests.write_text(f"# comment\nquay.io/example/a:1 {DIGEST}\nquay.io/example/bad:1 sha256:xyz\n", encoding="utf-8")
    result = _run(
        "digests", "--digests", str(digests), "--ref",
        "quay.io/example/a:1", "registry.redhat.io/example/b:1", "registry.redhat.io/example/c:1",
        "quay.io/example/bad:1",
    )
    assert result.returncode == 1
    assert "2 pinned image(s) have no digest" in result.stderr
    assert "registry.redhat.io/example/b:1" in result.stderr
    assert "registry.redhat.io/example/c:1" in result.stderr
    assert "1 pinned image(s) have a malformed digest" in result.stderr
    assert "./btb site.yml" in result.stderr
    ok = _run("digests", "--digests", str(digests), "--ref", "quay.io/example/a:1")
    assert ok.returncode == 0, ok.stderr


def test_digests_missing_file(tmp_path: Path) -> None:
    result = _run("digests", "--digests", str(tmp_path / "none.txt"), "--ref", "x")
    assert result.returncode == 1
    assert "is missing" in result.stderr


def _free_gib(path: Path) -> float:
    stat = os.statvfs(path)
    return stat.f_bavail * stat.f_frsize / 1024**3


def test_space_short_names_the_filesystem_and_override(tmp_path: Path) -> None:
    huge = _free_gib(tmp_path) + 1000
    result = _run("space", "--item", f"stage={tmp_path}/artifacts={huge}")
    assert result.returncode == 1
    assert "Not enough free space on the filesystem holding" in result.stderr
    assert "btb_fetch_space_check_enabled=false" in result.stderr


def test_space_budgets_on_one_filesystem_add_up(tmp_path: Path) -> None:
    half = _free_gib(tmp_path) * 0.6
    one = _run("space", "--item", f"a={tmp_path}/a={half}")
    assert one.returncode == 0, one.stderr
    both = _run("space", "--item", f"a={tmp_path}/a={half}", "--item", f"b={tmp_path}/b={half}")
    assert both.returncode == 1


def test_space_already_used_counts_toward_the_budget(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "blob").write_bytes(b"x" * (160 * 1024 * 1024))
    budget = 160 / 1024  # 160 MiB in GiB
    result = _run("space", "--item", f"stage={stage}={budget}")
    assert result.returncode == 0
    assert "about 0.0 GiB more" in result.stdout
    scratch = _run("space", "--item", f"tmp={stage}={budget}=-")
    assert "about 0.2 GiB more" in scratch.stdout


def test_fetch_runs_the_preflight_before_any_download() -> None:
    tasks = yaml.safe_load((ROLE / "tasks" / "fetch.yml").read_text(encoding="utf-8"))
    names = [task.get("name", "") for task in tasks]
    preflight = next(i for i, task in enumerate(tasks) if task.get("ansible.builtin.include_tasks") == "fetch_preflight.yml")
    first_download = names.index("Download each OpenShift release with its RHCOS ISO")
    assert preflight < first_download
    assert preflight < names.index("Sync EPEL and the Red Hat CDN repositories")
    assert preflight < names.index("Pull, retag, and save each registry image")
    resolved = names.index("Use the resolved container pulls and Semaphore package")
    assert resolved < preflight


def _preflight_play(tmp_path: Path, pulls: list[str], space_vars: dict) -> subprocess.CompletedProcess[str]:
    btb_root = tmp_path / "repo"
    (btb_root / "scripts").mkdir(parents=True)
    (btb_root / "scripts" / "fetch_preflight.py").write_bytes(SCRIPT.read_bytes())
    (btb_root / "manifest").mkdir()
    (btb_root / "manifest" / "image-digests.txt").write_text(f"quay.io/example/a:1 {DIGEST}\n", encoding="utf-8")
    marker_dir = btb_root / "cache" / "drive" / "html" / "pub" / "repos" / "rhel-9-for-x86_64-appstream-rpms"
    marker_dir.mkdir(parents=True)
    (marker_dir / ".btb-reposync-ok").write_text("packages=1\n", encoding="utf-8")
    env = _path_with(tmp_path, {name: "exit 0" for name in ("podman", "dnf", "rpm", "gpg", "ansible-galaxy", "tar", "gzip")})
    env["PATH"] = env["PATH"] + os.pathsep + os.environ["PATH"]
    play = tmp_path / "play.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "gather_facts": False,
                    "vars": {
                        "btb_root": str(btb_root),
                        "cache_dir": str(btb_root / "cache"),
                        "drive_stage": str(btb_root / "cache" / "drive"),
                        "rhel_dvd_file": str(tmp_path / "none.iso"),
                        "btb_container_pulls": [{"pull": ref} for ref in pulls],
                        **space_vars,
                    },
                    "tasks": [
                        {
                            "name": "Preflight",
                            "ansible.builtin.include_role": {"name": "btb", "tasks_from": "fetch_preflight.yml"},
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    env["ANSIBLE_ROLES_PATH"] = str(ROLE.parent)
    return subprocess.run(
        ["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
        text=True,
        capture_output=True,
        check=False,
        env=env,
        cwd=tmp_path,
    )


def test_preflight_tasks_fail_on_a_missing_digest(tmp_path: Path) -> None:
    """Run the real task file against a fixture: the digest check stops it."""
    result = _preflight_play(
        tmp_path,
        ["quay.io/example/a:1", "registry.redhat.io/example/b:1"],
        {"btb_fetch_space_check_enabled": False},
    )
    out = result.stdout + result.stderr
    assert result.returncode != 0, out
    assert "registry.redhat.io/example/b:1" in out
    assert "1 pinned image(s) have no digest" in out
    assert "Preflight | Require the commands fetch runs" in out


def test_preflight_tasks_pass_and_show_the_space_budget(tmp_path: Path) -> None:
    result = _preflight_play(
        tmp_path,
        ["quay.io/example/a:1"],
        {
            "btb_fetch_tmp_dir": str(tmp_path),
            "btb_fetch_space_estimates_gb": {"stage": 0.01, "oc_mirror_cache": 0.01, "podman_storage": 0.01, "tmp": 0.01},
        },
    )
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert "stage (" in out
    assert "oc-mirror cache (" in out
    assert "temporary downloads (" in out


def test_preflight_space_failure_is_reported(tmp_path: Path) -> None:
    result = _preflight_play(
        tmp_path,
        ["quay.io/example/a:1"],
        {
            "btb_fetch_tmp_dir": str(tmp_path),
            "btb_fetch_space_estimates_gb": {"stage": 1000000, "oc_mirror_cache": 1, "podman_storage": 1, "tmp": 1},
        },
    )
    out = result.stdout + result.stderr
    assert result.returncode != 0, out
    assert "Not enough free space" in out


def test_partial_estimates_override_keeps_the_other_defaults(tmp_path: Path) -> None:
    result = _preflight_play(
        tmp_path,
        ["quay.io/example/a:1"],
        {"btb_fetch_space_check_enabled": True, "btb_fetch_space_estimates_gb": {"stage": 1}},
    )
    # The space script prints each budget whether or not the host has room,
    # and a failed command still reports its stdout and stderr. Assert the
    # budgets, not the exit code, so a runner with little free space (CI has
    # about 14 GiB on /tmp, less than the 100 GiB oc-mirror default) passes.
    out = result.stdout + result.stderr
    assert "has no attribute" not in out
    assert "Preflight | Check free disk space against the estimates" in out
    assert "of a 1.0 GiB estimate" in out
    assert "of a 100.0 GiB estimate" in out
    assert "of a 4.0 GiB estimate" in out
    if result.returncode != 0:
        assert "Not enough free space" in out, out


def test_default_estimates_match_the_built_in_copy() -> None:
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text(encoding="utf-8"))
    assert defaults["btb_fetch_space_estimates_gb"] == defaults["btb_fetch_space_estimates_default_gb"]


@pytest.mark.parametrize(
    "spec,needle",
    [
        ("stage=/srv/a=b/artifacts=300", None),
        ("stage=/srv/artifacts=big", "btb_fetch_space_estimates_gb.stage must be a number of GiB, not 'big'"),
        ("oc-mirror cache=/c=lots", "btb_fetch_space_estimates_gb.oc_mirror_cache must be a number of GiB"),
        ("stage=/srv/artifacts=-5", "must be a number of GiB"),
        ("nonsense", "bad --item"),
    ],
)
def test_space_item_parsing(spec: str, needle: str | None) -> None:
    result = _run("space", "--item", spec)
    output = result.stdout + result.stderr
    if needle is None:
        assert result.returncode in (0, 1), output
        assert "bad --item" not in output and "must be a number" not in output
        assert "Traceback" not in output
    else:
        assert result.returncode == 1, output
        assert needle in output
        assert "Traceback" not in output
