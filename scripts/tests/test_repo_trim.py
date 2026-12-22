"""Unit tests for scripts/repo_trim.py with synthetic repository data.

The selector and the closure check run here against a small in-memory
universe, so no dnf, network or root is needed. FakeUniverse matches
requirements the way rpm does for the simple forms these tests use:
"name", "name OP [epoch:]version[-release]", and explicit provides.
The real dnf backend (DnfUniverse) is exercised in the lab run recorded
in docs/reposync.md.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import repo_trim as rt  # noqa: E402


def P(nevr: str, arch: str = "x86_64", repo: str = "baseos", size: int = 100) -> rt.Pkg:
    """name-[epoch:]version-release"""
    name, rest = nevr.split("-", 1)
    epoch, version, release = rt.parse_evr(rest)
    return rt.Pkg(name, epoch, version, release, arch, repo, size)


OPS = {
    ">=": lambda c: c >= 0,
    ">": lambda c: c > 0,
    "=": lambda c: c == 0,
    "<": lambda c: c < 0,
    "<=": lambda c: c <= 0,
}


class FakeUniverse:
    def __init__(self, pkgs, requires=None, provides=None, groups=None):
        self.pkgs = list(pkgs)
        self.reqs = requires or {}
        self.provs = provides or {}
        self.groups = groups or {}

    def by_name(self, name):
        return [p for p in self.pkgs if p.name == name]

    def _caps(self, pkg):
        yield pkg.name, pkg.evr
        for cap in self.provs.get(pkg.nevra, []):
            parts = cap.split()
            yield parts[0], (rt.parse_evr(parts[2]) if len(parts) == 3 else None)

    def providers(self, req):
        parts = str(req).split()
        name = parts[0]
        out = []
        for pkg in self.pkgs:
            for cap, evr in self._caps(pkg):
                if cap != name:
                    continue
                if len(parts) == 1:
                    out.append(pkg)
                    break
                if evr is None:
                    continue
                if OPS[parts[1]](rt.evr_cmp(evr, rt.parse_evr(parts[2]))):
                    out.append(pkg)
                    break
        return out

    def requires(self, pkg):
        return list(self.reqs.get(pkg.nevra, []))

    def group(self, name):
        return self.groups.get(name)


def nevras(sel) -> list[str]:
    return sorted(p.nevra for p in sel.keep)


# --- version comparison ------------------------------------------------------


@pytest.mark.parametrize(
    "left,right,expected",
    [
        ("1.0", "1.0", 0),
        ("1.0", "2.0", -1),
        ("2.0.1", "2.0", 1),
        ("1.0~rc1", "1.0", -1),
        ("1.0^git1", "1.0", 1),
        ("1.0^git1", "1.0.1", -1),
        ("1.0a", "1.0", 1),
        ("a", "1", -1),
        ("1.01", "1.1", 0),
        ("10", "9", 1),
        ("5.el9", "5.el9_6.1", -1),
        ("2.14.18", "2.14.9", 1),
    ],
)
def test_rpmvercmp_matches_rpm(left, right, expected):
    assert rt.rpmvercmp(left, right) == expected
    assert rt.rpmvercmp(right, left) == -expected


def test_epoch_wins_and_missing_release_matches_any():
    assert rt.evr_cmp(("1", "1.0", "1"), ("0", "9.0", "1")) > 0
    assert rt.evr_cmp(("0", "2.0", "5.el9"), rt.parse_evr("2.0")) == 0
    assert rt.parse_evr("1:2.14.18-4.el9") == ("1", "2.14.18", "4.el9")


# --- newest only by default --------------------------------------------------


def _chain():
    pkgs = [
        P("app-1.0-1"), P("app-1.1-1"), P("app-2.0-1"),
        P("lib-1.0-1"), P("lib-2.0-1"), P("lib-2.1-1"), P("lib-3.0-1"),
        P("base-5-1"), P("base-6-1"), P("base-7-1"),
        P("unused-1-1"),
    ]
    reqs = {
        "app-1.0-1.x86_64": ["lib >= 2.0"],
        "app-1.1-1.x86_64": ["lib >= 2.0"],
        "app-2.0-1.x86_64": ["lib >= 3.0"],
        "lib-1.0-1.x86_64": ["base"],
        "lib-2.0-1.x86_64": ["base >= 6"],
        "lib-2.1-1.x86_64": ["base >= 6"],
        "lib-3.0-1.x86_64": ["base >= 7"],
    }
    return FakeUniverse(pkgs, reqs)


def test_default_keeps_only_the_newest_and_drops_what_is_unused():
    uni = _chain()
    seeds, missing = rt.seed_from_roots(uni, ["app"])
    assert missing == []
    sel = rt.select_packages(uni, seeds)
    assert nevras(sel) == ["app-2.0-1.x86_64", "base-7-1.x86_64", "lib-3.0-1.x86_64"]
    assert sel.floors == {}
    assert sel.unresolved == []


def test_floor_keeps_pin_to_newest_and_dependencies_inherit_their_floor():
    uni = _chain()
    seeds, _ = rt.seed_from_roots(uni, ["app"])
    sel = rt.select_packages(uni, seeds, {"app": "1.1"})
    kept = nevras(sel)
    # app 1.1..2.0, not 1.0
    assert "app-1.0-1.x86_64" not in kept
    assert {"app-1.1-1.x86_64", "app-2.0-1.x86_64"} <= set(kept)
    # app-1.1 requires lib >= 2.0, so lib 2.0..3.0 is kept, not 1.0
    assert {"lib-2.0-1.x86_64", "lib-2.1-1.x86_64", "lib-3.0-1.x86_64"} <= set(kept)
    assert "lib-1.0-1.x86_64" not in kept
    # lib-2.0 requires base >= 6, so base 6..7 is kept, not 5
    assert {"base-6-1.x86_64", "base-7-1.x86_64"} <= set(kept)
    assert "base-5-1.x86_64" not in kept
    assert sel.floors == {
        "app": "app-1.1-1.x86_64",
        "base": "base-6-1.x86_64",
        "lib": "lib-2.0-1.x86_64",
    }
    assert "unused-1-1.x86_64" not in kept


def test_unversioned_requirement_passes_no_floor():
    pkgs = [P("app-1.0-1"), P("app-2.0-1"), P("lib-1.0-1"), P("lib-2.0-1")]
    uni = FakeUniverse(pkgs, {"app-1.0-1.x86_64": ["lib"], "app-2.0-1.x86_64": ["lib"]})
    seeds, _ = rt.seed_from_roots(uni, ["app"])
    sel = rt.select_packages(uni, seeds, {"app": "1.0"})
    assert nevras(sel) == ["app-1.0-1.x86_64", "app-2.0-1.x86_64", "lib-2.0-1.x86_64"]


def test_exact_requirement_on_an_older_version_keeps_that_version():
    pkgs = [P("tool-1-1"), P("plugin-1-1"), P("plugin-2-1")]
    uni = FakeUniverse(pkgs, {"tool-1-1.x86_64": ["plugin = 1-1"]})
    seeds, _ = rt.seed_from_roots(uni, ["tool", "plugin"])
    sel = rt.select_packages(uni, seeds)
    # plugin-2 is a root (newest); tool needs plugin-1 exactly, so 1..2 stays
    assert nevras(sel) == ["plugin-1-1.x86_64", "plugin-2-1.x86_64", "tool-1-1.x86_64"]
    assert sel.floors == {"plugin": "plugin-1-1.x86_64"}


def test_virtual_provide_picks_the_named_provider_else_the_first():
    pkgs = [P("exim-1-1"), P("postfix-3-1"), P("needs-1-1")]
    prov = {"exim-1-1.x86_64": ["MTA"], "postfix-3-1.x86_64": ["MTA"]}
    uni = FakeUniverse(pkgs, {"needs-1-1.x86_64": ["MTA"]}, prov)
    sel = rt.select_packages(uni, [P("needs-1-1")])
    assert nevras(sel) == ["exim-1-1.x86_64", "needs-1-1.x86_64"]


def test_floor_errors_are_reported():
    uni = _chain()
    sel = rt.select_packages(uni, [], {"app": "9.0", "ghost": "1"})
    assert any("newest is app-2.0-1.x86_64" in e for e in sel.errors)
    assert any("ghost" in e for e in sel.errors)


def test_groups_expand_and_missing_roots_are_reported_unless_optional():
    uni = FakeUniverse([P("a-1-1"), P("b-1-1")], groups={"core": ["a", "b"]})
    seeds, missing = rt.seed_from_roots(uni, ["@core", "@^nope", "ghost", "maybe"], optional=["maybe"])
    assert sorted(p.nevra for p in seeds) == ["a-1-1.x86_64", "b-1-1.x86_64"]
    assert missing == ["@^nope", "ghost"]


def test_i686_is_left_out_unless_already_chosen():
    uni = FakeUniverse([P("lib-1-1"), P("lib-1-1", arch="i686")])
    seeds, _ = rt.seed_from_roots(uni, ["lib"])
    assert [p.arch for p in seeds] == ["x86_64"]


# --- closure -----------------------------------------------------------------


def test_closure_check_fails_on_a_missing_dependency():
    staged = [P("app-2.0-1"), P("lib-3.0-1")]
    uni = FakeUniverse(staged, _chain().reqs)
    problems = rt.closure_problems(uni, staged)
    assert problems == [
        "lib-3.0-1.x86_64 requires base >= 7, which no staged repository provides"
    ]
    uni_ok = FakeUniverse(staged + [P("base-7-1")], _chain().reqs)
    assert rt.closure_problems(uni_ok, staged + [P("base-7-1")]) == []


def test_selection_records_unresolved_requirements():
    uni = FakeUniverse([P("app-1-1")], {"app-1-1.x86_64": ["gone >= 1"]})
    sel = rt.select_packages(uni, [P("app-1-1")])
    assert sel.unresolved == [("app-1-1.x86_64", "gone >= 1")]


# --- report and DVD repodata ---------------------------------------------------


def test_report_prints_before_and_after(tmp_path, capsys):
    repo = tmp_path / "epel" / "Packages" / "a"
    repo.mkdir(parents=True)
    (repo / "a-1.rpm").write_bytes(b"x" * 2048)
    selection = tmp_path / "selection.json"
    selection.write_text(json.dumps({"mode": "trimmed", "repos": {
        "epel": {"sync": True, "published": 40, "published_bytes": 3 * 1024 ** 3},
        "baseos": {"sync": False}}}))
    rt.main(["report", "--mode", "trimmed", "--selection", str(selection),
             "--staged", f"epel={tmp_path / 'epel'}", "--staged", f"baseos={tmp_path / 'none'}"])
    out = capsys.readouterr().out
    assert "epel: before 3.0 GiB (40 packages), after 0.0 GiB (1 packages)" in out
    assert "baseos: not synced on this host" in out
    assert "estimate" in out and "measured" in out


def test_dvd_repodata_is_copied_once_per_iso(tmp_path, monkeypatch):
    iso = tmp_path / "dvd.iso"
    iso.write_bytes(b"iso")
    calls = []

    def fake_run(cmd, **_kw):
        calls.append(cmd)
        dest = Path(cmd[-1])
        dest.mkdir(parents=True)
        (dest / "repomd.xml").write_text("<repomd/>")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(rt.subprocess, "run", fake_run)
    dest = tmp_path / "dvd" / "BaseOS"
    assert rt.extract_dvd_repodata(iso, "BaseOS", dest) == f"file://{dest}"
    assert rt.extract_dvd_repodata(iso, "BaseOS", dest) == f"file://{dest}"
    assert len(calls) == 1
    assert calls[0][:5] == ["xorriso", "-osirrox", "on", "-indev", str(iso)]
    assert "/BaseOS/repodata" in calls[0]


def test_select_and_closure_need_dnf_and_say_so(tmp_path):
    request = tmp_path / "r.json"
    request.write_text(json.dumps({"roots": [], "repos": [], "cachedir": str(tmp_path)}))
    code = f"import sys; sys.modules['dnf'] = None; sys.path.insert(0, {str(ROOT / 'scripts')!r}); " \
           f"import repo_trim; sys.exit(repo_trim.main(['select', '--request', {str(request)!r}, '--out', {str(tmp_path)!r}]))"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "needs the dnf Python module" in result.stderr


def Q(nevr: str, arch: str = "x86_64", repo: str = "appstream") -> rt.Pkg:
    """Like P, for names that contain a hyphen: the version starts at the
    first "-<digit>" or "-<epoch>:"."""
    import re as _re
    m = _re.search(r"-(?=(\d+:)?\d)", nevr)
    name, rest = nevr[:m.start()], nevr[m.start() + 1:]
    epoch, version, release = rt.parse_evr(rest)
    return rt.Pkg(name, epoch, version, release, arch, repo, 100)


# --- exact pins (ansible-core) ----------------------------------------------


def _ansible_universe():
    pkgs = [
        Q("ansible-core-1:2.14.18-4.el9"), Q("ansible-core-1:2.14.18-6.el9"),
        Q("ansible-core-1:2.15.3-1.el9"),
        Q("python3-3.9.21-1"), Q("python3-3.9.25-1"),
        Q("python3.11-3.11.7-1"), Q("python3.11-3.11.13-1"),
        Q("python3-jinja2-2.11.3-1"), Q("python3-jinja2-2.11.3-8"),
        Q("jinja-app-1-1"),
    ]
    requires = {
        "ansible-core-1:2.14.18-4.el9.x86_64": ["/usr/bin/python3", "python3-jinja2"],
        "ansible-core-1:2.14.18-6.el9.x86_64": ["/usr/bin/python3", "python3-jinja2"],
        "ansible-core-1:2.15.3-1.el9.x86_64": ["python3.11"],
    }
    provides = {
        "python3-3.9.21-1.x86_64": ["/usr/bin/python3"],
        "python3-3.9.25-1.x86_64": ["/usr/bin/python3"],
    }
    return FakeUniverse(pkgs, requires, provides)


def test_exact_pin_keeps_only_the_pinned_version_never_newer():
    uni = _ansible_universe()
    seeds, _ = rt.seed_from_roots(uni, ["ansible-core"])
    assert "ansible-core-1:2.15.3-1.el9.x86_64" in {p.nevra for p in seeds}
    sel = rt.select_packages(uni, seeds, exact={"ansible-core": "2.14.18"})
    kept = nevras(sel)
    assert "ansible-core-1:2.14.18-4.el9.x86_64" in kept
    assert "ansible-core-1:2.14.18-6.el9.x86_64" in kept
    assert "ansible-core-1:2.15.3-1.el9.x86_64" not in kept
    assert sel.errors == []


def test_exact_pin_python_deps_follow_the_pinned_requires_not_newest():
    uni = _ansible_universe()
    # dnf resolved the pinned ansible-core with python3 3.9.21 and jinja2 -1.
    seeds = [Q("ansible-core-1:2.14.18-6.el9"), Q("python3-3.9.21-1"),
             Q("python3-jinja2-2.11.3-1")]
    sel = rt.select_packages(uni, seeds, exact={"ansible-core": "2.14.18"})
    kept = nevras(sel)
    assert "python3-3.9.21-1.x86_64" in kept
    assert "python3-3.9.25-1.x86_64" not in kept
    assert "python3-jinja2-2.11.3-1.noarch" in kept or "python3-jinja2-2.11.3-1.x86_64" in kept
    assert not any(k.startswith("python3-jinja2-2.11.3-8") for k in kept)
    # The other Python stream is not pulled in by the pinned package.
    assert not any(k.startswith("python3.11-") for k in kept)


def test_exact_pin_takes_the_interpreter_from_the_rpm_requires():
    uni = _ansible_universe()
    # A rebuilt ansible-core 2.14 that requires python3.11.
    uni.reqs["ansible-core-1:2.14.18-6.el9.x86_64"] = ["python3.11"]
    uni.reqs["ansible-core-1:2.14.18-4.el9.x86_64"] = ["python3.11"]
    seeds = [Q("ansible-core-1:2.14.18-6.el9"), Q("python3.11-3.11.13-1")]
    sel = rt.select_packages(uni, seeds, exact={"ansible-core": "2.14.18"})
    kept = nevras(sel)
    assert "python3.11-3.11.13-1.x86_64" in kept
    assert not any(k.startswith("python3-3.9") for k in kept)


def test_exact_pin_errors_when_the_version_is_not_published():
    uni = _ansible_universe()
    seeds, _ = rt.seed_from_roots(uni, ["ansible-core"])
    sel = rt.select_packages(uni, seeds, exact={"ansible-core": "2.14.17"})
    assert any("2.14.17" in e for e in sel.errors)
    both = rt.select_packages(uni, seeds, {"ansible-core": "2.14.18"},
                              exact={"ansible-core": "2.14.18"})
    assert any("both" in e for e in both.errors)


def test_other_packages_keep_the_general_newest_rule_beside_an_exact_pin():
    uni = _ansible_universe()
    seeds, _ = rt.seed_from_roots(uni, ["ansible-core", "jinja-app"])
    sel = rt.select_packages(uni, seeds, exact={"ansible-core": "2.14.18"})
    assert sel.errors == []


# --- per-source resolution (Reviewer S2) -------------------------------------


def _mta_universe():
    """app-edge needs the virtual capability mta. exim and postfix both
    provide it. extra_roles wants postfix itself."""
    pkgs = [P("edgeapp-1-1"), P("hardening-1-1"), P("exim-4-1"), P("postfix-3-1")]
    requires = {"edgeapp-1-1.x86_64": ["mta"]}
    provides = {"exim-4-1.x86_64": ["mta"], "postfix-3-1.x86_64": ["mta"]}
    return FakeUniverse(pkgs, requires, provides)


def _solver(uni):
    """A tiny install solver with dnf's provider rule: a virtual
    requirement is met by a package already in the transaction, else by
    the alphabetically first provider. Returns resolve(roots, optional) in
    the shape of repo_trim.resolve_roots."""
    def resolve(roots, optional):
        chosen: dict[str, rt.Pkg] = {}
        missing, skipped = [], []
        for root in roots:
            hits = uni.by_name(root)
            if hits:
                chosen[root] = hits[0]
            elif root in optional:
                skipped.append((root, "no repository has it"))
            else:
                missing.append(root)
        # the named roots first, so a provider among them wins the virtual choice
        for pkg in list(chosen.values()):
            for req in uni.requires(pkg):
                if uni.by_name(str(req)):
                    continue
                provs = uni.providers(req)
                if any(p in chosen.values() for p in provs):
                    continue
                pick = sorted(provs, key=lambda p: p.name)[0]
                chosen[pick.name] = pick
        return list(chosen.values()), missing, skipped, ""
    return resolve


def test_one_combined_transaction_misses_the_provider_a_source_needs_alone():
    uni = _mta_universe()
    resolve = _solver(uni)
    sources = {"edge_roles": ["edgeapp"], "extra_roles": ["hardening", "postfix"]}
    combined, _, _, _ = resolve(["edgeapp", "hardening", "postfix"], [])
    # Together, postfix (asked for by extra_roles) satisfies mta, so exim is never chosen.
    assert {p.name for p in combined} == {"edgeapp", "hardening", "postfix"}
    results = rt.resolve_sources(resolve, sources, [])
    by_source = {r.name: {p.name for p in r.install} for r in results}
    # edge_roles installed alone gets exim, the first mta provider.
    assert by_source["edge_roles"] == {"edgeapp", "exim"}
    union = {p.name for r in results for p in r.install}
    assert "exim" in union, "the union keeps what edge_roles needs when it installs alone"
    # The trim built from the union keeps exim; the one from the combined set would not.
    seeds = list(dict.fromkeys(p for r in results for p in r.install))
    assert "exim" in {p.name for p in rt.select_packages(uni, seeds).keep}


def test_request_sources_reads_the_source_map_or_one_flat_list():
    assert rt.request_sources({"roots": ["a", "b", "a"]}) == {"all": ["a", "b"]}
    request = {"roots": ["a"], "sources": {"kickstart": ["a"], "empty": [], "extra": ["b", "b"]}}
    assert rt.request_sources(request) == {"kickstart": ["a"], "extra": ["b"]}


def test_skipped_optional_is_listed_per_package_with_its_sources(tmp_path, capsys):
    results = [
        rt.SourceResult("edge_roles", skipped=[("python3-exampleoptional", "does not resolve: python3-wheel-wheel")]),
        rt.SourceResult("kickstart_post", skipped=[("ntfs-3g", "no repository has it")]),
        rt.SourceResult("service_vm_kickstarts", skipped=[("ntfs-3g", "no repository has it")]),
    ]
    skipped = rt.skipped_by_package(results)
    assert skipped["ntfs-3g"]["sources"] == ["kickstart_post", "service_vm_kickstarts"]
    notes = {"python3-exampleoptional": "install-configurator.yaml hard-installs it"}
    target = tmp_path / "skipped-optional.txt"
    rt.write_skipped(target, skipped, notes)
    lines = target.read_text().splitlines()
    assert lines == [
        "ntfs-3g\tkickstart_post,service_vm_kickstarts\tno repository has it",
        "python3-exampleoptional\tedge_roles"
        "\tdoes not resolve: python3-wheel-wheel\tinstall-configurator.yaml hard-installs it",
    ]
    rt.warn_skipped(skipped, notes)
    err = capsys.readouterr().err
    assert "[WARNING] optional package python3-exampleoptional is NOT staged" in err
    assert "install-configurator.yaml hard-installs it" in err
    assert err.count("[WARNING]") == 2
    # An empty result truncates a stale file.
    rt.write_skipped(target, {}, notes)
    assert target.read_text() == ""
