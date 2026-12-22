"""Trimmed reposync (btb_reposync_mode: trimmed, the default) end to end.

Runs the role's reposync.yml for real through ansible-playbook with the
stub dnf, rpm and rpmkeys from test_reposync_resume.py, plus stub
createrepo_c and modifyrepo_c. The stub dnf honors includepkgs= the way
dnf does. reposync_select.yml and reposync_closure.yml run with a stub
podman that records its argv and writes what the real container would.
The real selection and closure, against CentOS Stream 9 and EPEL 9, are
recorded in docs/reposync.md.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reposync_resume import ROLES, ROOT, Rig, _ansible, _need_gpg, _ok  # noqa: E402

TOOL_STUB = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
tool = Path(sys.argv[0]).name
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps([tool] + sys.argv[1:]) + "\n")
if tool == "createrepo_c":
    repodata = Path(sys.argv[-1]) / "repodata"
    repodata.mkdir(parents=True, exist_ok=True)
    (repodata / "repomd.xml").write_text("<repomd/>")
'''

PODMAN_STUB = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(["podman"] + argv) + "\n")
if argv[:2] == ["image", "exists"] or argv[0] in ("pull", "tag"):
    sys.exit(0)
if argv[0] == "run" and "select" in argv:
    work = next(a.split(":")[0] for a in argv if a.endswith(":/work"))
    out = Path(work) / "selection"
    out.mkdir(parents=True, exist_ok=True)
    keep = os.environ.get("STUB_KEEP", "").split()
    (out / "epel.include").write_text("".join(k + "\n" for k in keep))
    (out / "selection.json").write_text(json.dumps({"mode": "trimmed", "repos": {
        "epel": {"sync": True, "kept": len(keep), "published": 9, "published_bytes": 9000}}}))
    print(f"epel: keep {len(keep)} of 9 packages")
    skipped = Path(work) / "skipped-optional.txt"
    skipped.write_text(os.environ.get("STUB_SKIPPED", "").replace("|", "\t").replace(";", "\n"))
    sys.exit(0)
if argv[0] == "run" and "closure" in argv:
    print("Closure OK: stub")
    sys.exit(int(os.environ.get("STUB_CLOSURE_RC", "0")))
sys.exit(2)
'''


class TrimRig(Rig):
    mode = "trimmed"

    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        for name in ("createrepo_c", "modifyrepo_c"):
            path = self.bin / name
            path.write_text(TOOL_STUB.replace("/usr/bin/env python3", sys.executable, 1))
            path.chmod(0o755)
        self.selection = self.cache / "trim" / "selection"

    def keep(self, *stems: str, comps: bool = True, modules: bool = False) -> None:
        self.selection.mkdir(parents=True, exist_ok=True)
        (self.selection / "epel.include").write_text("".join(s + "\n" for s in stems))
        for flag, name in ((comps, "epel.comps.xml"), (modules, "epel.modules.yaml")):
            path = self.selection / name
            if flag:
                path.write_text("<comps/>" if name.endswith("xml") else "---\n")
            elif path.exists():
                path.unlink()

    def tool_calls(self, tool: str) -> list[list[str]]:
        return [c[1:] for c in self.calls() if c and c[0] == tool]

    def set_file(self) -> Path:
        return self.repo / ".btb-reposync-set"


@pytest.fixture
def trig(tmp_path: Path) -> TrimRig:
    _need_gpg()
    return TrimRig(tmp_path)


def test_trimmed_is_the_default_and_full_is_opt_in():
    defaults = yaml.safe_load((ROLES / "btb" / "defaults" / "main.yml").read_text())
    assert defaults["btb_reposync_mode"] == "trimmed"
    assert defaults["btb_packages_extra"] == []


def test_trimmed_sync_keeps_only_the_selection_and_rebuilds_metadata(trig: TrimRig) -> None:
    trig.publish("a-1.rpm", "a-2.rpm", "b-1.rpm", "unused-1.rpm")
    trig.keep("a-2", "b-1", modules=True)
    _ok(trig.run())
    assert sorted(p.name for p in trig.repo.rglob("*.rpm")) == ["a-2.rpm", "b-1.rpm"]
    repo_file = (trig.cache / "repos" / "epel.repo").read_text()
    assert "includepkgs=a-2 b-1\n" in repo_file
    assert "gpgcheck=1" in repo_file
    sync = next(c for c in trig.calls() if c[0] == "reposync")
    assert "--download-metadata" not in sync
    assert "--gpgcheck" in sync and "--delete" in sync
    createrepo = trig.tool_calls("createrepo_c")
    assert len(createrepo) == 1
    assert "--general-compress-type=gz" in createrepo[0]
    assert createrepo[0][createrepo[0].index("--groupfile") + 1] == str(trig.selection / "epel.comps.xml")
    assert createrepo[0][-1] == str(trig.repo)
    modify = trig.tool_calls("modifyrepo_c")
    assert modify == [["--compress-type=gz", "--mdtype=modules",
                       str(trig.selection / "epel.modules.yaml"), str(trig.repo / "repodata")]]
    assert trig.marker().read_text().strip() == "packages=2"
    digest = hashlib.sha256(b"a-2\nb-1\n").hexdigest()
    assert trig.set_file().read_text().strip() == f"mode=trimmed sha256={digest}"


def test_same_selection_skips_and_a_new_selection_resyncs_and_prunes(trig: TrimRig) -> None:
    trig.publish("a-1.rpm", "a-2.rpm", "b-1.rpm")
    trig.keep("a-1", "b-1")
    _ok(trig.run())
    trig.reset_log()
    _ok(trig.run())
    assert not any(c[0] == "reposync" for c in trig.calls())
    assert trig.tool_calls("createrepo_c") == []
    # Upstream moved a to 2: the selection changes, so the marker no
    # longer vouches for the tree. a-1 is pruned and only a-2 downloads.
    trig.keep("a-2", "b-1")
    trig.reset_log()
    _ok(trig.run())
    assert trig.downloads() == ["a-2.rpm"]
    assert sorted(p.name for p in trig.repo.rglob("*.rpm")) == ["a-2.rpm", "b-1.rpm"]
    assert len(trig.tool_calls("createrepo_c")) == 1


def test_a_full_mirror_from_before_is_trimmed_in_place(trig: TrimRig) -> None:
    trig.publish("a-1.rpm", "a-2.rpm", "b-1.rpm")
    trig.repo.mkdir(parents=True)
    for name in ("a-1.rpm", "a-2.rpm", "b-1.rpm"):
        (trig.repo / name).write_text(f"signed:{name}")
    trig.marker().write_text("packages=3\n")
    kept = (trig.repo / "a-2.rpm").stat().st_ino
    trig.keep("a-2", "b-1")
    _ok(trig.run())
    assert trig.downloads() == []
    assert sorted(p.name for p in trig.repo.rglob("*.rpm")) == ["a-2.rpm", "b-1.rpm"]
    assert (trig.repo / "a-2.rpm").stat().st_ino == kept
    assert trig.marker().read_text().strip() == "packages=2"


def test_trimmed_resume_keeps_partial_work(trig: TrimRig) -> None:
    trig.publish("a-1.rpm", "b-1.rpm", "c-1.rpm", "d-1.rpm")
    trig.keep("a-1", "b-1", "c-1")
    assert trig.run(STUB_FAIL_AFTER="1").returncode != 0
    assert sorted(p.name for p in trig.repo.rglob("*.rpm")) == ["a-1.rpm"]
    assert not trig.marker().exists()
    assert trig.tool_calls("createrepo_c") == []
    trig.reset_log()
    _ok(trig.run())
    assert trig.downloads() == ["b-1.rpm", "c-1.rpm"]
    assert trig.marker().read_text().strip() == "packages=3"


def test_selection_the_repo_no_longer_publishes_stops_before_download(trig: TrimRig) -> None:
    trig.publish("a-1.rpm")
    trig.keep("a-1", "gone-1")
    result = trig.run()
    assert result.returncode != 0
    assert "publishes" in result.stdout and "1 of them now" in result.stdout
    assert not any(c[0] == "reposync" for c in trig.calls())


def test_empty_selection_is_refused(trig: TrimRig) -> None:
    trig.publish("a-1.rpm")
    trig.keep()
    result = trig.run()
    assert result.returncode != 0
    assert "keeps no package" in result.stdout


def test_full_mode_mirrors_everything_with_upstream_metadata(trig: TrimRig) -> None:
    trig.mode = "full"
    trig.publish("a-1.rpm", "a-2.rpm")
    _ok(trig.run())
    sync = next(c for c in trig.calls() if c[0] == "reposync")
    assert "--download-metadata" in sync
    assert "includepkgs" not in (trig.cache / "repos" / "epel.repo").read_text()
    assert trig.tool_calls("createrepo_c") == []
    assert sorted(p.name for p in trig.repo.rglob("*.rpm")) == ["a-1.rpm", "a-2.rpm"]
    assert trig.set_file().read_text().strip() == "mode=full"


def test_full_mode_accepts_an_old_marker_without_a_set_file(trig: TrimRig) -> None:
    trig.mode = "full"
    trig.publish("a-1.rpm")
    trig.repo.mkdir(parents=True)
    (trig.repo / "a-1.rpm").write_text("signed:a-1.rpm")
    trig.marker().write_text("packages=1\n")
    _ok(trig.run())
    assert not any(c[0] == "reposync" for c in trig.calls())


# --- reposync_select.yml and reposync_closure.yml with a stub podman ------------


def _flow(tmp: Path, mode: str, overrides: dict | None = None,
          **env: str) -> tuple[subprocess.CompletedProcess[str], TrimRig]:
    rig = TrimRig(tmp)
    podman = rig.bin / "podman"
    podman.write_text(PODMAN_STUB.replace("/usr/bin/env python3", sys.executable, 1))
    podman.chmod(0o755)
    xorriso = rig.bin / "xorriso"
    xorriso.write_text(
        f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
        "d = Path(sys.argv[-1]); d.mkdir(parents=True, exist_ok=True); (d / 'repomd.xml').write_text('x')\n")
    xorriso.chmod(0o755)
    dvd = tmp / "rhel.iso"
    dvd.write_bytes(b"iso")
    rig.publish("a-1.rpm", "b-1.rpm")
    catalog = yaml.safe_load((ROOT / "pins" / "catalog.yml").read_text())
    for repo in catalog["yum_repos"]:
        if repo["id"] == "epel":
            repo["baseurl"] = "https://mirror.example.invalid/epel"
    play_vars = yaml.safe_load((ROOT / "pins" / "packages.yml").read_text())
    play_vars.update({
            "btb_root": str(ROOT),
            "drive_stage": str(rig.stage),
            "cache_dir": str(rig.cache),
            "rhel_dvd_file": str(dvd),
            "btb_reposync_mode": mode,
            "btb_packages_extra": ["htop"],
            "btb_package_floors": {"ansible-core": "2.14.18"},
            "yum_repos": catalog["yum_repos"],
    })
    play_vars.update(overrides or {})
    play = [{
        "hosts": "localhost",
        "gather_facts": False,
        "vars": play_vars,
        "tasks": [
            {"ansible.builtin.file": {"path": "{{ cache_dir }}/repos", "state": "directory", "mode": "0755"}},
            {"ansible.builtin.include_role": {"name": "btb", "tasks_from": "reposync_select.yml"}},
            {"ansible.builtin.include_role": {"name": "btb", "tasks_from": "reposync.yml"},
             "loop": "{{ yum_repos }}", "loop_control": {"loop_var": "repo", "label": "{{ repo.id }}"}},
            {"ansible.builtin.include_role": {"name": "btb", "tasks_from": "reposync_closure.yml"}},
        ],
    }]
    playbook = tmp / "flow.yml"
    playbook.write_text(yaml.safe_dump(play, sort_keys=False))
    result = subprocess.run(
        [_ansible("ansible-playbook"), "-i", "localhost,", "-c", "local", str(playbook)],
        cwd=str(tmp), env=rig.env(STUB_KEEP="a-1", **env), text=True, capture_output=True, check=False)
    return result, rig


def test_select_writes_the_request_and_runs_rootless_without_relabeling(tmp_path: Path) -> None:
    _need_gpg()
    result, rig = _flow(tmp_path, "trimmed")
    _ok(result)
    request = json.loads((rig.cache / "trim" / "request.json").read_text())
    pins = yaml.safe_load((ROOT / "pins" / "packages.yml").read_text())
    for name in ("httpd", "@^graphical-server-environment", "htop"):
        assert name in request["roots"]
    assert request["optional"] == pins["btb_packages_optional"]
    assert request["optional_notes"] == pins["btb_packages_optional_notes"]
    # Every btb_packages key is its own source, and the site additions are one more.
    assert request["sources"] == {**pins["btb_packages"], "btb_packages_extra": ["htop"]}
    assert request["floors"] == {"ansible-core": "2.14.18"}
    # No entitlement on this host: EPEL syncs, BaseOS and AppStream are
    # read from the DVD repodata.
    assert [(r["id"], r["sync"], r["baseurl"]) for r in request["repos"]] == [
        ("epel", True, "https://mirror.example.invalid/epel"),
        ("rhel-9-for-x86_64-baseos-rpms", False, "file:///work/dvd/BaseOS"),
        ("rhel-9-for-x86_64-appstream-rpms", False, "file:///work/dvd/AppStream"),
    ]
    assert (rig.cache / "trim" / "dvd" / "BaseOS" / "repodata" / "repomd.xml").is_file()
    runs = [c[1:] for c in rig.calls() if c[:2] == ["podman", "run"]]
    select = next(r for r in runs if "select" in r)
    assert "label=disable" in select and "/etc/pki/entitlement:/run/btb-entitlement:ro" not in select
    assert f"{ROOT}/scripts:/btb:ro" in select
    assert not any(a.endswith(":Z") or a.endswith(":z") for a in select)
    assert select[select.index("python3") - 1].startswith("registry.access.redhat.com/ubi9/ubi@sha256:")
    closure = next(r for r in runs if "closure" in r)
    assert closure[closure.index("--network") + 1] == "none"
    assert f"{rig.repo}:/staged/epel:ro" in closure
    assert closure[closure.index("--staged") + 1] == "epel=/staged/epel"
    assert select[select.index("--skipped") + 1] == "/work/skipped-optional.txt"
    assert "--no-repoclosure" not in closure
    assert sorted(p.name for p in rig.repo.rglob("*.rpm")) == ["a-1.rpm"]


def test_full_mode_skips_the_selection_and_the_repoclosure_part(tmp_path: Path) -> None:
    _need_gpg()
    result, rig = _flow(tmp_path, "full")
    _ok(result)
    runs = [c[1:] for c in rig.calls() if c[:2] == ["podman", "run"]]
    assert not any("select" in r for r in runs)
    closure = next(r for r in runs if "closure" in r)
    assert "--no-repoclosure" in closure
    assert sorted(p.name for p in rig.repo.rglob("*.rpm")) == ["a-1.rpm", "b-1.rpm"]


def test_a_failed_closure_check_fails_fetch(tmp_path: Path) -> None:
    _need_gpg()
    result, _rig = _flow(tmp_path, "trimmed", STUB_CLOSURE_RC="1")
    assert result.returncode != 0
    assert "Check the package list installs offline" in result.stdout


def test_unknown_mode_is_refused(tmp_path: Path) -> None:
    _need_gpg()
    result, rig = _flow(tmp_path, "mirror")
    assert result.returncode != 0
    assert "must be trimmed (the default) or full" in result.stdout
    assert not any(c[0] == "reposync" for c in rig.calls())


# --- Reviewer S3, N1, N2, N3 ---------------------------------------------------


def test_skipped_optional_packages_are_real_warnings_and_kept_in_a_file(tmp_path: Path) -> None:
    _need_gpg()
    line = "python3-exampleoptional|edge_roles|does not resolve: python3-wheel-wheel|hard-installed by the configurator"
    result, rig = _flow(tmp_path, "trimmed", STUB_SKIPPED=line)
    _ok(result)
    text = (rig.cache / "trim" / "skipped-optional.txt").read_text()
    assert text.startswith("python3-exampleoptional\tedge_roles\t")
    warned = " ".join(result.stderr.split())  # Ansible wraps long warnings
    assert "[WARNING]: optional package python3-exampleoptional is NOT staged" in warned
    assert "needed by: edge_roles; does not resolve: python3-wheel-wheel" in warned


def test_no_skipped_package_means_no_warning_and_no_stale_list(tmp_path: Path) -> None:
    _need_gpg()
    stale = tmp_path / "cache" / "trim"
    stale.mkdir(parents=True)
    (stale / "skipped-optional.txt").write_text("old\tx\ty\n")
    result, rig = _flow(tmp_path, "trimmed")
    _ok(result)
    assert (rig.cache / "trim" / "skipped-optional.txt").read_text() == ""
    assert "NOT staged" not in result.stderr


@pytest.mark.parametrize("overrides, hint", [
    ({"btb_packages_extra": "htop"}, "btb_packages_extra must be a list"),
    ({"btb_packages_extra": [["htop"]]}, "btb_packages_extra must be a list"),
    ({"btb_package_floors": ["ansible-core"]}, "must map a package name to a version string"),
    ({"btb_package_exact": {"ansible-core": 2.14}}, "must map a package name to a version string"),
    ({"btb_reposync_closure_check": "maybe"}, "must be true or false"),
])
def test_wrongly_typed_package_inputs_are_refused_before_anything_runs(
        tmp_path: Path, overrides: dict, hint: str) -> None:
    _need_gpg()
    result, rig = _flow(tmp_path, "trimmed", overrides=overrides)
    assert result.returncode != 0
    assert hint in result.stdout.replace("\n", " ")
    assert not any(c[0] == "podman" for c in rig.calls())
    assert not any(c[0] == "reposync" for c in rig.calls())


def test_a_mode_change_says_how_many_staged_rpms_it_prunes(trig: TrimRig) -> None:
    trig.publish("a-1.rpm", "a-2.rpm", "b-1.rpm")
    trig.repo.mkdir(parents=True)
    for name in ("a-1.rpm", "a-2.rpm", "b-1.rpm"):
        (trig.repo / name).write_text(f"signed:{name}")
    trig.marker().write_text("packages=3\n")
    trig.keep("a-2", "b-1")
    result = trig.run()
    _ok(result)
    flat = " ".join(result.stdout.split())
    assert "mode=trimmed will prune 1 of the 3 RPMs already staged" in flat
    assert "--delete" in flat
    # A fresh stage has nothing to prune, so there is no notice.
    (trig.tmp / "fresh").mkdir()
    fresh = TrimRig(trig.tmp / "fresh")
    fresh.publish("a-1.rpm")
    fresh.keep("a-1")
    out = fresh.run()
    _ok(out)
    assert "will prune" not in out.stdout


def test_the_closure_install_test_and_size_report_have_one_off_switch() -> None:
    defaults = yaml.safe_load((ROLES / "btb" / "defaults" / "main.yml").read_text())
    assert defaults["btb_reposync_closure_check"] is True
    tasks = yaml.safe_load((ROLES / "btb" / "tasks" / "fetch.yml").read_text())
    gated = {t["name"] for t in tasks if "btb_reposync_closure_check" in str(t.get("when", ""))}
    assert gated == {
        "Check that the staged repositories install the package list offline",
        "Test the exactly pinned packages install and run offline",
        "Measure the staged repositories",
        "Report repository sizes before and after",
    }
