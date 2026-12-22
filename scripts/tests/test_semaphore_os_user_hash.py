"""The Semaphore OS user hash is not stored in the repo."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER = "$" + "6$EXAMPLE$not-a-real-hash"
# Pre-existing crypt strings that are not the Semaphore OS user hash.
ALLOWED = (
    "scripts/edge_secret.py:",
    "scripts/tests/test_edge_secret.py:",
    "scripts/tests/test_semaphore_os_user_hash.py:",
    "docs/baked-group-vars.md:",
    "collections/edge_host/roles/ocp_infra_service_component/templates/",
)


def test_tracked_files_have_no_real_sha512_crypt_hash() -> None:
    needle = "$" + "6$"
    probe = subprocess.run(
        ["git", "grep", "-n", "-I", "-F", "-e", needle],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert probe.returncode in {0, 1}, probe.stderr
    unexpected = []
    for line in probe.stdout.splitlines():
        if PLACEHOLDER in line:
            continue
        if line.startswith(ALLOWED):
            continue
        unexpected.append(line)
    assert not unexpected, unexpected
    old_salt = "2wwC" + "ZYwZfFdSDupa"
    old = subprocess.run(
        ["git", "grep", "-n", "-I", "-F", "-e", old_salt],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert old.returncode == 1, old.stdout


def test_missing_hash_fails_closed(tmp_path: Path) -> None:
    hosts = tmp_path / "hosts"
    hosts.write_text("localhost ansible_connection=local\n", encoding="utf-8")
    play = tmp_path / "check.yml"
    play.write_text(
        "---\n"
        "- name: Require the hash before the OS user is created\n"
        "  hosts: localhost\n"
        "  gather_facts: false\n"
        "  vars:\n"
        "    semaphore_enabled: true\n"
        "    ocp_infra_semaphore_service_user_password: ''\n"
        "  tasks:\n"
        "    - name: Run the Semaphore install tasks\n"
        "      ansible.builtin.include_role:\n"
        "        name: ocp_infra_semaphore\n"
        "        tasks_from: semaphore-install.yaml\n"
        "      tags:\n"
        "        - semaphore_os_user\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(ROOT / "collections" / "edge_host" / "roles")
    result = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            str(hosts),
            str(play),
            "--tags",
            "semaphore_os_user",
        ],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0, result.stdout + result.stderr
    combined = result.stdout + result.stderr
    assert "vault_semaphore_os_user_password_hash" in combined


def _stage_function() -> str:
    text = (ROOT / "scripts" / "assemble-drive.sh").read_text(encoding="utf-8")
    start = text.index("# stage_semaphore_os_user_hash: begin\n")
    end = text.index("# stage_semaphore_os_user_hash: end\n")
    return text[start:end]


def test_missing_hash_file_stops_assemble(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "secrets").mkdir(parents=True)
    vault = tmp_path / "vault"
    (vault / "secrets").mkdir(parents=True)
    mnt = tmp_path / "mnt"
    (mnt / "secrets").mkdir(parents=True)
    script = tmp_path / "run.sh"
    script.write_text(
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        f"root={root}\n"
        f"vault_stage={vault}\n"
        f"mnt={mnt}\n"
        "edge_password_file=/nonexistent\n"
        "shred_file() { rm -f \"$1\"; }\n"
        + _stage_function()
        + "\nstage_semaphore_os_user_hash\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        ["bash", str(script)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "secrets/semaphore-os-user.hash is missing." in result.stderr
    assert "mkpasswd --method=sha-512" in result.stderr
    assert "WARNING" not in result.stderr
    readme = (ROOT / "secrets" / "README.md").read_text(encoding="utf-8")
    assert "Optional sha512-crypt hash" not in readme
    assert "mkpasswd --method=sha-512" in readme
    contract = (ROOT / "docs" / "oemdrv-contract.md").read_text(encoding="utf-8")
    vault_row = next(
        line for line in contract.splitlines() if "vault_semaphore.yml" in line
    )
    assert "optional" not in vault_row


def test_hash_value_is_not_in_the_xtrace(tmp_path: Path) -> None:
    placeholder = "$" + "6$EXAMPLE$not-a-real-hash"
    root = tmp_path / "repo"
    (root / "secrets").mkdir(parents=True)
    (root / "secrets" / "semaphore-os-user.hash").write_text(
        placeholder + "\n",
        encoding="utf-8",
    )
    vault = tmp_path / "vault"
    (vault / "secrets").mkdir(parents=True)
    mnt = tmp_path / "mnt"
    (mnt / "secrets").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "python3"
    stub.write_text(
        "#!/bin/bash\n"
        "dest=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--dest\" ]; then dest=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf '%s\\n' vault > \"$dest\"\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    script = tmp_path / "run.sh"
    script.write_text(
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        f"root={root}\n"
        f"vault_stage={vault}\n"
        f"mnt={mnt}\n"
        "edge_password_file=/nonexistent\n"
        "shred_file() { rm -f \"$1\"; }\n"
        + _stage_function()
        + "\nstage_semaphore_os_user_hash\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
    result = subprocess.run(
        ["bash", "-x", str(script)],
        text=True,
        capture_output=True,
        check=False,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert placeholder not in result.stderr
    assert placeholder not in result.stdout
    copied = (vault / "secrets" / "vault_semaphore.yml").read_text(encoding="utf-8")
    assert copied == "vault\n"
    assert not (vault / "vault_semaphore.yml").exists()
