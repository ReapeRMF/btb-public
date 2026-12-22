"""Build-side checks that do not need a disk or a repository."""

from __future__ import annotations

import stat
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
VERDICT = ROOT / "scripts" / "rpm_signature_ok.sh"
REPOS = ROOT / "scripts" / "check-staged-repos.sh"
CACHE = ROOT / "scripts" / "verify-cache-iso.sh"
KEYS = ROOT / "scripts" / "require_pinned_key.py"


def verdict(lines: list[str]) -> int:
    completed = subprocess.run(
        ["bash", str(VERDICT)],
        input="\n".join(lines) + "\n",
        text=True,
        check=False,
        capture_output=True,
    )
    return completed.returncode


def test_path_containing_signatures_ok_is_not_a_pass() -> None:
    crafted = "/tmp/signatures OK/unsigned.rpm: digests OK"
    assert "signatures OK" in crafted
    assert verdict([crafted]) != 0
    assert verdict(["/srv/signatures OK/pkg.rpm: digests signatures NOT OK"]) != 0
    assert verdict(["signatures OK"]) != 0
    assert verdict(["pkg.rpm: signatures OK"]) != 0


def test_only_exact_signed_status_passes() -> None:
    assert verdict(["/srv/signatures OK/pkg.rpm: digests signatures OK"]) == 0
    assert verdict(["plain.rpm: digests signatures OK"]) == 0
    assert verdict(["plain.rpm: digests signatures OK", "other.rpm: digests OK"]) != 0


def stage_repo(tmp_path: Path, name: str, marker: str | None, rpms: int) -> Path:
    repo = tmp_path / "html" / "pub" / "repos" / name
    repo.mkdir(parents=True)
    if marker is not None:
        (repo / ".btb-reposync-ok").write_text(marker)
    for index in range(rpms):
        (repo / f"package-{index}.rpm").write_text("not an rpm")
    return tmp_path


def run_repos(stage: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(REPOS), str(stage), str(ROOT)],
        text=True,
        check=False,
        capture_output=True,
    )


def test_marker_count_must_match_current_rpms(tmp_path: Path) -> None:
    missing = run_repos(stage_repo(tmp_path / "missing", "epel", "ok\n", 1))
    assert missing.returncode != 0
    assert "packages=N" in missing.stderr

    empty = run_repos(stage_repo(tmp_path / "empty", "epel", "packages=0\n", 0))
    assert empty.returncode != 0
    assert "packages=0" in empty.stderr

    deleted = run_repos(stage_repo(tmp_path / "deleted", "epel", "packages=2\n", 0))
    assert deleted.returncode != 0
    assert "staged rpms=0" in deleted.stderr

    extra = run_repos(stage_repo(tmp_path / "extra", "epel", "packages=1\n", 2))
    assert extra.returncode != 0
    assert "packages=1" in extra.stderr


def test_unmarked_empty_repo_is_not_a_sync(tmp_path: Path) -> None:
    completed = run_repos(stage_repo(tmp_path, "baseos", None, 0))
    assert completed.returncode == 0


def test_unmarked_rpms_are_refused(tmp_path: Path) -> None:
    completed = run_repos(stage_repo(tmp_path, "epel", None, 1))
    assert completed.returncode != 0
    assert "clean sync" in completed.stderr


def test_cache_iso_is_rehashed_and_read_only(tmp_path: Path) -> None:
    iso = tmp_path / "rhel-dvd.verified.iso"
    iso.write_bytes(b"dvd-bytes")
    digest = subprocess.check_output(
        ["sha256sum", str(iso)], text=True
    ).split()[0]
    ok = subprocess.run(
        ["bash", str(CACHE), str(iso), digest],
        text=True,
        check=False,
        capture_output=True,
    )
    assert ok.returncode == 0
    assert stat.S_IMODE(iso.stat().st_mode) == 0o444
    iso.chmod(0o644)
    iso.write_bytes(b"replaced")
    iso.chmod(0o644)
    bad = subprocess.run(
        ["bash", str(CACHE), str(iso), digest],
        text=True,
        check=False,
        capture_output=True,
    )
    assert bad.returncode != 0
    assert digest in bad.stderr


def test_primary_fingerprints_ignore_subkeys() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("require_pinned_key", KEYS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    colon = textwrap.dedent(
        """\
        pub:-:4096:1:199E2F91FD431D51:1:::-:::scSC::::::23::0:
        fpr:::::::::567E347AD0044ADE55BA8A5F199E2F91FD431D51:
        uid:-::::1::RELEASE KEY <release@example>:
        sub:-:4096:1:AAAAAAAAAAAAAAA:1::::::s:
        fpr:::::::::FF8AD1344597106ECE813B918A3872BF3228467C:
        """
    )
    assert module.primary_fingerprints(colon) == [
        "567E347AD0044ADE55BA8A5F199E2F91FD431D51"
    ]


def test_vendored_keys_match_the_pins() -> None:
    if subprocess.run(["gpg", "--version"], capture_output=True).returncode != 0:
        pytest.skip("gpg is not installed")
    release = ROOT / "collections/drive_builder/roles/btb/files/keys/redhat-release-2.asc"
    epel = ROOT / "collections/drive_builder/roles/btb/files/keys/RPM-GPG-KEY-EPEL-9"
    for path, pin in ((release, "redhat-release-2"), (epel, "epel-9")):
        completed = subprocess.run(
            ["python3", str(KEYS), str(path), pin],
            text=True,
            check=False,
            capture_output=True,
        )
        assert completed.returncode == 0, completed.stderr
    host = "/etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release"
    script = (ROOT / "scripts/check-staged-repos.sh").read_text()
    assert host not in script
    reposync = (ROOT / "collections/drive_builder/roles/btb/tasks/reposync.yml").read_text()
    assert host not in reposync


def test_checksum_verifier_pins_the_key_before_import() -> None:
    script = (ROOT / "scripts/verify-signed-checksum.sh").read_text()
    import_at = script.index("gpg --batch --homedir")
    pin_at = script.index("require_pinned_key.py")
    assert pin_at < import_at
