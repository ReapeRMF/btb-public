"""The directory stager matches the overlay replay.

The replay keeps the historical assemble and refresh commands and adds
the flat-layout copies. oemdrv-manifest.sh --diff of the stager against
that replay must be empty, and a second stage into the same directory
must not change the manifest.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HISTORICAL = "e601cb1ea42d5bd71bf4e65b08cd8729fbe0ef8e"
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
MANIFEST = ROOT / "scripts" / "oemdrv-manifest.sh"
ASSEMBLE_BASELINE = (
    Path(__file__).resolve().parent / "oemdrv" / "baseline-assemble-overlay.sh"
)
REFRESH_BASELINE = (
    Path(__file__).resolve().parent / "oemdrv" / "baseline-refresh-overlay.sh"
)
UNTOUCHED = (
    ROOT / "payload/ks.cfg",
    ROOT / "payload/grub.cfg",
    ROOT / "payload/syslinux.cfg",
    ROOT / "pins/versions.yml",
)
# These lines are the flat layout or the collection source path. They
# are not in the historical assemble or refresh scripts. Every other
# overlay line still has to be.
FLAT_LAYOUT_LINES = {
    'if [ ! -d "$root/collections/edge_host/roles" ] || [ ! -d "$root/collections/edge_host/playbooks" ]; then',
    '    echo "collections/edge_host is absent. The host play is copied from that tree." >&2',
    'cp -a "$root/collections/edge_host/roles" "$mnt/ansible/roles"',
    'cp -a "$root/collections/edge_host/playbooks" "$mnt/ansible/playbooks"',
    'cp -a "$root/collections/edge_host/group_vars" "$mnt/ansible/group_vars"',
    'cp -a "$root/collections/edge_host/host_vars" "$mnt/ansible/host_vars"',
    'install -m 0644 "$root/collections/edge_host/ansible.cfg" "$mnt/ansible/ansible.cfg"',
    'install -m 0644 "$root/collections/edge_host/hosts.yml" "$mnt/ansible/hosts.yml"',
    'bash "$root/scripts/stage-version-pins.sh" "$root" "$mnt/ansible"',
    '    "$root/collections/edge_host/roles/" "$mnt/ansible/roles/"',
    '    "$root/collections/edge_host/playbooks/" "$mnt/ansible/playbooks/"',
    '    "$root/collections/edge_host/group_vars/" "$mnt/ansible/group_vars/"',
    '    "$root/collections/edge_host/host_vars/" "$mnt/ansible/host_vars/"',
    'install -D -m 0644 "$root/collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml" "$mnt/imageset/4.20.36/ocp-isc.yaml"',
    'install -D -m 0644 "$root/collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml" \\',
}


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        check=True,
        text=True,
        capture_output=True,
    )


def _manifest(path: Path) -> str:
    return _run(["bash", str(MANIFEST), str(path)]).stdout


def _diff(left: Path, right: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(MANIFEST), "--diff", str(left), str(right)],
        text=True,
        capture_output=True,
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _overlay_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    marker = "# overlay-from-main:begin\n"
    start = text.index(marker) + len(marker)
    end = text.index("# overlay-from-main:end\n")
    lines: list[str] = []
    for line in text[start:end].splitlines():
        stripped = line.strip()
        if stripped in {"", "else", "fi"} or stripped.startswith("#"):
            continue
        lines.append(line)
    return lines


def _require_historical() -> None:
    probe = subprocess.run(
        ["git", "-C", str(ROOT), "cat-file", "-e", f"{HISTORICAL}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        message = (
            f"commit {HISTORICAL} is not in this checkout "
            "(tarball, shallow clone, or air-gapped copy)"
        )
        if os.environ.get("CI"):
            pytest.fail(
                f"{message}. CI must have a full history (fetch-depth: 0)."
            )
        pytest.skip(message)


def resolved_site_env() -> Path:
    result = _run(["bash", str(ROOT / "scripts/site-env-path.sh"), str(ROOT)])
    return Path(result.stdout.strip())


def test_baseline_commands_come_from_main() -> None:
    _require_historical()
    assemble = subprocess.check_output(
        ["git", "show", f"{HISTORICAL}:scripts/assemble-drive.sh"],
        cwd=ROOT,
        text=True,
    )
    refresh = subprocess.check_output(
        ["git", "show", f"{HISTORICAL}:scripts/refresh-automation.sh"],
        cwd=ROOT,
        text=True,
    )
    extra_assemble = [
        line for line in _overlay_lines(ASSEMBLE_BASELINE) if line not in assemble
    ]
    extra_refresh = [
        line for line in _overlay_lines(REFRESH_BASELINE) if line not in refresh
    ]
    assert set(extra_assemble) | set(extra_refresh) == FLAT_LAYOUT_LINES
    # Five of these are the flat layout. The rest are the same commands
    # with a collection source path, which is not in the historical scripts.
    # The imageset config source moved with the drive builder.
    assert len(extra_assemble) == 10
    assert len(extra_refresh) == 8
    for line in extra_assemble + extra_refresh:
        assert line in FLAT_LAYOUT_LINES


def test_assemble_overlay_matches_main_and_is_idempotent(tmp_path: Path) -> None:
    before = {path: _digest(path) for path in UNTOUCHED}
    pins = ROOT / "collections/edge_host/group_vars/all/versions.yml"
    assert pins.is_symlink()
    new = tmp_path / "new"
    base = tmp_path / "base"
    new.mkdir()
    base.mkdir()
    _run(["bash", str(STAGER), str(ROOT), str(new)])
    _run(["bash", str(ASSEMBLE_BASELINE), str(ROOT), str(base)])
    diff = _diff(new, base)
    assert diff.returncode == 0, diff.stdout + diff.stderr
    assert diff.stdout == ""
    first = _manifest(new)
    assert first
    _run(["bash", str(STAGER), str(ROOT), str(new)])
    second = _manifest(new)
    assert first == second
    again = _diff(new, base)
    assert again.returncode == 0, again.stdout + again.stderr
    assert again.stdout == ""
    if not (ROOT / "reference/old-edge/ocp-rpms").is_dir():
        assert not (new / "ocp-rpms").exists()
        assert not (base / "ocp-rpms").exists()
    site_src = resolved_site_env()
    assert (new / "site.env").read_bytes() == site_src.read_bytes()
    assert (base / "site.env").read_bytes() == site_src.read_bytes()
    assert (new / "ks.cfg").read_bytes() == (ROOT / "payload/ks.cfg").read_bytes()
    assert pins.is_symlink()
    assert {path: _digest(path) for path in UNTOUCHED} == before


def test_refresh_overlay_matches_main_and_is_idempotent(tmp_path: Path) -> None:
    new = tmp_path / "new"
    base = tmp_path / "base"

    def seed(dest: Path) -> None:
        dest.mkdir()
        ks = dest / "ks.cfg"
        ks.write_text("leave-this-kickstart\n")
        os.chmod(ks, 0o644)
        roles = dest / "ansible" / "roles"
        roles.mkdir(parents=True)
        (roles / "cached.pyc").write_bytes(b"pyc")
        (roles / "stale.txt").write_text("stale\n")
        (dest / "ansible" / "playbooks").mkdir()

    seed(new)
    seed(base)
    _run(["bash", str(STAGER), str(ROOT), str(new), "--refresh"])
    _run(["bash", str(REFRESH_BASELINE), str(ROOT), str(base)])
    diff = _diff(new, base)
    assert diff.returncode == 0, diff.stdout + diff.stderr
    assert diff.stdout == ""
    assert (new / "ks.cfg").read_text(encoding="utf-8") == "leave-this-kickstart\n"
    assert (new / "ansible/roles/cached.pyc").read_bytes() == b"pyc"
    assert not (new / "ansible/roles/stale.txt").exists()
    assert not (new / "ocp-rpms").exists()
    assert (new / "apply-site.sh").is_file()
    first = _manifest(new)
    _run(["bash", str(STAGER), str(ROOT), str(new), "--refresh"])
    assert _manifest(new) == first
    assert (new / "ks.cfg").read_text(encoding="utf-8") == "leave-this-kickstart\n"


def test_stager_refuses_filesystem_root_and_the_repo() -> None:
    empty = subprocess.run(
        ["bash", str(STAGER), str(ROOT), ""],
        text=True,
        capture_output=True,
    )
    assert empty.returncode != 0
    for dest in (
        "/",
        str(ROOT),
        str(ROOT / "payload"),
        str(ROOT / "missing-stage"),
        str(ROOT.parent),
    ):
        refused = subprocess.run(
            ["bash", str(STAGER), str(ROOT), dest],
            text=True,
            capture_output=True,
        )
        assert refused.returncode != 0, dest
        assert "Refusing" in refused.stderr, (dest, refused.stderr)


def test_diff_refuses_an_unreadable_file(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root can read a mode 000 file")
    left = tmp_path / "a"
    right = tmp_path / "b"
    left.mkdir()
    right.mkdir()
    hidden = left / "hidden.txt"
    hidden.write_text("nope\n", encoding="utf-8")
    os.chmod(hidden, 0)
    (right / "hidden.txt").write_text("nope\n", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(MANIFEST), "--diff", str(left), str(right)],
        text=True,
        capture_output=True,
        check=False,
    )
    os.chmod(hidden, 0o644)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "Failed to hash" in result.stderr


def test_manifest_hashes_overlay_and_skips_bulk(tmp_path: Path) -> None:
    root = tmp_path / "tree"
    (root / "sub").mkdir(parents=True)
    payload = root / "sub" / "a.txt"
    payload.write_text("hello\n")
    os.chmod(payload, 0o640)
    (root / "sub" / "a.link").symlink_to("a.txt")
    (root / "html").mkdir()
    (root / "html" / "big.rpm").write_bytes(b"rpm-bytes")
    (root / "top.rpm").write_bytes(b"x")
    mirror = root / "imageset" / "4.20.36"
    mirror.mkdir(parents=True)
    (mirror / "mirror_000001.tar").write_bytes(b"tar")
    isc_file = mirror / "ocp-isc.yaml"
    isc_file.write_text("isc\n")
    os.chmod(isc_file, 0o644)
    text = _manifest(root)
    lines = text.splitlines()

    def path_of(line: str) -> str:
        left = line.split(" -> ", 1)[0]
        return left.split()[-1]

    assert [path_of(line) for line in lines] == sorted(path_of(line) for line in lines)
    hashed = hashlib.sha256(b"hello\n").hexdigest()
    assert f"0640 f 6 {hashed} sub/a.txt" in lines
    assert "0777 l - - sub/a.link -> a.txt" in lines
    assert any(line.endswith(" d - - sub") for line in lines)
    bulk = next(line for line in lines if line.endswith(" html/big.rpm"))
    assert bulk.split()[3] == "-"
    assert next(line for line in lines if line.endswith(" top.rpm")).split()[3] == "-"
    mirror_line = next(line for line in lines if line.endswith(" imageset/4.20.36/mirror_000001.tar"))
    assert mirror_line.split()[3] == "-"
    isc = hashlib.sha256(b"isc\n").hexdigest()
    assert f"0644 f 4 {isc} imageset/4.20.36/ocp-isc.yaml" in lines
    other = tmp_path / "other"
    subprocess.run(["cp", "-a", str(root), str(other)], check=True)
    same = _diff(root, other)
    assert same.returncode == 0, same.stdout + same.stderr
    assert same.stdout == ""
    (other / "sub" / "a.txt").write_text("changed\n")
    changed = _diff(root, other)
    assert changed.returncode == 1
    assert "sub/a.txt" in changed.stdout
    outside = tmp_path / "manifest.txt"
    _run(["bash", str(MANIFEST), str(root), "--output", str(outside)])
    assert outside.read_text(encoding="utf-8") == text
    inside = subprocess.run(
        ["bash", str(MANIFEST), str(root), "--output", str(root / "out.txt")],
        text=True,
        capture_output=True,
    )
    assert inside.returncode != 0
