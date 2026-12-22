"""Audit #1 and #2: assemble reads the shared password from /dev/tty and
runs its input checks before the wipe, including a size check."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ASSEMBLE = ROOT / "scripts" / "assemble-drive.sh"
PASSWORD = "example-shared-pw-0001"


def _text() -> str:
    return ASSEMBLE.read_text(encoding="utf-8")


def _between(name: str) -> str:
    text = _text()
    start = text.index(f"# {name}: begin\n")
    end = text.index(f"# {name}: end\n")
    return text[start:end]


def _script(tmp_path: Path, body: str, **values: str) -> Path:
    lines = ["#!/bin/bash", "set -euo pipefail"]
    for key, value in values.items():
        lines.append(f"{key}={shlex.quote(value)}")
    script = tmp_path / "run.sh"
    script.write_text("\n".join(lines) + "\n" + body + "\n", encoding="utf-8")
    return script


def test_password_is_read_from_dev_tty_when_stdin_is_not_a_terminal(tmp_path: Path) -> None:
    """The command module gives the script no terminal on stdin."""
    if shutil.which("script") is None:
        pytest.skip("util-linux script is not installed")
    dest = tmp_path / "password"
    dest.write_text("", encoding="utf-8")
    dest.chmod(0o600)
    body = _between("terminal_check") + _between("read_shared_password")
    body += '\nif [ -t 0 ]; then echo "stdin was a terminal" >&2; exit 3; fi\n'
    script = _script(tmp_path, body, root=str(ROOT), edge_password_file=str(dest))
    # stdin of the script is /dev/null; the pty from script(1) is /dev/tty.
    inner = f"bash {shlex.quote(str(script))} < /dev/null; echo rc=$?"
    feed = f"{PASSWORD}\n{PASSWORD}\n"
    result = subprocess.run(
        ["script", "-qec", inner, "/dev/null"],
        input=feed,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert "rc=0" in result.stdout, result.stdout + result.stderr
    assert "Shared password: " in result.stdout
    assert "Confirm shared password: " in result.stdout
    assert dest.read_text(encoding="utf-8").strip() == PASSWORD


def test_no_controlling_terminal_stops_before_the_prompt(tmp_path: Path) -> None:
    if shutil.which("setsid") is None:
        pytest.skip("setsid is not installed")
    script = _script(tmp_path, _between("terminal_check") + "echo reached\n")
    result = subprocess.run(
        ["setsid", "-w", "bash", str(script)],
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Refusing to assemble without a terminal" in result.stderr
    assert "The disk was not changed." in result.stderr
    assert "reached" not in result.stdout


def test_input_checks_run_before_the_prompt_and_the_wipe() -> None:
    text = _text()
    wipe = text.index('wipefs -a "$part"')
    umount = text.index('umount "$mountpoint"')
    prompt = text.index("# read_shared_password: begin\n")
    first_write = min(wipe, umount)
    for call in (
        "semaphore_enabled=$(semaphore_component_enabled)",
        "\n    check_semaphore_os_user_hash\n",
        "\ncheck_quay_tls_key\n",
        '\ndrive_fit_check "$stage" "$RHEL_DVD" "$disk_bytes"\n',
        "python3 -c 'import yaml'",
        "# terminal_check: begin\n",
    ):
        position = text.index(call)
        assert position < prompt, call
        assert position < first_write, call


def _fit(tmp_path: Path, disk_bytes: int) -> subprocess.CompletedProcess[str]:
    stage = tmp_path / "stage"
    (stage / "html").mkdir(parents=True)
    (stage / "html" / "blob").write_bytes(b"x" * (4 * 1024 * 1024))
    iso = tmp_path / "dvd.iso"
    with iso.open("wb") as handle:
        handle.truncate(8 * 1024 * 1024)
    script = _script(
        tmp_path,
        _between("drive_fit_check")
        + f'drive_fit_check {shlex.quote(str(stage))} {shlex.quote(str(iso))} {disk_bytes}\n',
        device="/dev/example",
    )
    return subprocess.run(["bash", str(script)], text=True, capture_output=True, check=False)


def test_stage_that_does_not_fit_is_refused(tmp_path: Path) -> None:
    mib = 1024 * 1024
    result = _fit(tmp_path, 1025 * mib + 10 * mib)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "The stage does not fit on /dev/example. The disk was not changed." in result.stderr
    assert "RHEL DVD: 0.0 GiB" in result.stderr


def test_disk_smaller_than_the_esp_is_refused(tmp_path: Path) -> None:
    result = _fit(tmp_path, 512 * 1024 * 1024)
    assert result.returncode == 1
    assert "does not fit" in result.stderr


def test_stage_that_fits_passes(tmp_path: Path) -> None:
    result = _fit(tmp_path, 1025 * 1024 * 1024 + 100 * 1024 * 1024)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "The stage fits:" in result.stdout


def _hash_check(tmp_path: Path, content: str | None) -> subprocess.CompletedProcess[str]:
    root = tmp_path / "repo"
    (root / "secrets").mkdir(parents=True)
    if content is not None:
        (root / "secrets" / "semaphore-os-user.hash").write_text(content, encoding="utf-8")
    script = _script(
        tmp_path,
        _between("check_semaphore_os_user_hash") + "check_semaphore_os_user_hash\necho ok\n",
        root=str(root),
    )
    return subprocess.run(["bash", "-x", str(script)], text=True, capture_output=True, check=False)


def test_missing_semaphore_hash_fails_before_the_wipe(tmp_path: Path) -> None:
    result = _hash_check(tmp_path, None)
    assert result.returncode == 1
    assert "secrets/semaphore-os-user.hash is missing. The disk was not changed." in result.stderr
    assert "mkpasswd --method=sha-512" in result.stderr


def test_bad_semaphore_hash_fails_before_the_wipe(tmp_path: Path) -> None:
    result = _hash_check(tmp_path, "not-a-crypt-hash\n")
    assert result.returncode == 1
    assert "must be one sha512-crypt hash. The disk was not changed." in result.stderr


def test_good_semaphore_hash_passes_and_is_not_traced(tmp_path: Path) -> None:
    placeholder = "$" + "6$EXAMPLE$not-a-real-hash"
    result = _hash_check(tmp_path, placeholder + "\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok" in result.stdout
    assert placeholder not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("content", "code"),
    [(None, 0), ("-----BEGIN PRIVATE KEY-----\nexample\n", 0), ("$ANSIBLE_VAULT;1.1;AES256\n", 1)],
)
def test_quay_key_check(tmp_path: Path, content: str | None, code: int) -> None:
    root = tmp_path / "repo"
    (root / "secrets").mkdir(parents=True)
    if content is not None:
        (root / "secrets" / "quay-ssl.key").write_text(content, encoding="utf-8")
    script = _script(
        tmp_path, _between("check_quay_tls_key") + "check_quay_tls_key\n", root=str(root)
    )
    result = subprocess.run(["bash", str(script)], text=True, capture_output=True, check=False)
    assert result.returncode == code, result.stdout + result.stderr
    if code:
        assert "not a plaintext private key. The disk was not changed." in result.stderr


def test_play_and_readme_describe_the_tty_prompt() -> None:
    play = (ROOT / "collections/drive_builder/roles/btb/tasks/assemble.yml").read_text(encoding="utf-8")
    assert "asks for the shared\n      password twice on this terminal" in play
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "reads the password from `/dev/tty`" in readme
    assert "98% of the OEMDRV partition" in readme
    assert os.access(ASSEMBLE, os.X_OK)


def test_dangling_link_in_the_stage_fails_with_a_clear_message(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "gone").symlink_to(tmp_path / "missing-target")
    iso = tmp_path / "dvd.iso"
    iso.write_bytes(b"x" * 1024)
    script = _script(
        tmp_path,
        _between("drive_fit_check")
        + f'drive_fit_check {shlex.quote(str(stage))} {shlex.quote(str(iso))} {4 * 1024 ** 3}\n'
        + "echo reached-after-fit\n",
        device="/dev/example",
    )
    result = subprocess.run(["bash", str(script)], text=True, capture_output=True, check=False)
    assert result.returncode == 1
    assert "reached-after-fit" not in result.stdout
    assert "could not be read. The disk was not changed." in result.stderr
    assert "gone" in result.stderr
    assert "Run fetch again" in result.stderr


def _fit_with(stage: Path, iso: Path, tmp_path: Path, disk_bytes: int) -> subprocess.CompletedProcess[str]:
    script = _script(
        tmp_path,
        _between("drive_fit_check")
        + f'drive_fit_check {shlex.quote(str(stage))} {shlex.quote(str(iso))} {disk_bytes}\n',
        device="/dev/example",
    )
    return subprocess.run(["bash", str(script)], text=True, capture_output=True, check=False)


def test_fit_check_counts_the_apparent_size_of_sparse_files(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    stage.mkdir()
    with (stage / "sparse").open("wb") as handle:
        handle.truncate(300 * 1024 * 1024)
    iso = tmp_path / "dvd.iso"
    iso.write_bytes(b"x")
    disk = 1025 * 1024 * 1024 + 100 * 1024 * 1024
    result = _fit_with(stage, iso, tmp_path, disk)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "The stage does not fit" in result.stderr


def test_invalid_components_yml_says_the_disk_was_not_changed(tmp_path: Path) -> None:
    text = _text()
    start = text.index("if ! semaphore_enabled=$(semaphore_component_enabled); then")
    end = text.index("fi\n", start) + 3
    call = text[start:end]
    root = tmp_path / "repo"
    comp = root / "collections" / "edge_host" / "group_vars" / "all"
    comp.mkdir(parents=True)
    (comp / "components.yml").write_text("semaphore_enabled: [unclosed\n", encoding="utf-8")
    script = _script(
        tmp_path,
        _between("semaphore_component_enabled") + call + "echo reached\n",
        root=str(root),
    )
    result = subprocess.run(["bash", str(script)], text=True, capture_output=True, check=False)
    assert result.returncode == 1
    assert "reached" not in result.stdout
    assert "components.yml could not be read" in result.stderr
    assert "The disk was not changed." in result.stderr
