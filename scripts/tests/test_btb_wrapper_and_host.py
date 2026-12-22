"""Audit #10 and #15: ./btb adds the vault-id client only when a play or
an input needs the shared password, a cancelled zenity login fails clearly,
Ansible temporary files are per user, and assemble names missing host
programs before the wipe."""
from __future__ import annotations

import getpass
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BTB = ROOT / "btb"
EXAMPLE = "site-example/inventory/hosts.yml"
ASSEMBLE = ROOT / "scripts" / "assemble-drive.sh"
AS_ROOT = ROOT / "scripts" / "as-root.sh"
VAULT_CLIENT = "edge@" + str(ROOT / "scripts" / "site-vault-id.sh")
VAULT_TEXT = "$ANSIBLE_VAULT;1.1;AES256\n6162630a\n"


def _fake_playbook(tmp_path: Path) -> tuple[Path, Path]:
    """A stand-in ansible-playbook that records argv and the tmp env."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    record = tmp_path / "record.json"
    fake = bin_dir / "ansible-playbook"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"with open({str(record)!r}, 'w') as h:\n"
        "    json.dump({'argv': sys.argv[1:],\n"
        "               'local_tmp': os.environ.get('ANSIBLE_LOCAL_TMP'),\n"
        "               'remote_tmp': os.environ.get('ANSIBLE_REMOTE_TMP')}, h)\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    return bin_dir, record


def _env(bin_dir: Path, **updates: str) -> dict[str, str]:
    env = os.environ.copy()
    for key in ("BTB_INVENTORY", "BTB_VAULT", "ANSIBLE_LOCAL_TMP", "ANSIBLE_REMOTE_TMP",
                "BTB_REGISTRY_AUTH"):
        env.pop(key, None)
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env.update(updates)
    return env


def _run_btb(tmp_path: Path, args: list[str], btb: Path = BTB, **env: str) -> tuple[subprocess.CompletedProcess[str], dict | None]:
    bin_dir, record = _fake_playbook(tmp_path)
    result = subprocess.run(
        [str(btb), *args],
        cwd=btb.parent,
        env=_env(bin_dir, **env),
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    data = json.loads(record.read_text()) if record.exists() else None
    return result, data


# The override keeps fetch from asking for a registry login in the test.
OVERRIDE = ["-e", "pull_secret_file=/nonexistent/example.json"]


@pytest.mark.parametrize(
    "play",
    [
        "site.yml",
        "playbooks/build_rpms.yml",
        "playbooks/build_discovery_image.yml",
        "playbooks/refresh_automation.yml",
        "playbooks/test_links.yml",
    ],
)
def test_plays_without_vaulted_inputs_get_no_vault_client(tmp_path: Path, play: str) -> None:
    result, data = _run_btb(tmp_path, ["-i", EXAMPLE, play])
    assert result.returncode == 0, result.stderr
    assert data is not None
    assert "--vault-id" not in data["argv"]


@pytest.mark.parametrize(
    "play",
    ["playbooks/fetch.yml", "playbooks/build_images.yml", "playbooks/assemble_drive.yml"],
)
def test_plays_that_vault_the_pull_secret_get_the_vault_client(tmp_path: Path, play: str) -> None:
    result, data = _run_btb(tmp_path, ["-i", EXAMPLE, play, *OVERRIDE])
    assert result.returncode == 0, result.stderr
    assert data is not None
    argv = data["argv"]
    assert argv[:2] == ["--vault-id", VAULT_CLIENT]


def test_vaulted_group_vars_beside_the_inventory_get_the_client(tmp_path: Path) -> None:
    site = tmp_path / "site"
    (site / "group_vars" / "all").mkdir(parents=True)
    (site / "hosts.yml").write_text("all:\n  hosts:\n    localhost:\n", encoding="utf-8")
    (site / "group_vars" / "all" / "vault.yml").write_text(VAULT_TEXT, encoding="utf-8")
    result, data = _run_btb(tmp_path, ["-i", str(site / "hosts.yml"), "site.yml"])
    assert result.returncode == 0, result.stderr
    assert data is not None and "--vault-id" in data["argv"]


def test_plain_site_inventory_gets_no_client(tmp_path: Path) -> None:
    site = tmp_path / "site"
    (site / "group_vars" / "all").mkdir(parents=True)
    (site / "hosts.yml").write_text("all:\n  hosts:\n    localhost:\n", encoding="utf-8")
    (site / "group_vars" / "all" / "plain.yml").write_text("example: 192.0.2.10\n", encoding="utf-8")
    result, data = _run_btb(tmp_path, ["-i", str(site / "hosts.yml"), "site.yml"])
    assert result.returncode == 0, result.stderr
    assert data is not None and "--vault-id" not in data["argv"]


@pytest.mark.parametrize("form", ["split", "joined", "long"])
def test_vaulted_extra_vars_file_gets_the_client(tmp_path: Path, form: str) -> None:
    vaulted = tmp_path / "secret.yml"
    vaulted.write_text(VAULT_TEXT, encoding="utf-8")
    extra = {
        "split": ["-e", f"@{vaulted}"],
        "joined": [f"-e@{vaulted}"],
        "long": [f"--extra-vars=@{vaulted}"],
    }[form]
    result, data = _run_btb(tmp_path, ["-i", EXAMPLE, "site.yml", *extra])
    assert result.returncode == 0, result.stderr
    assert data is not None and "--vault-id" in data["argv"]


def test_btb_vault_env_forces_the_client(tmp_path: Path) -> None:
    result, data = _run_btb(tmp_path, ["-i", EXAMPLE, "site.yml"], BTB_VAULT="1")
    assert result.returncode == 0, result.stderr
    assert data is not None and "--vault-id" in data["argv"]


def test_user_vault_argument_is_not_doubled(tmp_path: Path) -> None:
    result, data = _run_btb(
        tmp_path,
        ["-i", EXAMPLE, "playbooks/assemble_drive.yml", *OVERRIDE, "--vault-id", "x@prompt"],
    )
    assert result.returncode == 0, result.stderr
    assert data is not None
    assert data["argv"].count("--vault-id") == 1
    assert VAULT_CLIENT not in data["argv"]


def test_ansible_tmp_is_per_user_under_cache(tmp_path: Path) -> None:
    result, data = _run_btb(tmp_path, ["-i", EXAMPLE, "site.yml"])
    assert result.returncode == 0, result.stderr
    want = str(ROOT / "cache" / "ansible-tmp" / getpass.getuser())
    assert data is not None
    assert data["local_tmp"] == want
    assert data["remote_tmp"] == want


def test_ansible_tmp_from_the_environment_wins(tmp_path: Path) -> None:
    result, data = _run_btb(
        tmp_path,
        ["-i", EXAMPLE, "site.yml"],
        ANSIBLE_LOCAL_TMP=str(tmp_path / "l"),
        ANSIBLE_REMOTE_TMP=str(tmp_path / "r"),
    )
    assert result.returncode == 0, result.stderr
    assert data is not None
    assert data["local_tmp"] == str(tmp_path / "l")
    assert data["remote_tmp"] == str(tmp_path / "r")


def _copied_btb(tmp_path: Path) -> Path:
    """A copy of ./btb beside a pull secret with no registry.redhat.io."""
    copy = tmp_path / "repo"
    (copy / "secrets").mkdir(parents=True)
    (copy / "inventory").mkdir()
    (copy / "inventory" / "hosts.yml").write_text("all:\n  hosts:\n    localhost:\n", encoding="utf-8")
    (copy / "secrets" / "pull-secret.json").write_text(
        json.dumps({"auths": {"quay.io": {"auth": "ZXhhbXBsZQ=="}}}), encoding="utf-8"
    )
    shutil.copy2(BTB, copy / "btb")
    (copy / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "site-dir.sh", copy / "scripts" / "site-dir.sh")
    return copy / "btb"


def _fake_zenity(tmp_path: Path, user_rc: int, user: str, pass_rc: int, password: str) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    zenity = bin_dir / "zenity"
    zenity.write_text(
        "#!/bin/bash\n"
        'case " $* " in\n'
        f"  *' --entry '*) printf '%s\\n' {shlex.quote(user)}; exit {user_rc} ;;\n"
        f"  *' --password '*) printf '%s\\n' {shlex.quote(password)}; exit {pass_rc} ;;\n"
        "esac\n"
        "exit 2\n",
        encoding="utf-8",
    )
    zenity.chmod(0o755)


@pytest.mark.parametrize(
    "user_rc,user,pass_rc,password",
    [
        (1, "", 0, "unused"),  # Cancel on the username dialog.
        (0, "", 0, "unused"),  # OK with an empty username.
        (0, "example-user", 1, ""),  # Cancel on the password dialog.
        (0, "example-user", 0, ""),  # OK with an empty password.
    ],
)
def test_cancelled_or_empty_zenity_login_fails_clearly(
    tmp_path: Path, user_rc: int, user: str, pass_rc: int, password: str
) -> None:
    btb = _copied_btb(tmp_path)
    _fake_zenity(tmp_path, user_rc, user, pass_rc, password)
    result, data = _run_btb(tmp_path, ["-i", "inventory/hosts.yml", "playbooks/fetch.yml"], btb=btb)
    assert result.returncode == 1
    assert "login was cancelled or left empty. Nothing was fetched." in result.stderr
    assert data is None, "ansible-playbook must not run"


def test_as_root_hint_does_not_suggest_sudo_btb(tmp_path: Path) -> None:
    if os.getuid() == 0:
        pytest.skip("as-root.sh execs directly as root")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("id", "env"):
        found = shutil.which(name)
        assert found
        (bin_dir / name).symlink_to(found)
    (bin_dir / "sudo").write_text("#!/bin/bash\nexit 1\n", encoding="utf-8")
    (bin_dir / "sudo").chmod(0o755)
    result = subprocess.run(
        [shutil.which("bash") or "/bin/bash", str(AS_ROOT), "true"],
        env={"PATH": str(bin_dir)},
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 1
    assert "sudo ./btb" not in result.stderr
    assert "Do not run ./btb itself with sudo" in result.stderr
    assert "passwordless sudo" in result.stderr


def _tools_check(tmp_path: Path, present: list[str], mbr: bool) -> subprocess.CompletedProcess[str]:
    text = ASSEMBLE.read_text(encoding="utf-8")
    body = text[text.index("# check_assemble_tools: begin\n"):text.index("# check_assemble_tools: end\n")]
    bin_dir = tmp_path / "tools"
    bin_dir.mkdir()
    for name in present:
        (bin_dir / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    for name in ("sed", "tr", "head"):
        found = shutil.which(name)
        assert found
        (bin_dir / name).symlink_to(found)
    mbr_file = tmp_path / "gptmbr.bin"
    if mbr:
        mbr_file.write_bytes(b"\x00" * 440)
    os_release = tmp_path / "os-release"
    os_release.write_text('ID=example\nPRETTY_NAME="Example Linux 1"\n', encoding="utf-8")
    script = tmp_path / "run.sh"
    script.write_text(
        "set -euo pipefail\n" + body + f"check_assemble_tools {shlex.quote(str(mbr_file))}\necho tools-ok\n",
        encoding="utf-8",
    )
    return subprocess.run(
        [shutil.which("bash") or "/bin/bash", str(script)],
        env={"PATH": str(bin_dir), "BTB_OS_RELEASE": str(os_release)},
        text=True,
        capture_output=True,
        check=False,
    )


ALL_TOOLS = ["parted", "wipefs", "losetup", "partprobe", "udevadm", "mkfs.vfat",
             "mkfs.ext4", "rsync", "shred", "dd", "fuser", "syslinux",
             "unshare", "rpmkeys", "lsblk"]


def test_assemble_tools_check_passes_with_everything_present(tmp_path: Path) -> None:
    result = _tools_check(tmp_path, ALL_TOOLS, mbr=True)
    assert result.returncode == 0, result.stderr
    assert "tools-ok" in result.stdout


def test_assemble_tools_check_lists_every_missing_item_and_the_host(tmp_path: Path) -> None:
    present = [t for t in ALL_TOOLS if t not in ("fuser", "mkfs.vfat")]
    result = _tools_check(tmp_path, present, mbr=False)
    assert result.returncode == 1
    assert "tools-ok" not in result.stdout
    err = result.stderr
    assert "The disk was not changed." in err
    assert "missing: fuser (package psmisc)" in err
    assert "missing: mkfs.vfat (package dosfstools)" in err
    assert "gptmbr.bin (package syslinux-nonlinux)" in err
    assert "This host is Example Linux 1." in err


def test_assemble_tools_check_runs_before_the_wipe() -> None:
    text = ASSEMBLE.read_text(encoding="utf-8")
    call = text.index('check_assemble_tools /usr/share/syslinux/gptmbr.bin')
    assert call < text.index("wipefs -a")


def test_fetch_tmp_dir_follows_ansible_remote_tmp(tmp_path: Path) -> None:
    defaults = ROOT / "collections" / "drive_builder" / "roles" / "btb" / "defaults" / "main.yml"
    play = tmp_path / "play.yml"
    play.write_text(
        "---\n- hosts: localhost\n  gather_facts: false\n"
        f"  vars_files:\n    - {defaults}\n"
        "  tasks:\n    - ansible.builtin.debug:\n        msg: \"TMP={{ btb_fetch_tmp_dir }}\"\n",
        encoding="utf-8",
    )
    home = str(tmp_path / "home")
    for value, want in (
        (str(tmp_path / "staging"), str(tmp_path / "staging")),
        (None, "/tmp"),
        ("~/.ansible/tmp", f"{home}/.ansible/tmp"),
    ):
        env = os.environ.copy()
        env.pop("ANSIBLE_REMOTE_TMP", None)
        if value:
            env["ANSIBLE_REMOTE_TMP"] = value
        env["HOME"] = home
        env["ANSIBLE_LOCAL_TMP"] = str(tmp_path / "local")
        result = subprocess.run(
            ["ansible-playbook", "-i", "localhost,", "-c", "local", str(play)],
            env=env, text=True, capture_output=True, check=False, timeout=120,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert f"TMP={want}" in result.stdout


def test_readme_lists_the_host_programs_and_secrets() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    deps = readme[readme.index("## Dependencies"):readme.index("## Later stages")]
    for needle in ("xorriso", "rpmkeys", "`gpg`", "mkpasswd", "`whois`", "unshare", "losetup",
                   "fuser", "psmisc", "shred", "zenity", "semaphore-os-user.hash", "quay-ssl.key",
                   "sudo -n", "cache/ansible-tmp", "BTB_VAULT"):
        assert needle in deps, needle
    assert "asks once, through sudo when that works" not in readme
