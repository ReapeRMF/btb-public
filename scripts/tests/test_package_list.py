"""pins/packages.yml lists every package the build installs from the staged repos.

scripts/package_sources.py scans payload/ks.cfg (read only), the service
VM kickstart templates, the edge_host roles and plays, and the MariaDB
set fetch stages. Each package it finds must be in btb_packages, or be
covered by btb_packages_not_from_staged_repos with a reason. If this
fails, add the package under the source that installs it.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import package_sources  # noqa: E402


def _pins(root: Path = ROOT) -> dict:
    return yaml.safe_load((root / "pins" / "packages.yml").read_text())


def _undeclared(root: Path) -> list[str]:
    pins = _pins(root)
    declared = {name for names in pins["btb_packages"].values() for name in names}
    elsewhere = pins["btb_packages_not_from_staged_repos"]
    out = []
    for item in package_sources.scan(root):
        name = item["package"]
        if name in declared:
            continue
        if any(key in name for key in elsewhere):
            continue
        out.append(f"{name} ({item['file']}:{item['line']})")
    return sorted(set(out))


def test_every_installed_package_is_declared():
    assert _undeclared(ROOT) == []


def test_scanner_finds_each_kind_of_source():
    found = package_sources.scan(ROOT)
    kinds = {item["kind"] for item in found}
    assert {"kickstart-packages", "kickstart-command", "ansible-module", "fetch-stage"} <= kinds
    names = {item["package"] for item in found}
    # One known install from each source.
    assert {"@^graphical-server-environment", "ipa-client", "python3-kubernetes",
            "haproxy", "mariadb-errmsg"} <= names


def test_a_new_install_fails_the_check(tmp_path):
    root = tmp_path / "tree"
    for part in ("payload", "pins", "scripts"):
        shutil.copytree(ROOT / part, root / part)
    shutil.copytree(ROOT / "collections" / "edge_host", root / "collections" / "edge_host")
    assert _undeclared(root) == []
    tasks = root / "collections" / "edge_host" / "roles" / "ocp_infra_mariadb" / "tasks" / "extra.yaml"
    tasks.write_text("- name: Install htop\n  ansible.builtin.dnf:\n    name: [htop]\n    state: present\n")
    ks = root / "payload" / "ks.cfg"
    ks.write_text(ks.read_text().replace("%packages\n", "%packages\nlynx\n", 1))
    missing = _undeclared(root)
    assert any(entry.startswith("htop (collections/edge_host/roles/ocp_infra_mariadb/tasks/extra.yaml:") for entry in missing)
    assert any(entry.startswith("lynx (payload/ks.cfg:") for entry in missing)


def test_removed_packages_and_downloads_are_not_installs(tmp_path):
    role = tmp_path / "collections" / "edge_host" / "roles" / "r" / "tasks"
    role.mkdir(parents=True)
    (tmp_path / "payload").mkdir()
    (tmp_path / "payload" / "ks.cfg").write_text("%packages\n-plymouth\n%end\n")
    (role / "main.yml").write_text(
        "- ansible.builtin.dnf:\n    name: telnet\n    state: absent\n"
        "- ansible.builtin.shell: dnf download --resolve vim\n"
        "- ansible.builtin.shell: dnf install -y --nogpgcheck tree && echo\n"
    )
    names = {item["package"] for item in package_sources.scan(tmp_path)}
    assert names == {"tree"}


def test_optional_and_floor_entries_refer_to_declared_packages():
    pins = _pins()
    declared = {name for names in pins["btb_packages"].values() for name in names}
    assert set(pins["btb_packages_optional"]) <= declared
    assert set(pins["btb_package_floors"]) <= declared | set()
    for value in pins["btb_packages_not_from_staged_repos"].values():
        assert value and "{{" not in value


def test_scanner_cli_prints_json_lines():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "package_sources.py"), str(ROOT)],
                         capture_output=True, text=True, check=True).stdout
    assert '"package": "httpd"' in out
