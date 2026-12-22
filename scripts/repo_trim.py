#!/usr/bin/env python3
"""Choose, check and report the RPMs a trimmed reposync keeps.

Fetch syncs BaseOS, AppStream and EPEL. A full mirror keeps every
version of every package. Trimmed mode (btb_reposync_mode: trimmed, the
default) keeps only what the build installs:

1. The roots are pins/packages.yml btb_packages plus btb_packages_extra.
   Groups (@core, @^graphical-server-environment) are expanded from the
   repository comps data.
2. dnf resolves each source (each btb_packages key, plus
   btb_packages_extra) as its own install in an empty, private
   installroot with weak dependencies on, because each source installs
   on a different host and may get a different provider for a virtual
   requirement than the combined list would. The union of those
   transactions is the newest version of each package the build needs
   and its full dependency closure. An optional package that does not
   resolve is dropped with a [WARNING] and listed in
   skipped-optional.txt.
3. btb_package_floors keeps floor..newest for a pinned package. Every
   kept version must install, so when a kept version needs an older
   version of a dependency than the one already kept, that older
   version becomes the floor for the dependency and its range
   floor..newest is kept too. This repeats until nothing changes.

The selection never weakens a check. reposync still downloads with
--gpgcheck, check-staged-repos.sh still runs rpmkeys --checksig on every
staged RPM, and the published-count assert compares against the
includepkgs set this script writes.

Subcommands:
  select   resolve the selection and write <repo>.include files
  closure  resolve each source's install against only the staged repos
           and check that every staged package's requirements are met.
           It is a fresh-install check, not a simulation of the
           dnf update that configure.sh runs on the DVD-installed set.
  report   print before and after sizes per repository

The dnf Python module is needed for select and closure. Run this with
the system python3 (btb_dnf_python), not a virtualenv without dnf.
The pure functions (rpmvercmp, select_packages, seed_from_roots) need
nothing and are unit tested with synthetic repository data.
"""

from __future__ import annotations

import argparse
import gzip
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Protocol

ARCHES = ("x86_64", "noarch")


# ---------------------------------------------------------------- versions

def rpmvercmp(left: str, right: str) -> int:
    """rpm's rpmvercmp() for one version or release string (port of rpmio/rpmvercmp.c)."""
    if left == right:
        return 0
    one, two = left, right
    i = j = 0
    while i < len(one) or j < len(two):
        while i < len(one) and not one[i].isalnum() and one[i] not in "~^":
            i += 1
        while j < len(two) and not two[j].isalnum() and two[j] not in "~^":
            j += 1
        a = one[i] if i < len(one) else ""
        b = two[j] if j < len(two) else ""
        if a == "~" or b == "~":
            if a != "~":
                return 1
            if b != "~":
                return -1
            i += 1
            j += 1
            continue
        if a == "^" or b == "^":
            if not a:
                return -1
            if not b:
                return 1
            if a != "^":
                return 1
            if b != "^":
                return -1
            i += 1
            j += 1
            continue
        if not (a and b):
            break
        isnum = a.isdigit()
        pattern = re.compile(r"[0-9]*" if isnum else r"[A-Za-z]*")
        seg1 = pattern.match(one, i).group(0)
        seg2 = pattern.match(two, j).group(0)
        i += len(seg1)
        j += len(seg2)
        if not seg2:
            return 1 if isnum else -1
        if isnum:
            seg1 = seg1.lstrip("0")
            seg2 = seg2.lstrip("0")
            if len(seg1) != len(seg2):
                return 1 if len(seg1) > len(seg2) else -1
        if seg1 != seg2:
            return 1 if seg1 > seg2 else -1
    rest1 = i < len(one)
    rest2 = j < len(two)
    if not rest1 and not rest2:
        return 0
    return 1 if rest1 else -1


def evr_cmp(left: tuple, right: tuple) -> int:
    """Compare (epoch, version, release). A release of None matches any."""
    le, lv, lr = left
    re_, rv, rr = right
    if int(le or 0) != int(re_ or 0):
        return 1 if int(le or 0) > int(re_ or 0) else -1
    result = rpmvercmp(lv, rv)
    if result or lr is None or rr is None:
        return result
    return rpmvercmp(lr, rr)


def parse_evr(text: str) -> tuple:
    """Parse [epoch:]version[-release]. The release may be left out."""
    text = str(text).strip()
    epoch = "0"
    if ":" in text:
        epoch, text = text.split(":", 1)
    release = None
    if "-" in text:
        text, release = text.rsplit("-", 1)
    return (epoch, text, release)


# ---------------------------------------------------------------- model

@dataclass(frozen=True, order=True)
class Pkg:
    name: str
    epoch: str
    version: str
    release: str
    arch: str
    repo: str = ""
    size: int = field(default=0, compare=False)

    @property
    def evr(self) -> tuple:
        return (self.epoch, self.version, self.release)

    @property
    def nevra(self) -> str:
        epoch = "" if str(self.epoch) in {"", "0"} else f"{self.epoch}:"
        return f"{self.name}-{epoch}{self.version}-{self.release}.{self.arch}"


class Universe(Protocol):
    def by_name(self, name: str) -> list[Pkg]: ...
    def providers(self, req) -> list[Pkg]: ...
    def requires(self, pkg: Pkg) -> list: ...
    def group(self, name: str) -> list[str] | None: ...


def newest(pkgs: Iterable[Pkg]) -> dict[tuple, Pkg]:
    best: dict[tuple, Pkg] = {}
    for pkg in pkgs:
        key = (pkg.name, pkg.arch)
        current = best.get(key)
        if current is None or evr_cmp(pkg.evr, current.evr) > 0:
            best[key] = pkg
    return best


def req_name(req) -> str:
    return str(req).split()[0].lstrip("(")


@dataclass
class Selection:
    keep: set = field(default_factory=set)
    reasons: dict = field(default_factory=dict)
    floors: dict = field(default_factory=dict)
    unresolved: list = field(default_factory=list)
    missing_roots: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    seed_set: set = field(default_factory=set, compare=False)

    def add(self, pkg: Pkg, why: str) -> bool:
        if pkg in self.keep:
            return False
        self.keep.add(pkg)
        self.reasons[pkg.nevra] = why
        return True


def seed_from_roots(universe: Universe, roots: Iterable[str],
                    optional: Iterable[str] = ()) -> tuple[list[Pkg], list[str]]:
    """Newest version of each root. Groups expand to their package names.

    The real fetch seeds from a dnf transaction instead (better provider
    choice and weak dependencies). This is the dnf-free path the unit
    tests and a dry run use.
    """
    optional = set(optional)
    seeds: list[Pkg] = []
    missing: list[str] = []
    pending = list(roots)
    seen: set[str] = set()
    while pending:
        spec = pending.pop(0)
        if spec in seen:
            continue
        seen.add(spec)
        if spec.startswith("@"):
            members = universe.group(spec.lstrip("@^"))
            if members is None:
                if spec not in optional:
                    missing.append(spec)
                continue
            pending.extend(members)
            continue
        cands = [p for p in universe.by_name(spec) if p.arch in ARCHES]
        if not cands:
            cands = [p for p in universe.providers(spec) if p.arch in ARCHES]
            cands = list(newest(cands).values())[:1]
        if not cands:
            if spec not in optional:
                missing.append(spec)
            continue
        seeds.extend(newest(cands).values())
    return seeds, missing


VERSIONED_REQ = re.compile(r"^([^\s()]+)\s*(>=|=|>|==)\s*(\S+)$")
UPPER_REQ = re.compile(r"^([^\s()]+)\s*(<=|<)\s*(\S+)$")
ANY_VERSIONED_REQ = re.compile(r"^([^\s()]+)\s*(>=|<=|=|>|<|==)\s*(\S+)$")
PYDIST_REQ = re.compile(r"^python(\d+\.\d+)dist\(")
INTERPRETER = re.compile(r"^python\d+(\.\d+)?$")


def matches_pin(pkg: Pkg, spec: str) -> bool:
    """True when pkg is the pinned version. "2.14.18" matches every
    release of 2.14.18 and every epoch; "1:2.14.18-4.el9" is exact."""
    want = parse_evr(spec)
    text = str(spec).strip()
    if ":" not in text and int(pkg.epoch or 0) != 0:
        want = (pkg.epoch, want[1], want[2])
    return evr_cmp(pkg.evr, want) == 0


def is_python_dep(universe: Universe, pkg: Pkg) -> bool:
    """The interpreter or a Python module (it requires python(abi))."""
    if INTERPRETER.match(pkg.name):
        return True
    return any(str(r).startswith("python(abi)") for r in universe.requires(pkg))


def keep_for_pin(universe: Universe, sel: Selection, pkg: Pkg, req, exact: dict,
                 pinned: set, compat: set) -> list:
    """Meet one requirement of a pinned package, or of one of its Python
    deps. Unlike the general rule, newer versions are not kept on top:

    - If a kept package already provides req, nothing is added.
    - Otherwise the provider dnf chose (the newest provider that is a
      seed) is kept, alone. Failing that, the newest satisfying
      provider named like the requirement, else the first by name.
    - A provider that is itself a Python package (the interpreter or a
      module) joins the compat set, so its own requirements are met the
      same way, one version each. This follows the pinned package's own
      Requires, so the interpreter is whichever one the RPM requires
      (python3 = 3.9, or python3.11 on a rebuilt RHEL 9.2+ package).
    - A provider whose name is itself exactly pinned is skipped when it
      is not the pinned version.
    """
    seeds = sel.seed_set
    lookup = getattr(universe, "providers_of", None)
    found = lookup(pkg, req) if lookup is not None else universe.providers(req)
    provs = [p for p in found if p.arch in ARCHES or p in sel.keep]
    provs = [p for p in provs
             if p.name not in exact or matches_pin(p, exact[p.name])]
    if not provs:
        sel.unresolved.append((pkg.nevra, str(req)))
        return []
    if any(p in sel.keep for p in provs):
        chosen = [p for p in provs if p in sel.keep]
    else:
        groups = newest(provs)
        seeded = {k: p for k, p in groups.items() if p in seeds}
        pool = seeded or groups
        wanted = req_name(req)
        pick = [p for (n, _a), p in pool.items() if n == wanted]
        chosen = pick or [pool[sorted(pool)[0]]]
    added = []
    for cand in chosen:
        why = f"required by pinned {pkg.nevra} ({req})"
        if sel.add(cand, why):
            added.append(cand)
        if cand not in compat and cand not in pinned and is_python_dep(universe, cand):
            compat.add(cand)
            if cand not in added:
                added.append(cand)
    return added


def select_packages(universe: Universe, seeds: Iterable[Pkg],
                    floors: dict | None = None, exact: dict | None = None) -> Selection:
    """Close the seed set over requirements, applying version floors.

    - Every seed is kept. Seeds are the newest versions, so with no
      floors the result is newest-only plus anything a kept package
      cannot use the newest version of.
    - A floor (name: version) keeps floor..newest of that package.
    - A kept version inside a floor range passes the floor on: for each
      of its requirements that names a package and a lower bound
      (D >= X, D = X, D > X), the oldest D that satisfies it becomes D's
      floor, and D floor..newest is kept. This repeats down the chain,
      so a pinned package's dependencies keep the versions it needs as
      their oldest. A requirement without a version (a soname, a file,
      a bare name) passes no floor; the newest provider meets it.
    - Every kept package's requirements must be met by a kept package.
      When the kept versions of a dependency do not satisfy a kept
      package (an exact or upper-bound requirement), the newest version
      that does becomes that dependency's floor, and floor..newest is
      kept.
    - A requirement no kept name provides is met by the newest
      satisfying version of the provider named like the requirement,
      or else of the first provider by name.
    """
    sel = Selection()
    sel.seed_set = set(seeds)
    floored: set = set()
    exact = dict(exact or {})
    compat: set = set()   # kept versions of the pinned packages' Python deps
    pinned: set = set()   # the kept pinned versions

    def keep_range(name: str, arch: str, lowest: Pkg, why: str, carry: bool) -> list:
        added = []
        current = sel.floors.get(name)
        if current is None or evr_cmp(lowest.evr, current[1]) < 0:
            sel.floors[name] = (lowest.nevra, lowest.evr)
        for cand in universe.by_name(name):
            if cand.arch != arch or evr_cmp(cand.evr, lowest.evr) < 0:
                continue
            if carry:
                if cand not in floored:
                    floored.add(cand)
                    added.append(cand)
            if sel.add(cand, why) and cand not in added:
                added.append(cand)
        return added

    for pkg in seeds:
        sel.add(pkg, "root or dependency of a root (dnf transaction)")
    for name, spec in sorted((floors or {}).items()):
        floor = parse_evr(spec)
        cands = [p for p in universe.by_name(name) if p.arch in ARCHES]
        if not cands:
            sel.errors.append(f"btb_package_floors names {name}, which no repository has")
            continue
        in_range = [p for p in cands if evr_cmp(p.evr, floor) >= 0]
        if not in_range:
            top = max(cands, key=lambda p: _EvrKey(p.evr))
            sel.errors.append(
                f"btb_package_floors asks for {name} >= {spec}; the newest is {top.nevra}")
            continue
        for (_n, arch), _top in sorted(newest(in_range).items()):
            lowest = min((p for p in in_range if p.arch == arch), key=lambda p: _EvrKey(p.evr))
            keep_range(name, arch, lowest, f"floor {name} >= {spec}", carry=True)

    for name, spec in sorted(exact.items()):
        if name in (floors or {}):
            sel.errors.append(f"{name} is in both btb_package_exact and btb_package_floors")
            continue
        cands = [p for p in universe.by_name(name) if p.arch in ARCHES]
        if not cands:
            sel.errors.append(f"btb_package_exact names {name}, which no repository has")
            continue
        keepers = [p for p in cands if matches_pin(p, spec)]
        if not keepers:
            top = max(cands, key=lambda p: _EvrKey(p.evr))
            sel.errors.append(
                f"btb_package_exact asks for {name} {spec}, which no repository publishes; "
                f"the newest is {top.nevra}")
            continue
        for old in [p for p in sel.keep if p.name == name and p not in keepers]:
            sel.keep.discard(old)
            sel.reasons.pop(old.nevra, None)
        for p in keepers:
            sel.add(p, f"exact pin {name} = {spec}")
            pinned.add(p)

    queue = sorted(sel.keep)
    while queue:
        pkg = queue.pop(0)
        from_pin = pkg in pinned or pkg in compat
        for req in universe.requires(pkg):
            if from_pin:
                queue.extend(keep_for_pin(universe, sel, pkg, req, exact, pinned, compat))
                continue
            provs = [p for p in universe.providers(req) if p.arch in ARCHES or p in sel.keep]
            if not provs:
                sel.unresolved.append((pkg.nevra, str(req)))
                continue
            match = VERSIONED_REQ.match(str(req)) if pkg in floored else None
            if match:
                named = [p for p in provs if p.name == match.group(1)]
                for (name, arch), _top in sorted(newest(named).items()):
                    lowest = min((p for p in named if p.arch == arch), key=lambda p: _EvrKey(p.evr))
                    queue.extend(keep_range(name, arch, lowest,
                                            f"floor from {pkg.nevra} ({req})", carry=True))
                if named:
                    continue
            if any(p in sel.keep for p in provs):
                continue
            kept_names = {(p.name, p.arch) for p in sel.keep}
            same = [p for p in provs if (p.name, p.arch) in kept_names]
            if same:
                for (name, arch), best in sorted(newest(same).items()):
                    queue.extend(keep_range(name, arch, best,
                                            f"floor for {pkg.nevra} ({req})",
                                            carry=pkg in floored))
                continue
            groups = newest(provs)
            wanted = req_name(req)
            pick = [p for (n, _a), p in groups.items() if n == wanted]
            if not pick:
                first = sorted(groups)[0]
                pick = [groups[first]]
            for cand in pick:
                if sel.add(cand, f"needed by {pkg.nevra} ({req})"):
                    queue.append(cand)
    sel.floors = {name: value[0] for name, value in sorted(sel.floors.items())}
    return sel


class _EvrKey:
    def __init__(self, evr):
        self.evr = evr

    def __lt__(self, other):
        return evr_cmp(self.evr, other.evr) < 0


# ---------------------------------------------------------------- dnf backend

def _import_dnf():
    try:
        import dnf  # noqa: PLC0415
        import hawkey  # noqa: PLC0415
    except ImportError:
        sys.exit(
            "repo_trim.py needs the dnf Python module (python3-dnf). "
            "Run it with the system python3; set btb_dnf_python if dnf "
            "lives elsewhere.")
    return dnf, hawkey


def _wrap(hpkg) -> Pkg:
    return Pkg(hpkg.name, str(hpkg.epoch), hpkg.version, hpkg.release,
               hpkg.arch, hpkg.reponame, int(hpkg.downloadsize or 0))


class DnfUniverse:
    def __init__(self, base):
        self.base = base
        self.query = base.sack.query().available()
        self._map: dict[Pkg, object] = {}

    def _wrap_all(self, hpkgs) -> list[Pkg]:
        out = []
        for hpkg in hpkgs:
            pkg = _wrap(hpkg)
            self._map.setdefault(pkg, hpkg)
            out.append(pkg)
        return out

    def by_name(self, name):
        return self._wrap_all(self.query.filter(name=name))

    def providers(self, req):
        text = str(req)
        found = list(self.query.filter(provides=req))
        if text.startswith("/"):
            found += list(self.query.filter(file=text))
        return self._wrap_all(found)

    def requires(self, pkg):
        hpkg = self._map.get(pkg)
        if hpkg is None:
            return []
        reqs = []
        seen = set()
        for req in list(hpkg.requires) + list(hpkg.requires_pre):
            text = str(req)
            if text.startswith("rpmlib(") or text in seen:
                continue
            seen.add(text)
            reqs.append(req)
        return reqs

    def providers_of(self, pkg, req):
        """A python3.Xdist(...) requirement is a Python module for the
        python3.X interpreter. Only providers built for that interpreter
        count, so a pinned ansible-core never pulls another Python
        stream's build of the same module."""
        provs = self.providers(req)
        match = PYDIST_REQ.match(req_name(req))
        if not match:
            return provs
        stream = match.group(1)
        return [p for p in provs
                if stream in self._streams(p) or p.name.startswith(f"python{stream}-")]

    def _streams(self, pkg: Pkg) -> set:
        """The Python interpreters a package is built for, from its
        python(abi) = 3.X provides."""
        _dnf, hawkey = _import_dnf()
        hpkg = self._map.get(pkg)
        if hpkg is None:
            return set()
        out = set()
        for prov in hpkg.provides:
            text = str(prov)
            if text.startswith("python(abi) = "):
                out.add(text.split("=", 1)[1].strip())
        return out

    def group(self, name):
        comps = self.base.comps
        if comps is None:
            return None
        env = comps.environment_by_pattern(name)
        if env is not None:
            names = []
            gids = [g.id for g in env.mandatory_groups]
            gids += [o.name for o in getattr(env, "option_ids", []) if getattr(o, "default", False)]
            for gid in gids:
                grp = comps._group_by_id(gid)  # pylint: disable=protected-access
                if grp is not None:
                    names += [p.name for p in grp.mandatory_packages + grp.default_packages]
            return names
        grp = comps.group_by_pattern(name)
        if grp is not None:
            return [p.name for p in grp.mandatory_packages + grp.default_packages]
        return None

    def wrap_transaction(self, hpkgs):
        return self._wrap_all(hpkgs)


def make_base(request: dict, repos: list[dict], scratch: Path):
    dnf, _hawkey = _import_dnf()
    base = dnf.Base()
    conf = base.conf
    conf.installroot = str(scratch / "root")
    conf.cachedir = request["cachedir"]
    conf.logdir = str(scratch / "log")
    conf.persistdir = str(scratch / "persist")
    conf.install_weak_deps = True
    conf.metadata_expire = 0  # match what reposync sees right after
    conf.best = True
    conf.gpgcheck = False  # metadata only here; reposync --gpgcheck checks the RPMs
    conf.module_platform_id = request.get("module_platform_id", "platform:el9")
    conf.substitutions["releasever"] = str(request.get("releasever", "9"))
    conf.substitutions["basearch"] = "x86_64"
    conf.arch = "x86_64"
    conf.reposdir = []
    conf.varsdir = []
    for path in (conf.installroot, conf.logdir, conf.persistdir, conf.cachedir):
        Path(path).mkdir(parents=True, exist_ok=True)
    for repo in repos:
        opts = {"baseurl": [repo["baseurl"]], "skip_if_unavailable": False}
        for key in ("sslclientcert", "sslclientkey", "sslcacert"):
            if repo.get(key):
                opts[key] = repo[key]
        if repo.get("sslclientcert"):
            opts["sslverify"] = True
        base.repos.add_new_repo(repo["id"], conf, **opts)
    base.fill_sack(load_system_repo=False, load_available_repos=True)
    try:
        base.read_comps(arch_filter=True)
    except dnf.exceptions.CompsError:
        pass
    return base


def _spec_present(base, spec: str) -> bool:
    if spec.startswith("@"):
        name = spec.lstrip("@^")
        comps = base.comps
        return comps is not None and (
            comps.environment_by_pattern(name) is not None
            or comps.group_by_pattern(name) is not None)
    query = base.sack.query().available()
    if query.filter(name=spec):
        return True
    return bool(query.filter(provides=spec))


def _mark_and_resolve(base, specs: list[str]) -> str:
    """Mark specs for install in a fresh goal and resolve. "" on success."""
    dnf, _hawkey = _import_dnf()
    base.reset(goal=True)
    # dnf's API matches environments and groups by "@name"; the
    # kickstart "@^environment" form is the same environment.
    marked = ["@" + s.lstrip("@^") if s.startswith("@") else s for s in specs]
    try:
        base.install_specs(marked)
        base.resolve(allow_erasing=False)
    except dnf.exceptions.MarkingErrors as exc:
        return str(exc)
    except dnf.exceptions.DepsolveError as exc:
        return str(exc)
    return ""


def resolve_roots(base, roots: list[str], optional: list[str]):
    """Resolve one install of the given roots. An optional root that is
    missing or does not resolve is dropped. Returns (install_set,
    missing_required, skipped_optional, problem). skipped_optional is a
    list of (root, reason)."""
    present, missing, skipped = [], [], []
    for spec in roots:
        if _spec_present(base, spec):
            present.append(spec)
        elif spec in optional:
            skipped.append((spec, "no repository has it"))
        else:
            missing.append(spec)
    required = [s for s in present if s not in optional]
    wanted = [s for s in present if s in optional]
    problem = _mark_and_resolve(base, required)
    if problem:
        return [], missing, skipped, problem
    accepted: list[str] = []
    for spec in wanted:
        trouble = _mark_and_resolve(base, required + accepted + [spec])
        if trouble:
            skipped.append((spec, f"does not resolve: {trouble.strip().splitlines()[-1].strip()}"))
        else:
            accepted.append(spec)
    problem = _mark_and_resolve(base, required + accepted)
    if problem:
        return [], missing, skipped, problem
    return list(base.transaction.install_set), missing, skipped, ""


# ---------------------------------------------------------------- sources

def request_sources(request: dict) -> dict[str, list[str]]:
    """The package list by source (the btb_packages keys, plus
    btb_packages_extra). Each source installs on its own host, so each is
    resolved as its own transaction. An old request with only a flat
    "roots" list is one source."""
    sources = request.get("sources")
    if not sources:
        return {"all": list(dict.fromkeys(request.get("roots", [])))}
    return {name: list(dict.fromkeys(roots)) for name, roots in sources.items() if roots}


@dataclass
class SourceResult:
    name: str
    install: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    skipped: list = field(default_factory=list)  # (root, reason)
    problem: str = ""


def resolve_sources(resolve, sources: dict[str, list[str]], optional: list[str]) -> list[SourceResult]:
    """Resolve every source as its own install transaction.

    One transaction for all roots hides a real failure: dnf may pick a
    different provider for a virtual requirement when a source installs
    alone than when the whole list is resolved together, and the provider
    it picked for the combined set is then missing from what that source
    needs. resolve(roots, optional) is resolve_roots bound to a dnf base.
    """
    return [SourceResult(name, *resolve(roots, optional)) for name, roots in sources.items()]


def skipped_by_package(results: list[SourceResult]) -> dict[str, dict]:
    """Skipped optional packages across the sources: {root: {"sources": [...], "reason": ...}}."""
    out: dict[str, dict] = {}
    for res in results:
        for spec, reason in res.skipped:
            entry = out.setdefault(spec, {"sources": [], "reason": reason})
            entry["sources"].append(res.name)
    return out


def format_skipped(skipped: dict[str, dict], notes: dict | None = None) -> list[str]:
    """One tab-separated line per package: name, sources, reason, note."""
    notes = notes or {}
    return [f"{name}\t{','.join(info['sources'])}\t{info['reason']}\t{notes.get(name, '')}".rstrip("\t")
            for name, info in sorted(skipped.items())]


def write_skipped(path: Path, skipped: dict[str, dict], notes: dict | None = None) -> None:
    """cache/trim/skipped-optional.txt. Always rewritten, so an empty
    file means nothing was dropped and a stale list never lingers."""
    path.write_text("".join(line + "\n" for line in format_skipped(skipped, notes)))


def warn_skipped(skipped: dict[str, dict], notes: dict | None = None) -> None:
    for line in format_skipped(skipped, notes):
        name, srcs, reason, *rest = (line.split("\t") + [""])[:4]
        note = f" {rest[0]}" if rest and rest[0] else ""
        print(f"[WARNING] optional package {name} is NOT staged (needed by {srcs}; {reason}).{note}",
              file=sys.stderr)


def _write_metadata_copy(repo, mdtype: str, dest: Path) -> bool:
    try:
        path = repo.get_metadata_path(mdtype)
    except Exception:  # noqa: BLE001
        path = ""
    if not path or not os.path.isfile(path):
        return False
    opener = open
    if path.endswith(".gz"):
        opener = gzip.open
    elif path.endswith(".xz"):
        opener = lzma.open
    with opener(path, "rb") as src, open(dest, "wb") as out:
        shutil.copyfileobj(src, out)
    os.chmod(dest, 0o644)
    return True


def extract_dvd_repodata(iso: Path, tree: str, dest: Path) -> str:
    """Copy one DVD tree's repodata out of the ISO (no mount, no root)."""
    stamp = dest / ".btb-dvd-stamp"
    st = iso.stat()
    want = f"{iso.resolve()} {st.st_size} {int(st.st_mtime)}\n"
    if stamp.is_file() and stamp.read_text() == want and (dest / "repodata" / "repomd.xml").is_file():
        return f"file://{dest}"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    subprocess.run(
        ["xorriso", "-osirrox", "on", "-indev", str(iso),
         "-extract", f"/{tree}/repodata", str(dest / "repodata")],
        check=True, capture_output=True, text=True)
    for path in dest.rglob("*"):
        os.chmod(path, 0o755 if path.is_dir() else 0o644)
    stamp.write_text(want)
    return f"file://{dest}"


def _repo_list(request: dict, staged: dict | None = None) -> list[dict]:
    """Repositories to load. select reads a synced repo upstream; closure
    reads its staged tree. A repo fetch does not sync (a CDN repo with no
    entitlement) is read from the DVD repodata fetch extracted, so EPEL's
    RHEL dependencies still resolve. Ansible writes those baseurls."""
    repos = []
    for repo in request["repos"]:
        item = dict(repo)
        if repo.get("sync") and staged is not None:
            item = {"id": repo["id"], "baseurl": f"file://{staged[repo['id']]}"}
        repos.append(item)
    return repos


def cmd_dvd_repodata(args) -> int:
    url = extract_dvd_repodata(Path(args.iso), args.tree, Path(args.dest))
    print(url)
    return 0


def cmd_select(args) -> int:
    request = json.loads(Path(args.request).read_text())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sources = request_sources(request)
    roots = list(dict.fromkeys(r for rs in sources.values() for r in rs))
    optional = list(request.get("optional", []))
    notes = dict(request.get("optional_notes") or {})
    floors = dict(request.get("floors") or {})
    exact = dict(request.get("exact") or {})
    repos = _repo_list(request)
    with tempfile.TemporaryDirectory(prefix="btb-trim-") as tmp:
        base = make_base(request, repos, Path(tmp))
        dnf, hawkey = _import_dnf()
        results = resolve_sources(lambda specs, opt: resolve_roots(base, specs, opt), sources, optional)
        failed = [r for r in results if r.missing or r.problem]
        if failed:
            for res in failed:
                for spec in res.missing:
                    print(f"MISSING root package or group in source {res.name}: {spec}", file=sys.stderr)
                if res.problem:
                    print(f"dnf could not resolve the package list of source {res.name}:\n"
                          + res.problem, file=sys.stderr)
            return 2
        skipped = skipped_by_package(results)
        write_skipped(Path(args.skipped) if args.skipped else out.parent / "skipped-optional.txt",
                      skipped, notes)
        warn_skipped(skipped, notes)
        # The union of every source's own install set: whatever any one
        # source needs when it installs alone is kept.
        install_set = [h for res in results for h in res.install]
        universe = DnfUniverse(base)
        seeds = list(dict.fromkeys(universe.wrap_transaction(install_set)))
        sel = select_packages(universe, seeds, floors, exact)
        if sel.errors:
            for err in sel.errors:
                print(err, file=sys.stderr)
            return 2
        summary = {"mode": "trimmed", "roots": len(roots),
                   "sources": {r.name: len(r.install) for r in results},
                   "skipped_optional": {k: v for k, v in sorted(skipped.items())},
                   "floors": sel.floors, "exact": exact,
                   "unresolved": sel.unresolved, "repos": {}}
        full = base.sack.query(flags=hawkey.IGNORE_MODULAR_EXCLUDES).available()
        for repo in request["repos"]:
            rid = repo["id"]
            kept = sorted(p for p in sel.keep if p.repo == rid)
            entry = {"sync": bool(repo.get("sync")), "kept": len(kept),
                     "kept_bytes": sum(p.size for p in kept)}
            if repo.get("sync"):
                every = full.filter(reponame=rid)
                entry["published"] = len(every)
                entry["published_bytes"] = sum(int(p.downloadsize or 0) for p in every)
                (out / f"{rid}.include").write_text("".join(p.nevra + "\n" for p in kept))
                (out / f"{rid}.reasons").write_text(
                    "".join(f"{p.nevra}\t{sel.reasons[p.nevra]}\n" for p in kept))
                for mdtype, suffix in (("modules", "modules.yaml"), ("group", "comps.xml")):
                    target = out / f"{rid}.{suffix}"
                    if target.exists():
                        target.unlink()
                    entry[mdtype] = _write_metadata_copy(base.repos[rid], mdtype, target)
                if not kept:
                    print(f"{rid}: the package list keeps nothing from this repository.",
                          file=sys.stderr)
            summary["repos"][rid] = entry
        (out / "selection.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        base.close()
    for rid, entry in summary["repos"].items():
        if entry["sync"]:
            print(f"{rid}: keep {entry['kept']} of {entry['published']} packages, "
                  f"{_gib(entry['kept_bytes'])} of {_gib(entry['published_bytes'])}")
    for res in results:
        print(f"source {res.name}: installs {len(res.install)} packages alone")
    if sel.unresolved:
        print(f"{len(sel.unresolved)} requirement(s) of kept packages have no provider; "
              "the closure check decides whether that matters.", file=sys.stderr)
    return 0


def closure_problems(universe: Universe, packages: Iterable[Pkg]) -> list[str]:
    """repoclosure: each package's requirements must have a provider."""
    problems = []
    for pkg in sorted(packages):
        for req in universe.requires(pkg):
            if not universe.providers(req):
                problems.append(f"{pkg.nevra} requires {req}, which no staged repository provides")
    return problems


def cmd_closure(args) -> int:
    request = json.loads(Path(args.request).read_text())
    staged = dict(item.split("=", 1) for item in args.staged)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    sources = request_sources(request)
    roots = list(dict.fromkeys(r for rs in sources.values() for r in rs))
    optional = list(request.get("optional", []))
    notes = dict(request.get("optional_notes") or {})
    repos = _repo_list(request, staged=staged)
    problems = []
    with tempfile.TemporaryDirectory(prefix="btb-closure-") as tmp:
        cache = Path(tmp) / "cache"
        local = dict(request, cachedir=str(cache))
        base = make_base(local, repos, Path(tmp))
        results = resolve_sources(lambda specs, opt: resolve_roots(base, specs, opt), sources, optional)
        for res in results:
            problems += [f"[{res.name}] missing from the staged repositories: {m}" for m in res.missing]
            if res.problem:
                problems.append(f"[{res.name}] dnf install of this source fails offline:\n" + res.problem)
        universe = DnfUniverse(base)
        synced = {r["id"] for r in request["repos"] if r.get("sync")}
        staged_pkgs = [p for p in universe._wrap_all(base.sack.query().available())
                       if p.repo in synced]
        if not args.no_repoclosure:
            problems += closure_problems(universe, staged_pkgs)
        base.close()
    skipped = skipped_by_package(results)
    write_skipped(Path(args.out).parent / "skipped-optional.txt", skipped, notes)
    warn_skipped(skipped, notes)
    for res in results:
        bad = bool(res.missing or res.problem)
        print(f"source {res.name}: {'FAILED' if bad else 'ok'}, "
              f"{len(res.install)} packages install offline from the staged repositories")
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        print("The staged repositories do not install the package list offline. "
              "Add the missing package to btb_packages_extra or pins/packages.yml.",
              file=sys.stderr)
        return 1
    print(f"Closure OK: {len(roots)} roots in {len(sources)} sources each resolve offline "
          f"from the staged repositories; {len(staged_pkgs)} staged packages have every "
          "requirement met. This is a fresh-install check, not a simulation of the "
          "dnf update that configure.sh runs on the DVD-installed set.")
    return 0


def cmd_ansible_closure(args) -> int:
    """Resolve an install of each exactly pinned package against only the
    staged repositories (plus the DVD repodata for a repository fetch
    does not sync) and list the RPMs that install needs. The caller
    installs that list in a throwaway container and runs the package."""
    request = json.loads(Path(args.request).read_text())
    staged = dict(item.split("=", 1) for item in args.staged)
    exact = dict(request.get("exact") or {})
    if not exact:
        print("No exact pins in btb_package_exact; nothing to install-test.")
        Path(args.out).write_text("")
        return 0
    repos = _repo_list(request, staged=staged)
    problems = []
    lines = []
    with tempfile.TemporaryDirectory(prefix="btb-ansible-closure-") as tmp:
        local = dict(request, cachedir=str(Path(tmp) / "cache"))
        base = make_base(local, repos, Path(tmp))
        dnf, hawkey = _import_dnf()
        synced = {r["id"] for r in request["repos"] if r.get("sync")}
        for name, spec in sorted(exact.items()):
            query = base.sack.query(flags=hawkey.IGNORE_MODULAR_EXCLUDES).available().filter(name=name)
            matches = [h for h in query if matches_pin(_wrap(h), spec)]
            if not matches:
                problems.append(f"{name} {spec} is not in the staged repositories")
                continue
            best = max(matches, key=lambda h: _EvrKey(_wrap(h).evr))
            pkg = _wrap(best)
            base.reset(goal=True)
            try:
                base.package_install(best)
                base.resolve(allow_erasing=False)
            except dnf.exceptions.DepsolveError as exc:
                problems.append(f"{pkg.nevra} does not install from the staged repositories:\n{exc}")
                continue
            for h in base.transaction.install_set:
                item = _wrap(h)
                location = h.location or f"{item.name}-{item.version}-{item.release}.{item.arch}.rpm"
                source = "staged" if item.repo in synced else "dvd"
                lines.append("\t".join([name, source, item.repo, location, item.nevra]))
            print(f"{name}: pinned {spec}, resolved {pkg.nevra} with "
                  f"{len(base.transaction.install_set)} packages")
        base.close()
    Path(args.out).write_text("".join(line + "\n" for line in sorted(lines)))
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        return 1
    return 0


def _gib(value: int) -> str:
    return f"{value / 1024 ** 3:.1f} GiB"


def cmd_report(args) -> int:
    selection = {}
    if args.mode == "trimmed" and args.selection and Path(args.selection).is_file():
        selection = json.loads(Path(args.selection).read_text())
    print(f"Repository sizes ({args.mode} mode). before = a full mirror, summed from the "
          "repository metadata (an estimate). after = the RPMs staged on disk (measured).")
    total_before = total_after = 0
    for item in args.staged:
        rid, path = item.split("=", 1)
        root = Path(path)
        rpms = list(root.rglob("*.rpm")) if root.is_dir() else []
        on_disk = sum(p.stat().st_size for p in rpms)
        entry = selection.get("repos", {}).get(rid, {})
        if not rpms and not entry.get("sync", bool(rpms)):
            print(f"  {rid}: not synced on this host (assemble links the DVD tree)")
            continue
        before = entry.get("published_bytes")
        if before is None and args.mode == "full":
            before = on_disk
        before_text = "n/a" if before is None else _gib(before)
        if entry.get("published") is not None:
            before_text += f" ({entry['published']} packages)"
        print(f"  {rid}: before {before_text}, after {_gib(on_disk)} ({len(rpms)} packages)")
        total_before += before or 0
        total_after += on_disk
    print(f"  total: before {_gib(total_before)}, after {_gib(total_after)}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_sel = sub.add_parser("select")
    p_sel.add_argument("--request", required=True)
    p_sel.add_argument("--out", required=True)
    p_sel.add_argument("--skipped", help="where to write skipped-optional.txt "
                       "(default: next to --out)")
    p_clo = sub.add_parser("closure")
    p_clo.add_argument("--request", required=True)
    p_clo.add_argument("--out", required=True)
    p_clo.add_argument("--staged", action="append", default=[], help="REPOID=DIR")
    p_clo.add_argument("--no-repoclosure", action="store_true",
                       help="only resolve the package list (full mode)")
    p_ac = sub.add_parser("ansible-closure")
    p_ac.add_argument("--request", required=True)
    p_ac.add_argument("--staged", action="append", default=[], help="REPOID=DIR")
    p_ac.add_argument("--out", required=True)
    p_dvd = sub.add_parser("dvd-repodata")
    p_dvd.add_argument("--iso", required=True)
    p_dvd.add_argument("--tree", required=True)
    p_dvd.add_argument("--dest", required=True)
    p_rep = sub.add_parser("report")
    p_rep.add_argument("--selection")
    p_rep.add_argument("--mode", default="trimmed")
    p_rep.add_argument("--staged", action="append", default=[], help="REPOID=DIR")
    args = parser.parse_args(argv)
    return {"select": cmd_select, "closure": cmd_closure, "report": cmd_report,
            "dvd-repodata": cmd_dvd_repodata,
            "ansible-closure": cmd_ansible_closure}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
