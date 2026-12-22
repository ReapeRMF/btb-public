"""The builder accepts the default OpenShift pin and refuses an unpinned one."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "site-example" / "inventory" / "hosts.yml"


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("BTB_INVENTORY", None)
    return env


def _play(path: Path) -> None:
    path.write_text(
        "---\n"
        "- name: Check the OpenShift pin\n"
        "  hosts: localhost\n"
        "  gather_facts: false\n"
        "  tasks:\n"
        "    - name: Load repo pins and assert the checksum\n"
        "      ansible.builtin.include_role:\n"
        "        name: btb\n"
        "        tasks_from: pins.yml\n",
        encoding="utf-8",
    )


def _run(inventory: Path, play: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "ansible-playbook",
            "-i",
            str(inventory),
            "-e",
            f"btb_root={ROOT}",
            str(play),
        ],
        cwd=ROOT,
        env=_env(),
        text=True,
        capture_output=True,
        check=False,
    )


def test_example_inventory_passes_the_checksum_assert(tmp_path: Path) -> None:
    play = tmp_path / "play.yml"
    _play(play)
    result = _run(EXAMPLE, play)
    assert result.returncode == 0, result.stdout + result.stderr


def test_unpinned_openshift_version_fails_closed(tmp_path: Path) -> None:
    inventory = tmp_path / "inv"
    (inventory / "group_vars" / "all").mkdir(parents=True)
    (inventory / "hosts.yml").write_text(
        "all:\n"
        "  hosts:\n"
        "    localhost:\n"
        "      ansible_connection: local\n",
        encoding="utf-8",
    )
    (inventory / "group_vars" / "all" / "versions.yml").write_text(
        "openshift_releases:\n"
        "  - version: \"9.9.9\"\n"
        "    channel: stable-9.9\n"
        "    rhcos: \"9.9.9\"\n",
        encoding="utf-8",
    )
    play = tmp_path / "play.yml"
    _play(play)
    result = _run(inventory / "hosts.yml", play)
    text = result.stdout + result.stderr
    assert result.returncode != 0, text
    assert "9.9.9" in text
    assert "openshift_pin_checksums" in text
    assert "no checksum" in text


def test_site_postgresql_override_wins(tmp_path: Path) -> None:
    inventory = tmp_path / "inv"
    group = inventory / "group_vars" / "all"
    group.mkdir(parents=True)
    (inventory / "hosts.yml").write_text(
        "all:\n"
        "  hosts:\n"
        "    localhost:\n"
        "      ansible_connection: local\n",
        encoding="utf-8",
    )
    shutil.copy(ROOT / "site-example" / "inventory" / "group_vars" / "all" / "main.yml", group / "main.yml")
    (group / "override.yml").write_text(
        'postgresql_version: "0.0.1"\n',
        encoding="utf-8",
    )
    play = tmp_path / "play.yml"
    play.write_text(
        "---\n"
        "- name: Check a non-OpenShift pin default\n"
        "  hosts: localhost\n"
        "  gather_facts: false\n"
        "  tasks:\n"
        "    - name: Load repo pins and assert the checksum\n"
        "      ansible.builtin.include_role:\n"
        "        name: btb\n"
        "        tasks_from: pins.yml\n"
        "    - name: Require the site PostgreSQL pin\n"
        "      ansible.builtin.assert:\n"
        "        that:\n"
        "          - postgresql_version == '0.0.1'\n"
        "          - openshift_releases[0].version == '4.20.36'\n"
        "        fail_msg: >-\n"
        "          postgresql_version was {{ postgresql_version }},\n"
        "          OpenShift was {{ openshift_releases[0].version }}.\n",
        encoding="utf-8",
    )
    result = _run(inventory / "hosts.yml", play)
    assert result.returncode == 0, result.stdout + result.stderr


def test_link_scripts_read_repo_pins_not_an_inventory() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    import test_links
    import versions

    assert versions.VERSIONS == ROOT / "pins" / "versions.yml"
    assert test_links.CATALOG == ROOT / "pins" / "catalog.yml"
    loaded = versions.load_yaml(versions.VERSIONS)
    assert loaded["openshift_releases"][0]["version"] == "4.20.36"
