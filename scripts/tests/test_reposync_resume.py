"""Reposync keeps verified work and trusts only the pinned key.

The role's reposync.yml runs for real through ansible-playbook. dnf,
rpm, and rpmkeys are small stubs on PATH, so no network, rpm database,
or root is needed:

- dnf repoquery lists the stub repository. dnf reposync copies each
  source package that is missing or differs from the staged copy (as
  real dnf does after its checksum check), honors --delete, records its
  argv, and can stop with an error after N downloads.
- rpmkeys --import records the key's primary fingerprint (read with
  gpg) in the keyring directory. rpmkeys --checksig passes a file only
  when it holds "signed:" content and the keyring has a key.
- rpm -q gpg-pubkey prints the recorded fingerprints.

The real dnf behavior these stubs stand in for (dnf5 "No corresponding
key was found." against the host rpmdb, and a clean non-root sync with
--installroot on the private keyring, on dnf5 and dnf4) is in
docs/reposync.md.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ROLES = ROOT / "collections" / "drive_builder" / "roles"
KEYS = ROLES / "btb" / "files" / "keys"
KEYRING = ROOT / "scripts" / "reposync-keyring.sh"
PRUNE = ROOT / "scripts" / "prune-unverified-rpms.sh"
EPEL_FPR = "ff8ad1344597106ece813b918a3872bf3228467c"

DNF_STUB = r'''#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path
argv = sys.argv[1:]
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(argv) + "\n")
source = Path(os.environ["STUB_SOURCE"])
pkgs = sorted(p for p in source.iterdir() if p.suffix == ".rpm")
# includepkgs= (trimmed mode) limits both repoquery and reposync, as in dnf.
if "--config" in argv:
    for line in open(argv[argv.index("--config") + 1]):
        if line.startswith("includepkgs="):
            keep = set(line.split("=", 1)[1].split())
            pkgs = [p for p in pkgs if p.stem in keep]
if argv[0] == "repoquery":
    # Behave like the real tools for the --queryformat value (seen on
    # public EPEL Next 9 metadata, 2026-12-09):
    #   %{nevra}            dnf5 5.4.9 prints it literally with no newline;
    #                       dnf4 4.14 exits 1, 'Package' object has no
    #                       attribute 'nevra'.
    #   explicit tags + \n  both print one line per package; dnf4 also
    #                       prints a blank line between packages.
    fmt = argv[argv.index("--queryformat") + 1] if "--queryformat" in argv else ""
    flavor = os.environ.get("STUB_DNF", "dnf5")
    if "%{nevra}" in fmt:
        if flavor == "dnf4":
            print("Error: 'Package' object has no attribute 'nevra'", file=sys.stderr)
            sys.exit(1)
        sys.stdout.write(fmt.replace("\\n", ""))
        sys.exit(0)
    names = [p.stem for p in pkgs] + os.environ.get("STUB_GHOSTS", "").split()
    newline = fmt.endswith("\\n")
    for name in names:
        sys.stdout.write(name + ("\n" if newline else ""))
        if flavor == "dnf4" and newline:
            sys.stdout.write("\n")
    sys.exit(0)
assert argv[0] == "reposync", argv
def opt(name):
    return argv[argv.index(name) + 1]
dest = Path(opt("--download-path")) / opt("--repoid")
dest.mkdir(parents=True, exist_ok=True)
fail_after = int(os.environ.get("STUB_FAIL_AFTER", "-1"))
done = 0
for p in pkgs:
    target = dest / p.name
    if target.is_file() and target.read_bytes() == p.read_bytes():
        print(f">>> Already downloaded {p.name}")
        continue
    if done == fail_after:
        print(f"Removing '{target}' with failing OpenPGP check: No corresponding key was found.", file=sys.stderr)
        sys.exit(1)
    shutil.copyfile(p, target)
    done += 1
    with open(os.environ["STUB_LOG"], "a") as log:
        log.write("download " + p.name + "\n")
if "--delete" in argv:
    names = {p.name for p in pkgs}
    for staged in dest.rglob("*.rpm"):
        if staged.name not in names:
            staged.unlink()
            print(f"[DELETED] {staged}")
'''

RPMKEYS_STUB = r'''#!/usr/bin/env python3
import os, subprocess, sys, tempfile
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index("--root") + 1]) if "--root" in argv else None
keys = root / "stub-keys" if root else None
if "--import" in argv:
    keyfile = argv[argv.index("--import") + 1]
    with tempfile.TemporaryDirectory() as home:
        out = subprocess.run(["gpg", "--batch", "--homedir", home, "--show-keys", "--with-colons", keyfile],
                             capture_output=True, text=True, check=True).stdout
    fpr = next(l.split(":")[9] for l in out.splitlines() if l.startswith("fpr:"))
    with open(keys, "a") as handle:
        handle.write(fpr.lower() + "\n")
        extra = os.environ.get("STUB_EXTRA_KEY")
        if extra:
            handle.write(extra + "\n")
    sys.exit(0)
if "--checksig" in argv:
    path = argv[-1]
    trusted = keys is not None and keys.is_file() and keys.read_text().strip()
    if trusted and Path(path).read_bytes().startswith(b"signed:"):
        print(f"{path}: digests signatures OK")
        sys.exit(0)
    print(f"{path}: digests SIGNATURES NOT OK")
    sys.exit(1)
sys.exit(2)
'''

RPM_STUB = r'''#!/usr/bin/env python3
import sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index("--root") + 1])
keys = root / "stub-keys"
if "-q" in argv and "gpg-pubkey" in argv:
    if not keys.is_file() or not keys.read_text().strip():
        print("package gpg-pubkey is not installed")
        sys.exit(1)
    sys.stdout.write(keys.read_text())
    sys.exit(0)
sys.exit(2)
'''


def _need_gpg() -> None:
    if shutil.which("gpg") is None:
        pytest.skip("gpg is not installed")


def _ansible(command: str) -> str:
    found = shutil.which(command)
    return found or str(Path(sys.executable).with_name(command))


class Rig:
    # These tests cover the resume and key behavior shared by both
    # modes. They run in full mode, so no selection is needed;
    # test_reposync_trim.py runs the same rig in trimmed mode.
    mode = "full"

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, body in (("dnf", DNF_STUB), ("rpmkeys", RPMKEYS_STUB), ("rpm", RPM_STUB)):
            path = self.bin / name
            path.write_text(body.replace("/usr/bin/env python3", sys.executable, 1))
            path.chmod(0o755)
        self.source = tmp / "source"
        self.source.mkdir()
        self.stage = tmp / "stage"
        self.cache = tmp / "cache"
        self.log = tmp / "dnf.log"
        self.repo = self.stage / "html" / "pub" / "repos" / "epel"

    def publish(self, *names: str) -> None:
        for old in self.source.glob("*.rpm"):
            old.unlink()
        for name in names:
            (self.source / name).write_text(f"signed:{name}")

    def env(self, **extra: str) -> dict[str, str]:
        env = os.environ.copy()
        for key in ("ANSIBLE_CONFIG", "ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_COLLECTIONS_PATHS"):
            env.pop(key, None)
        env["PATH"] = f"{self.bin}{os.pathsep}{env['PATH']}"
        env["STUB_LOG"] = str(self.log)
        env["STUB_SOURCE"] = str(self.source)
        env["ANSIBLE_ROLES_PATH"] = str(ROLES)
        env["ANSIBLE_FORCE_COLOR"] = "0"
        env["ANSIBLE_PYTHON_INTERPRETER"] = sys.executable
        env.update(extra)
        return env

    def run(self, **extra: str) -> subprocess.CompletedProcess[str]:
        play = [
            {
                "hosts": "localhost",
                "gather_facts": False,
                "vars": {
                    "btb_root": str(ROOT),
                    "drive_stage": str(self.stage),
                    "cache_dir": str(self.cache),
                    "btb_reposync_mode": self.mode,
                    "repo": {
                        "id": "epel",
                        "baseurl": "https://mirror.example.invalid/epel/9/Everything/x86_64",
                        "auth": "none",
                        "dest": "html/pub/repos/epel",
                    },
                },
                "tasks": [
                    {
                        "ansible.builtin.file": {"path": "{{ cache_dir }}/repos", "state": "directory", "mode": "0755"}
                    },
                    {"ansible.builtin.include_role": {"name": "btb", "tasks_from": "reposync.yml"}},
                ],
            }
        ]
        playbook = self.tmp / "play.yml"
        playbook.write_text(yaml.safe_dump(play, sort_keys=False))
        return subprocess.run(
            [_ansible("ansible-playbook"), "-i", "localhost,", "-c", "local", str(playbook)],
            cwd=str(self.tmp),
            env=self.env(**extra),
            text=True,
            capture_output=True,
            check=False,
        )

    def calls(self) -> list[list[str]]:
        if not self.log.is_file():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line.startswith("[")]

    def downloads(self) -> list[str]:
        if not self.log.is_file():
            return []
        return [line.split(" ", 1)[1] for line in self.log.read_text().splitlines() if line.startswith("download ")]

    def reset_log(self) -> None:
        if self.log.exists():
            self.log.unlink()

    def marker(self) -> Path:
        return self.repo / ".btb-reposync-ok"


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    _need_gpg()
    return Rig(tmp_path)


def _ok(result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 0, result.stdout + result.stderr


def test_failed_sync_keeps_files_and_writes_no_marker(rig: Rig) -> None:
    rig.publish("a-1.rpm", "b-1.rpm", "c-1.rpm", "d-1.rpm")
    failed = rig.run(STUB_FAIL_AFTER="2")
    assert failed.returncode != 0
    assert sorted(p.name for p in rig.repo.glob("*.rpm")) == ["a-1.rpm", "b-1.rpm"]
    assert not rig.marker().exists()


def test_rerun_resumes_without_downloading_verified_files(rig: Rig) -> None:
    rig.publish("a-1.rpm", "b-1.rpm", "c-1.rpm", "d-1.rpm")
    assert rig.run(STUB_FAIL_AFTER="2").returncode != 0
    kept = {p.name: p.stat().st_ino for p in rig.repo.glob("*.rpm")}
    assert sorted(kept) == ["a-1.rpm", "b-1.rpm"]
    rig.reset_log()
    _ok(rig.run())
    assert rig.downloads() == ["c-1.rpm", "d-1.rpm"]
    for name, inode in kept.items():
        assert (rig.repo / name).stat().st_ino == inode
    assert rig.marker().read_text().strip() == "packages=4"


def test_bad_file_alone_is_removed_and_replaced(rig: Rig) -> None:
    rig.publish("a-1.rpm", "b-1.rpm", "c-1.rpm")
    rig.repo.mkdir(parents=True)
    for name in ("a-1.rpm", "c-1.rpm"):
        (rig.repo / name).write_text(f"signed:{name}")
    (rig.repo / "b-1.rpm").write_text("tampered")
    keep_a = (rig.repo / "a-1.rpm").stat().st_ino
    keep_c = (rig.repo / "c-1.rpm").stat().st_ino
    result = rig.run()
    _ok(result)
    assert "Removed " in result.stdout and "b-1.rpm" in result.stdout
    assert rig.downloads() == ["b-1.rpm"]
    assert (rig.repo / "b-1.rpm").read_text() == "signed:b-1.rpm"
    assert (rig.repo / "a-1.rpm").stat().st_ino == keep_a
    assert (rig.repo / "c-1.rpm").stat().st_ino == keep_c
    audit = (rig.cache / "reposync-removed" / "epel.log").read_text()
    assert "b-1.rpm" in audit and "a-1.rpm" not in audit
    assert rig.marker().read_text().strip() == "packages=3"


def test_marker_only_after_clean_finish_and_stale_marker_dropped(rig: Rig) -> None:
    rig.publish("a-1.rpm", "b-1.rpm")
    _ok(rig.run())
    assert rig.marker().read_text().strip() == "packages=2"
    # A clean marker skips the whole sync.
    rig.reset_log()
    _ok(rig.run())
    assert not any(c[0] == "reposync" for c in rig.calls())
    # A count that no longer matches drops only the marker, and a failed
    # sync leaves no marker behind.
    rig.publish("a-1.rpm", "b-1.rpm", "c-1.rpm")
    (rig.repo / "a-1.rpm").unlink()
    failed = rig.run(STUB_FAIL_AFTER="0")
    assert failed.returncode != 0
    assert not rig.marker().exists()
    assert (rig.repo / "b-1.rpm").is_file()


def test_sync_passes_delete_gpgcheck_and_private_keyring(rig: Rig) -> None:
    rig.publish("a-1.rpm", "b-1.rpm")
    rig.repo.mkdir(parents=True)
    (rig.repo / "retired-1.rpm").write_text("signed:retired-1.rpm")
    _ok(rig.run())
    sync = next(c for c in rig.calls() if c[0] == "reposync")
    assert "--gpgcheck" in sync
    assert "--delete" in sync
    keyring = sync[sync.index("--installroot") + 1]
    assert keyring == str(rig.cache / "reposync-keyring" / "epel")
    assert (Path(keyring) / "stub-keys").read_text().split() == [EPEL_FPR]
    assert not (rig.repo / "retired-1.rpm").exists()
    assert rig.marker().read_text().strip() == "packages=2"


def test_count_assert_still_blocks_the_marker(rig: Rig) -> None:
    rig.publish("a-1.rpm", "b-1.rpm")
    result = rig.run(STUB_GHOSTS="ghost-1")
    assert result.returncode != 0
    assert "publishes 3 packages" in result.stdout
    assert not rig.marker().exists()
    assert sorted(p.name for p in rig.repo.glob("*.rpm")) == ["a-1.rpm", "b-1.rpm"]


# --- the key preflight -------------------------------------------------------


def _keyring(tmp: Path, key: Path, pin: str, **env: str) -> subprocess.CompletedProcess[str]:
    run_env = os.environ.copy()
    run_env.update(env)
    return subprocess.run(
        ["bash", str(KEYRING), str(tmp / "cache" / "reposync-keyring" / "epel"), str(key), pin, str(ROOT)],
        text=True,
        capture_output=True,
        check=False,
        env=run_env,
    )


def test_preflight_passes_with_the_pinned_key(rig: Rig) -> None:
    result = _keyring(rig.tmp, KEYS / "RPM-GPG-KEY-EPEL-9", "epel-9", PATH=rig.env()["PATH"])
    assert result.returncode == 0, result.stderr
    assert EPEL_FPR in result.stdout


def test_preflight_fails_clearly_with_a_missing_key(rig: Rig) -> None:
    result = _keyring(rig.tmp, rig.tmp / "nope.asc", "epel-9", PATH=rig.env()["PATH"])
    assert result.returncode != 0
    assert "Reposync key preflight failed" in result.stderr
    assert "missing" in result.stderr


def test_preflight_fails_clearly_with_the_wrong_key(rig: Rig) -> None:
    result = _keyring(rig.tmp, KEYS / "redhat-release-2.asc", "epel-9", PATH=rig.env()["PATH"])
    assert result.returncode != 0
    assert "not the pinned epel-9 key" in result.stderr


def test_preflight_fails_when_the_keyring_holds_another_key(rig: Rig) -> None:
    result = _keyring(
        rig.tmp,
        KEYS / "RPM-GPG-KEY-EPEL-9",
        "epel-9",
        PATH=rig.env()["PATH"],
        STUB_EXTRA_KEY="f" * 40,  # an obviously fake second key
    )
    assert result.returncode != 0
    assert "holds 2 keys" in result.stderr


def test_preflight_stops_the_play_before_any_download(rig: Rig) -> None:
    """A vendored key that fails the pin stops reposync.yml before repoquery or reposync."""
    rig.publish("a-1.rpm")
    roles = rig.tmp / "roles"
    shutil.copytree(ROLES / "btb", roles / "btb")
    (roles / "btb" / "files" / "keys" / "RPM-GPG-KEY-EPEL-9").write_text("not a key\n")
    result = rig.run(ANSIBLE_ROLES_PATH=str(roles))
    assert result.returncode != 0
    assert not any(c[0] in ("reposync", "repoquery") for c in rig.calls())
    assert not list(rig.repo.glob("*.rpm"))


def test_preflight_refuses_an_unexpected_directory(tmp_path: Path) -> None:
    _need_gpg()
    target = tmp_path / "somewhere"
    target.mkdir()
    (target / "keep.txt").write_text("keep")
    result = subprocess.run(
        ["bash", str(KEYRING), str(target), str(KEYS / "RPM-GPG-KEY-EPEL-9"), "epel-9", str(ROOT)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Refusing to rebuild" in result.stderr
    assert (target / "keep.txt").is_file()


def _raw_keyring(path: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(KEYRING), path, str(KEYS / "RPM-GPG-KEY-EPEL-9"), "epel-9", str(ROOT)],
        text=True,
        capture_output=True,
        check=False,
        cwd=cwd,
    )


def test_guard_refuses_a_dotdot_path_and_keeps_the_victim(tmp_path: Path) -> None:
    _need_gpg()
    (tmp_path / "c" / "reposync-keyring" / "x").mkdir(parents=True)
    victim = tmp_path / "victim" / "etc2"
    victim.mkdir(parents=True)
    (victim / "keep.txt").write_text("keep")
    crafted = f"{tmp_path}/c/reposync-keyring/x/../../../victim/etc2"
    result = _raw_keyring(crafted)
    assert result.returncode != 0
    assert "Refusing to rebuild" in result.stderr
    assert (victim / "keep.txt").read_text() == "keep"
    assert not (victim / "var").exists()


def test_guard_refuses_a_symlinked_keyring_parent_and_keeps_the_outside(tmp_path: Path) -> None:
    _need_gpg()
    (tmp_path / "s").mkdir()
    outside = tmp_path / "outside"
    (outside / "data").mkdir(parents=True)
    (outside / "data" / "keep.txt").write_text("keep")
    (tmp_path / "s" / "reposync-keyring").symlink_to(outside)
    result = _raw_keyring(str(tmp_path / "s" / "reposync-keyring" / "data"))
    assert result.returncode != 0
    assert "is a symlink" in result.stderr
    assert (outside / "data" / "keep.txt").read_text() == "keep"


def test_guard_refuses_a_symlink_in_place_of_the_keyring(tmp_path: Path) -> None:
    _need_gpg()
    (tmp_path / "k" / "reposync-keyring").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (tmp_path / "k" / "reposync-keyring" / "epel").symlink_to(outside)
    result = _raw_keyring(str(tmp_path / "k" / "reposync-keyring" / "epel"))
    assert result.returncode != 0
    assert "is a symlink" in result.stderr
    assert (outside / "keep.txt").is_file()


def test_guard_refuses_before_creating_any_directory(tmp_path: Path) -> None:
    """A refused path leaves nothing behind: the guard runs before mkdir."""
    _need_gpg()
    result = _raw_keyring(str(tmp_path / "cache" / "not-a-keyring" / "epel"))
    assert result.returncode != 0
    assert "Refusing to rebuild" in result.stderr
    assert not (tmp_path / "cache").exists()
    # A missing cache above a correctly named reposync-keyring is created.
    result = _raw_keyring(str(tmp_path / "new" / "deep" / "reposync-keyring" / "epel"))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "new" / "deep" / "reposync-keyring" / "epel").is_dir()


def test_guard_walks_up_a_bare_relative_path_from_the_current_directory(tmp_path: Path) -> None:
    """A relative keyring path whose first parts are missing is created under the
    current directory. The walk-up must not jump to "/" (it once planned mkdir /zz)."""
    _need_gpg()
    result = _raw_keyring("zz52/reposync-keyring/epel", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "zz52" / "reposync-keyring" / "epel").is_dir()
    assert "could not create /" not in result.stderr
    # The shortest form: the parent is the first (and only) missing part.
    result = _raw_keyring("reposync-keyring/epel", cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "reposync-keyring" / "epel").is_dir()


def test_guard_refuses_a_misnamed_bare_relative_path_and_creates_nothing(tmp_path: Path) -> None:
    _need_gpg()
    result = _raw_keyring("zz52/not-a-keyring/epel", cwd=tmp_path)
    assert result.returncode != 0
    assert "Refusing to rebuild" in result.stderr
    assert not (tmp_path / "zz52").exists()


def test_guard_accepts_a_normal_keyring_path(tmp_path: Path) -> None:
    _need_gpg()
    result = _raw_keyring(str(tmp_path / "cache" / "reposync-keyring" / "epel"))
    assert result.returncode == 0, result.stderr


def test_completed_repo_skips_the_keyring_without_rpm_tools(rig: Rig) -> None:
    """A repo with a valid marker is skipped without rpm or rpmkeys, as on main."""
    rig.publish("a-1.rpm", "b-1.rpm")
    _ok(rig.run())
    assert rig.marker().read_text().strip() == "packages=2"
    keyring = rig.cache / "reposync-keyring" / "epel"
    shutil.rmtree(keyring)
    # gpg stays real: the earlier pinned-key check (same as on main) uses it.
    for tool in ("rpm", "rpmkeys"):
        failing = rig.bin / tool
        failing.write_text("#!/bin/sh\necho no rpm tools >&2\nexit 1\n")
        failing.chmod(0o755)
    rig.reset_log()
    result = rig.run()
    _ok(result)
    assert "Build and check the private signing keyring" in result.stdout
    assert not keyring.exists()
    assert not rig.calls() or not any(c[0] == "reposync" for c in rig.calls())


def test_preflight_with_real_rpm(tmp_path: Path) -> None:
    """With real rpm tools (CI has none), the pinned key lands in a private keyring without root."""
    _need_gpg()
    if shutil.which("rpmkeys") is None or shutil.which("rpm") is None:
        pytest.skip("rpm and rpmkeys are not installed")
    good = _keyring(tmp_path, KEYS / "RPM-GPG-KEY-EPEL-9", "epel-9")
    assert good.returncode == 0, good.stderr
    bad = _keyring(tmp_path, KEYS / "redhat-release-2.asc", "epel-9")
    assert bad.returncode != 0


def test_prune_lists_and_removes_only_failing_files(tmp_path: Path) -> None:
    _need_gpg()
    rig = Rig(tmp_path)
    keyring = tmp_path / "cache" / "reposync-keyring" / "epel"
    assert _keyring(tmp_path, KEYS / "RPM-GPG-KEY-EPEL-9", "epel-9", PATH=rig.env()["PATH"]).returncode == 0
    rig.repo.mkdir(parents=True)
    (rig.repo / "good-1.rpm").write_text("signed:good")
    (rig.repo / "short-1.rpm").write_text("truncat")
    audit = tmp_path / "cache" / "reposync-removed" / "epel.log"
    result = subprocess.run(
        ["bash", str(PRUNE), str(rig.repo), str(keyring), str(audit), str(ROOT)],
        text=True,
        capture_output=True,
        check=False,
        env=rig.env(),
    )
    assert result.returncode == 0, result.stderr
    assert f"Removed {rig.repo / 'short-1.rpm'}: " in result.stdout
    assert "Kept 1 staged RPMs, removed 1." in result.stdout
    assert (rig.repo / "good-1.rpm").is_file()
    assert not (rig.repo / "short-1.rpm").exists()
    assert "short-1.rpm" in audit.read_text()



# --- the published-package count ---------------------------------------------

GOOD_FORMAT = "%{name}-%{epoch}:%{version}-%{release}.%{arch}\\n"


def _repoquery_formats(rig: Rig) -> list[str]:
    formats = []
    for call in rig.calls():
        if call and call[0] == "repoquery" and "--queryformat" in call:
            formats.append(call[call.index("--queryformat") + 1])
    return formats


def test_published_count_uses_explicit_tags_on_both_dnf_versions(rig: Rig) -> None:
    rig.publish("a-1.rpm", "b-1.rpm", "c-1.rpm")
    for flavor in ("dnf5", "dnf4"):
        rig.reset_log()
        if rig.marker().exists():
            rig.marker().unlink()
        result = rig.run(STUB_DNF=flavor)
        _ok(result)
        assert _repoquery_formats(rig) == [GOOD_FORMAT]
        assert rig.marker().read_text().strip() == "packages=3"


def test_old_nevra_format_is_refused_before_any_download(rig: Rig, tmp_path: Path) -> None:
    # The old task passed %{nevra}. dnf5 prints that literally with no
    # newline, which the old code counted as 1 published package.
    tasks = yaml.safe_load(
        (ROLES / "btb" / "tasks" / "reposync.yml").read_text()
    )
    count_task = next(t for t in tasks if t["name"].startswith("Count packages published"))
    argv = count_task["ansible.builtin.command"]["argv"]
    argv[argv.index("--queryformat") + 1] = "%{nevra}"
    old_roles = tmp_path / "old-roles"
    shutil.copytree(ROLES, old_roles)
    (old_roles / "btb" / "tasks" / "reposync.yml").write_text(yaml.safe_dump(tasks, sort_keys=False))

    rig.publish("a-1.rpm", "b-1.rpm")
    result = rig.run(ANSIBLE_ROLES_PATH=str(old_roles))
    assert result.returncode != 0
    assert "Could not count the packages that epel publishes" in result.stdout
    assert not rig.marker().exists()
    assert rig.downloads() == []


def test_zero_published_packages_is_refused(rig: Rig) -> None:
    rig.publish()
    result = rig.run()
    assert result.returncode != 0
    assert "Could not count the packages that epel publishes" in result.stdout
    assert not rig.marker().exists()
