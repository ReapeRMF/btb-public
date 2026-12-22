"""custom_site_role_enabled gates the optional extra hardening roles in the five edge plays.

Default false: the plays parse and run even when the optional roles are not
installed, and none of their tasks run. True: the plays run exactly the tasks
they ran before the flag existed (same tasks, same order), also when the flag
is set in group_vars or in a site overlay staged through BTB_SITE_DIR, with
no -e.

--list-tasks does not expand dynamic include_role, so the comparisons use a
test-only strategy (custom_site_role_baseline/trace_strategy) that runs the
play's control flow and records every task it reaches without running any
module that changes the machine. The stored baselines are truncated hashes
of task names from the pre-flag plays (a2689b3), never task contents.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EDGE = ROOT / "collections" / "edge_host"
PLAYS = EDGE / "playbooks"
OPTIONAL = EDGE / "roles" / "extra_roles"
PLAYBOOKS = [
    "mirror-registry-pickup.yaml",
    "semaphore-mariadb.yaml",
    "central-mirror-registry.yaml",
    "edge-mirror-registry.yaml",
    "automation-hub.yaml",
]
# Plays whose optional rhel9 roles used to be static "roles:" entries.
STATIC = {
    "mirror-registry-pickup.yaml",
    "central-mirror-registry.yaml",
    "automation-hub.yaml",
    "edge-mirror-registry.yaml",
}
IGNORE = shutil.ignore_patterns(".git", "cache", "artifacts", "reference", "__pycache__")
FLAG = "custom_site_role_enabled | default(false) | bool"
BASELINE = Path(__file__).resolve().parent / "custom_site_role_baseline"
STRATEGY = BASELINE / "trace_strategy"
MISSING_MSG = "custom_site_role_enabled is true, but the optional extra hardening roles are not installed"


def _env(**updates: str) -> dict[str, str]:
    env = os.environ.copy()
    for name in ("BTB_SITE_DIR", "BTB_SITE_WARNED", "ANSIBLE_ROLES_PATH", "ANSIBLE_CONFIG"):
        env.pop(name, None)
    env.update(updates)
    return env


def _copy_repo(dest: Path) -> Path:
    shutil.copytree(ROOT, dest, ignore=IGNORE, symlinks=True)
    return dest


def _play_args(edge: Path, play: str) -> list[str]:
    # semaphore-mariadb.yaml loads vars_files through edge_vars_file, which
    # the bundle script passes with -e on the host.
    if play == "semaphore-mariadb.yaml":
        return [
            "-e", f"global_vars_file={edge / 'group_vars/all/site.yml'}",
            "-e", f"edge_vars_file={edge / 'group_vars/all/edge_vars.yaml'}",
        ]
    return []


def _ansible(edge: Path, play: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["ansible-playbook", "-c", "local", *_play_args(edge, play), *args, f"playbooks/{play}"],
        cwd=edge,
        env=_env(ANSIBLE_CONFIG=str(edge / "ansible.cfg")),
        text=True,
        capture_output=True,
        check=False,
    )


def _stub_missing_hub_role(edge: Path) -> None:
    # automation-hub.yaml names a service role that is not in this tree
    # (a known gap, see RECONCILE.md). Stub it so the optional-role gating
    # can be checked on its own.
    stub = edge / "roles" / "ocp_infra_automation_hub" / "tasks"
    if not stub.parent.exists():
        stub.mkdir(parents=True)
        (stub / "main.yml").write_text("---\n", encoding="utf-8")


def _posix_available() -> bool:
    probe = subprocess.run(
        ["ansible-doc", "-j", "-t", "module", "ansible.posix.sysctl"],
        cwd=EDGE,
        env=_env(ANSIBLE_CONFIG=str(EDGE / "ansible.cfg")),
        text=True,
        capture_output=True,
        check=False,
    )
    # ansible-doc exits 0 even when the module is missing; it prints {} then.
    try:
        return "ansible.posix.sysctl" in json.loads(probe.stdout or "{}")
    except ValueError:
        return False


def _require_optional_roles() -> None:
    if not OPTIONAL.is_dir():
        pytest.skip("optional roles are not in this tree")
    if not _posix_available():
        pytest.skip(
            "ansible.posix is not on the collections path; install the pinned "
            "collections: ansible-galaxy collection install -r "
            "collections/edge_host/requirements.yml"
        )


def _digest(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]


def _trace(
    edge: Path,
    play: str,
    *args: str,
    out: Path,
    playbook: str | None = None,
    env: dict[str, str] | None = None,
) -> tuple[list[tuple[str, str]], str]:
    """Run a play with the tracing strategy; return (role, task name) rows and output."""
    if out.exists():
        out.unlink()
    target = playbook or f"playbooks/{play}"
    extra = [] if playbook else _play_args(edge, play)
    result = subprocess.run(
        ["ansible-playbook", "-c", "local", *extra, *args, target],
        cwd=edge,
        env=_env(
            **{
                "ANSIBLE_CONFIG": str(edge / "ansible.cfg"),
                "ANSIBLE_STRATEGY_PLUGINS": str(STRATEGY),
                "ANSIBLE_STRATEGY": "fwtrace",
                "FWTRACE_FILE": str(out),
                **(env or {}),
            }
        ),
        text=True,
        capture_output=True,
        check=False,
    )
    output = result.stdout + result.stderr
    assert out.exists(), play + output
    rows = []
    for line in out.read_text(encoding="utf-8").splitlines():
        role, name = line.split("\t", 1)
        rows.append((role, name))
    return rows, output


def _full_name(row: tuple[str, str]) -> str:
    role, name = row
    return f"{role} : {name}" if role else name


NEW_TASKS = (
    "Look for the optional extra hardening roles",
    "Require the optional extra hardening roles when custom_site_role_enabled is true",
    "Apply optional extra hardening role extra_roles/rhel9/",
)


def _without_new_tasks(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [r for r in rows if not (r[0] == "" and r[1].startswith(NEW_TASKS))]


def _runtime_baseline(play: str) -> tuple[list[str], list[bool]]:
    parts = (BASELINE / f"{play}.trace").read_text(encoding="utf-8").split()
    hashes = parts[0::2]
    optional = [flag == "1" for flag in parts[1::2]]
    return hashes, optional


def _optional_role_tasks(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [r for r in rows if r[0].startswith("extra_roles/")]


def _set_group_flag(edge: Path, value: bool) -> None:
    path = edge / "group_vars" / "all" / "components.yml"
    text = path.read_text(encoding="utf-8")
    text, n = re.subn(
        r"^custom_site_role_enabled: .*$",
        f"custom_site_role_enabled: {str(value).lower()}",
        text,
        flags=re.M,
    )
    assert n == 1
    path.write_text(text, encoding="utf-8")


# --- defaults and documentation -------------------------------------------


def test_components_default_is_false_and_documented() -> None:
    data = yaml.safe_load((EDGE / "group_vars/all/components.yml").read_text(encoding="utf-8"))
    assert data["custom_site_role_enabled"] is False
    components = (EDGE / "group_vars/all/components.yml").read_text(encoding="utf-8")
    assert "no STIG" in components
    readme = (EDGE / "README.md").read_text(encoding="utf-8")
    assert "| `custom_site_role_enabled` | `false` |" in readme
    assert "no STIG hardening" in readme


def test_noop_role_is_gone_and_unreferenced() -> None:
    assert not (EDGE / "roles" / "noop").exists()
    for play in PLAYBOOKS:
        assert "noop" not in (PLAYS / play).read_text(encoding="utf-8"), play


def test_every_optional_entry_is_gated_at_run_time() -> None:
    for play in PLAYBOOKS:
        text = (PLAYS / play).read_text(encoding="utf-8")
        assert not re.search(r"^\s+- extra_roles/", text, re.M), play
        assert FLAG in text, play
        docs = yaml.safe_load(text)
        # No parse-time role selection: the optional roles are never in roles:.
        for entry in docs[0].get("roles", []) or []:
            assert "extra_roles" not in str(entry), play
    for play in STATIC:
        text = (PLAYS / play).read_text(encoding="utf-8")
        assert "extra_roles/rhel9/{{ item }}" in text, play


# --- default false, optional roles absent ----------------------------------


def test_default_off_parses_without_optional_roles(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path / "repo")
    edge = repo / "collections" / "edge_host"
    shutil.rmtree(edge / "roles" / "extra_roles", ignore_errors=True)
    _stub_missing_hub_role(edge)
    for play in PLAYBOOKS:
        syntax = _ansible(edge, play, "--syntax-check")
        assert syntax.returncode == 0, play + syntax.stdout + syntax.stderr
        listed = _ansible(edge, play, "--list-tasks")
        assert listed.returncode == 0, play + listed.stdout + listed.stderr


def test_default_off_runs_without_optional_roles(tmp_path: Path) -> None:
    repo = _copy_repo(tmp_path / "repo")
    edge = repo / "collections" / "edge_host"
    shutil.rmtree(edge / "roles" / "extra_roles", ignore_errors=True)
    _stub_missing_hub_role(edge)
    for play in PLAYBOOKS:
        for extra in ((), ("--check",)):
            rows, output = _trace(edge, play, *extra, out=tmp_path / f"{play}{len(extra)}.trace")
            assert rows, play + output
            assert not _optional_role_tasks(rows), play
            assert MISSING_MSG not in output, play + output
            assert "was not found" not in output, play + output


def test_default_off_tasks_match_the_enabled_run_without_optional_roles(tmp_path: Path) -> None:
    # Flag off: the tasks are the flag-on tasks minus the optional-role tasks.
    # The flag-on run equals the pre-flag run (checked below), so this ties
    # the flag-off run to the pre-flag plays too. Where the flag-on trace
    # stops early (edge-mirror-registry stops inside an optional role whose
    # registered command result the trace does not produce), the flag-off
    # trace must start with that same sequence.
    _require_optional_roles()
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    _stub_missing_hub_role(edge)
    for play in PLAYBOOKS:
        on, _ = _trace(edge, play, "-e", "custom_site_role_enabled=true", out=tmp_path / f"{play}.on")
        off, _ = _trace(edge, play, out=tmp_path / f"{play}.off")
        assert not _optional_role_tasks(off), play
        expected = [
            _digest(_full_name(r)) for r in _without_new_tasks(on)
            if not r[0].startswith("extra_roles/")
        ]
        got = [_digest(_full_name(r)) for r in _without_new_tasks(off)]
        assert got[: len(expected)] == expected, play
        if play != "edge-mirror-registry.yaml":
            assert got == expected, play


# --- enabled: same tasks as before the flag --------------------------------


def _assert_matches_pre_flag(edge: Path, play: str, tmp_path: Path, *args: str) -> None:
    rows, output = _trace(edge, play, *args, out=tmp_path / f"{play}.trace")
    hashes, _ = _runtime_baseline(play)
    got = [_digest(_full_name(r)) for r in _without_new_tasks(rows)]
    assert got == hashes, play + "\n" + output[-2000:]
    if play in STATIC:
        assert _optional_role_tasks(rows), play


@pytest.mark.parametrize("play", PLAYBOOKS)
def test_enabled_with_extra_var_matches_pre_flag(play: str, tmp_path: Path) -> None:
    _require_optional_roles()
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    _stub_missing_hub_role(edge)
    _assert_matches_pre_flag(edge, play, tmp_path, "-e", "custom_site_role_enabled=true")


@pytest.mark.parametrize("play", PLAYBOOKS)
def test_enabled_from_group_vars_matches_pre_flag(play: str, tmp_path: Path) -> None:
    _require_optional_roles()
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    _stub_missing_hub_role(edge)
    _set_group_flag(edge, True)
    _assert_matches_pre_flag(edge, play, tmp_path)


@pytest.mark.parametrize("play", PLAYBOOKS)
def test_enabled_check_mode_matches_pre_flag(play: str, tmp_path: Path) -> None:
    _require_optional_roles()
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    _stub_missing_hub_role(edge)
    _set_group_flag(edge, True)
    _assert_matches_pre_flag(edge, play, tmp_path, "--check")


def test_extra_var_false_overrides_group_vars_true(tmp_path: Path) -> None:
    _require_optional_roles()
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    _stub_missing_hub_role(edge)
    _set_group_flag(edge, True)
    for play in PLAYBOOKS:
        rows, _ = _trace(edge, play, "-e", "custom_site_role_enabled=false", out=tmp_path / f"{play}.trace")
        assert not _optional_role_tasks(rows), play


# --- site overlay staged with BTB_SITE_DIR ---------------------------------


def _stage_overlay(tmp_path: Path, *, with_roles: bool, enable: bool) -> Path:
    repo = _copy_repo(tmp_path / "repo")
    site = tmp_path / "site"
    site.mkdir()
    if with_roles:
        (site / "roles").mkdir()
        shutil.copytree(OPTIONAL, site / "roles" / "extra_roles", symlinks=True)
    shutil.copytree(ROOT / "site-example" / "inventory", site / "inventory")
    # A real overlay supplies its own edge vars, without the example marker.
    shutil.copytree(ROOT / "site-example" / "edge", site / "edge")
    cluster = site / "edge" / "group_vars" / "all" / "cluster.yml"
    kept = [
        line for line in cluster.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith("btb_site_example_marker")
    ]
    cluster.write_text("\n".join(kept) + "\n", encoding="utf-8")
    if enable:
        (site / "edge" / "group_vars" / "all" / "hardening.yml").write_text(
            "---\ncustom_site_role_enabled: true\n", encoding="utf-8"
        )
    shutil.copy2(ROOT / "site-example" / "site.env", site / "site.env")
    # The public tree no longer ships the optional roles; the overlay supplies them.
    shutil.rmtree(repo / "collections" / "edge_host" / "roles" / "extra_roles", ignore_errors=True)
    dest = tmp_path / "staged"
    staged = subprocess.run(
        ["bash", str(repo / "scripts/stage-drive-payload.sh"), str(repo), str(dest)],
        cwd=repo,
        env=_env(BTB_SITE_DIR=str(site)),
        text=True,
        capture_output=True,
        check=False,
    )
    assert staged.returncode == 0, staged.stderr
    edge = dest / "ansible"
    _stub_missing_hub_role(edge)
    return edge


@pytest.mark.parametrize("play", PLAYBOOKS)
def test_enabled_from_staged_site_overlay_matches_pre_flag(play: str, tmp_path: Path) -> None:
    _require_optional_roles()
    edge = _stage_overlay(tmp_path, with_roles=True, enable=True)
    assert (edge / "roles" / "extra_roles").is_dir()
    _assert_matches_pre_flag(edge, play, tmp_path)


# --- enabled without the optional roles: clear message ---------------------


def _assert_missing_roles_message(result: subprocess.CompletedProcess[str], play: str) -> None:
    output = result.stdout + result.stderr
    assert result.returncode != 0, play + output
    assert MISSING_MSG in output, play + output
    assert "custom_site_role_enabled: false" in output, play + output
    assert "was not found" not in output, play + output


@pytest.mark.parametrize("play", PLAYBOOKS)
def test_enabled_from_group_vars_without_optional_roles_fails_clearly(play: str, tmp_path: Path) -> None:
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    shutil.rmtree(edge / "roles" / "extra_roles", ignore_errors=True)
    _stub_missing_hub_role(edge)
    _set_group_flag(edge, True)
    _assert_missing_roles_message(_ansible(edge, play), play)


@pytest.mark.parametrize("play", PLAYBOOKS)
def test_enabled_from_overlay_without_optional_roles_fails_clearly(play: str, tmp_path: Path) -> None:
    edge = _stage_overlay(tmp_path, with_roles=False, enable=True)
    assert not (edge / "roles" / "extra_roles").exists()
    _assert_missing_roles_message(_ansible(edge, play), play)


def test_enabled_without_optional_roles_fails_clearly_in_check_mode(tmp_path: Path) -> None:
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    shutil.rmtree(edge / "roles" / "extra_roles", ignore_errors=True)
    _set_group_flag(edge, True)
    _assert_missing_roles_message(_ansible(edge, "mirror-registry-pickup.yaml", "--check"), "check")



# --- semaphore bundle layout ------------------------------------------------


def _bundle(tmp_path: Path) -> Path:
    # The kickstart copies semaphore-mariadb.yaml to
    # /var/lib/semaphore-mariadb/install.yaml with roles/ beside it and sets
    # ANSIBLE_ROLES_PATH to that roles/ directory.
    bundle = tmp_path / "semaphore-mariadb"
    (bundle / "roles" / "extra_roles").mkdir(parents=True)
    (bundle / "group_vars").mkdir()
    shutil.copy2(PLAYS / "semaphore-mariadb.yaml", bundle / "install.yaml")
    for role in ("ocp_infra_mariadb", "ocp_infra_semaphore"):
        shutil.copytree(EDGE / "roles" / role, bundle / "roles" / role, symlinks=True)
    shutil.copytree(OPTIONAL / "mariadb", bundle / "roles" / "extra_roles" / "mariadb", symlinks=True)
    (bundle / "group_vars" / "all.yaml").write_text("config_root_path: /var/ocp-config\n", encoding="utf-8")
    return bundle


def _bundle_args() -> list[str]:
    return [
        "-i", "localhost,",
        "-e", f"global_vars_file={EDGE / 'group_vars/all/site.yml'}",
        "-e", f"edge_vars_file={EDGE / 'group_vars/all/edge_vars.yaml'}",
    ]


def _hashes(rows: list[tuple[str, str]]) -> list[str]:
    return [_digest(_full_name(r)) for r in _without_new_tasks(rows)]


def test_semaphore_bundle_layout_matches_edge_layout(tmp_path: Path) -> None:
    # The same play, run as install.yaml with roles/ beside it: flag on and
    # off select the same tasks as in the edge layout, and the early check
    # finds roles/extra_roles next to the play.
    _require_optional_roles()
    bundle = _bundle(tmp_path)
    # The bundle has no ansible.cfg; roles come from ANSIBLE_ROLES_PATH.
    empty_cfg = tmp_path / "empty.cfg"
    empty_cfg.write_text("[defaults]\n", encoding="utf-8")
    env = {"ANSIBLE_ROLES_PATH": str(bundle / "roles"), "ANSIBLE_CONFIG": str(empty_cfg)}
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    play = "semaphore-mariadb.yaml"
    for flag in ("true", "false"):
        b_rows, output = _trace(
            bundle, play, *_bundle_args(), "-e", f"custom_site_role_enabled={flag}",
            out=tmp_path / f"bundle.{flag}", playbook="install.yaml",
            env=env,
        )
        e_rows, _ = _trace(edge, play, "-e", f"custom_site_role_enabled={flag}", out=tmp_path / f"edge.{flag}")
        assert _hashes(b_rows) == _hashes(e_rows), (flag, output[-1500:])
        assert MISSING_MSG not in output


def test_semaphore_bundle_layout_missing_roles_fails_clearly(tmp_path: Path) -> None:
    _require_optional_roles()
    bundle = _bundle(tmp_path)
    shutil.rmtree(bundle / "roles" / "extra_roles", ignore_errors=True)
    missing = subprocess.run(
        ["ansible-playbook", "-c", "local", *_bundle_args(), "-e", "custom_site_role_enabled=true", "install.yaml"],
        cwd=bundle,
        env=_env(ANSIBLE_ROLES_PATH=str(bundle / "roles")),
        text=True, capture_output=True, check=False,
    )
    _assert_missing_roles_message(missing, "bundle")


# --- tags -------------------------------------------------------------------


TAG_FILTERS = [
    (),
    ("--tags", "extra_roles"),
    ("--skip-tags", "extra_roles"),
    ("--tags", "AC"),
    ("--tags", "mariadb"),
    ("--check", "--tags", "extra_roles"),
]


def _assert_same_selection(
    on: list[tuple[str, str]], other: list[tuple[str, str]], label: object
) -> None:
    # The flag-off run skips the optional roles, so where the flag-on trace
    # stops inside an optional role, the flag-off trace goes on. Compare the
    # flag-on sequence with the start of the other one in that case.
    a = _hashes([r for r in on if not r[0].startswith("extra_roles/")])
    b = _hashes([r for r in other if not r[0].startswith("extra_roles/")])
    if on and on[-1][0].startswith("extra_roles/"):
        assert b[: len(a)] == a, label
    else:
        assert b == a, label


@pytest.mark.parametrize("play", PLAYBOOKS)
@pytest.mark.parametrize("tags", TAG_FILTERS)
def test_tag_filters_select_the_same_tasks_with_the_flag_on_and_off(
    play: str, tags: tuple[str, ...], tmp_path: Path
) -> None:
    # Tasks outside the optional roles carry the same tags as before, so a tag
    # filter must select the same ones with the flag on (group_vars) and off.
    _require_optional_roles()
    edge = _copy_repo(tmp_path / "repo") / "collections" / "edge_host"
    _stub_missing_hub_role(edge)
    off, _ = _trace(edge, play, *tags, out=tmp_path / f"{play}.off")
    _set_group_flag(edge, True)
    on, output = _trace(edge, play, *tags, out=tmp_path / f"{play}.on")
    _assert_same_selection(on, off, (play, tags, output[-1500:]))
    if tags[-2:] == ("--tags", "extra_roles") and play != "semaphore-mariadb.yaml":
        # The optional-role tasks are still reached through --tags extra_roles,
        # as they were when the rhel9 roles were static roles: entries.
        assert _optional_role_tasks(on), (play, tags)
    if "--skip-tags" in tags:
        assert not _optional_role_tasks(on), (play, tags)
