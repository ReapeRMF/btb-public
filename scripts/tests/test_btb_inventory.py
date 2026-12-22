"""Builder runs need an inventory, and btb_root stays the checkout."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BTB = ROOT / "btb"
EXAMPLE = ROOT / "site-example" / "inventory" / "hosts.yml"
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
MANIFEST = ROOT / "scripts" / "oemdrv-manifest.sh"


def _env(**updates: str) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("BTB_INVENTORY", None)
    env.update(updates)
    return env


def _run(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BTB), *args],
        cwd=ROOT,
        env=env if env is not None else _env(),
        text=True,
        capture_output=True,
        check=False,
    )


def test_missing_inventory_names_the_example(tmp_path: Path) -> None:
    # With legacy site files the old rule stays: an inventory is required.
    repo = tmp_path / "repo"
    shutil.copytree(
        ROOT,
        repo,
        ignore=shutil.ignore_patterns(".git", "cache", "artifacts", "__pycache__"),
    )
    (repo / "payload" / "site.env").write_text("NET_ADDRESS=192.0.2\n", encoding="utf-8")
    result = subprocess.run(
        [str(repo / "btb"), "--syntax-check", "site.yml"],
        cwd=repo,
        env=_env(),
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "site-example/inventory/hosts.yml" in result.stderr
    assert "outside the repo" in result.stderr


def test_missing_inventory_uses_the_example_site_when_no_site_files() -> None:
    result = _run(["--syntax-check", "site.yml"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "example site, not a real site" in result.stderr


def test_explicit_inventory_is_accepted() -> None:
    result = _run(
        ["--syntax-check", "site.yml", "-i", "site-example/inventory/hosts.yml"]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WARNING" in result.stderr
    assert "192.0.2.0/24" in result.stderr
    assert "not a real site" in result.stderr


def test_btb_inventory_env_is_accepted() -> None:
    result = _run(
        ["--syntax-check", "site.yml"],
        env=_env(BTB_INVENTORY="site-example/inventory/hosts.yml"),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WARNING" in result.stderr


def test_ansible_playbook_without_btb_root_fails(tmp_path: Path) -> None:
    play = tmp_path / "pins.yml"
    play.write_text(
        "---\n"
        "- name: Load pins\n"
        "  hosts: localhost\n"
        "  gather_facts: false\n"
        "  tasks:\n"
        "    - name: Load repo pins\n"
        "      ansible.builtin.include_role:\n"
        "        name: btb\n"
        "        tasks_from: pins.yml\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        ["ansible-playbook", "-i", str(EXAMPLE), str(play)],
        cwd=ROOT,
        env=_env(),
        text=True,
        capture_output=True,
        check=False,
    )
    text = result.stdout + result.stderr
    assert result.returncode != 0, text
    assert "btb_root is unset" in text
    assert "-e btb_root=" in text


def _pins_play(path: Path) -> None:
    path.write_text(
        "---\n"
        "- name: Load pins from the checkout\n"
        "  hosts: localhost\n"
        "  gather_facts: false\n"
        "  tasks:\n"
        "    - name: Load repo pins\n"
        "      ansible.builtin.include_role:\n"
        "        name: btb\n"
        "        tasks_from: pins.yml\n"
        "    - name: Require the checkout root\n"
        "      ansible.builtin.assert:\n"
        "        that:\n"
        f"          - btb_root == '{ROOT}'\n"
        "        fail_msg: >-\n"
        "          btb_root was {{ btb_root }}, not the checkout.\n",
        encoding="utf-8",
    )


def test_example_directory_warns() -> None:
    result = _run(["--syntax-check", "site.yml", "-i", "site-example/inventory"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WARNING" in result.stderr
    assert "not a real site" in result.stderr


def test_btb_root_stays_the_checkout_for_an_outside_inventory(tmp_path: Path) -> None:
    outside = tmp_path / "site"
    shutil.copytree(ROOT / "site-example" / "inventory", outside)
    play = tmp_path / "pins.yml"
    _pins_play(play)
    password = tmp_path / "vault-pass"
    password.write_text("not-a-secret\n", encoding="utf-8")
    result = _run(
        ["-i", str(outside / "hosts.yml"), str(play)],
        env=_env(SITE_VAULT_PASS_FILE=str(password)),
    )
    text = result.stdout + result.stderr
    assert result.returncode == 0, text
    assert "not a real site" in text


def test_user_btb_root_does_not_override_the_checkout(tmp_path: Path) -> None:
    outside = tmp_path / "site"
    shutil.copytree(ROOT / "site-example" / "inventory", outside)
    play = tmp_path / "pins.yml"
    _pins_play(play)
    password = tmp_path / "vault-pass"
    password.write_text("not-a-secret\n", encoding="utf-8")
    result = _run(
        [
            "-i",
            str(outside / "hosts.yml"),
            "-e",
            "btb_root=/wrong",
            str(play),
        ],
        env=_env(SITE_VAULT_PASS_FILE=str(password)),
    )
    text = result.stdout + result.stderr
    assert result.returncode == 0, text


def test_example_inventory_is_not_on_the_staged_drive(tmp_path: Path) -> None:
    dest = tmp_path / "staged"
    dest.mkdir()
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest)],
        check=True,
        text=True,
    )
    manifest = subprocess.run(
        ["bash", str(MANIFEST), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    )
    assert "inventory/example" not in manifest.stdout
