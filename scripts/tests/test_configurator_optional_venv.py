"""ocp_cluster_configurator: optional and off by default, skip when the
ocp-configurator RPM is not on the media, venv with `python3 -m venv`, and a
clear failure when that RPM needs virtualenv.

The role runs for real through ansible-playbook on localhost. Tasks that
change the system (package installs, users, systemd, firewall) carry the tag
ocp_cluster_configurator_system and are skipped here with --skip-tags, so the
tests need no root. The RPMs are tiny fakes built with
rpmbuild. Names and paths are examples.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EDGE_ROLES = ROOT / "collections" / "edge_host" / "roles"
ROLE = EDGE_ROLES / "ocp_cluster_configurator"

SPEC = """
Name: example-configurator
Version: 1.0
Release: {release}
Summary: fake configurator RPM for tests
License: MIT
BuildArch: noarch
{requires}
%description
fake
{post}
%install
mkdir -p %{{buildroot}}/opt/fake
echo x > %{{buildroot}}/opt/fake/f
%files
/opt/fake/f
"""


def _ansible() -> str:
    found = shutil.which("ansible-playbook")
    if found is None:
        pytest.skip("ansible-playbook is not installed")
    return found


def _build_rpm(tmp: Path, kind: str) -> Path:
    if shutil.which("rpmbuild") is None:
        pytest.skip("rpmbuild is not installed")
    requires = "Requires: python3-virtualenv" if kind == "requires_virtualenv" else ""
    post = "%post\nvirtualenv /opt/fake/venv\n" if kind == "scriptlet_virtualenv" else ""
    if kind == "scriptlet_path_virtualenv":
        post = "%post\n/usr/bin/virtualenv /opt/fake/venv\n"
    spec = tmp / f"{kind}.spec"
    spec.write_text(SPEC.format(release={"plain": 1, "requires_virtualenv": 2,
                                         "scriptlet_virtualenv": 3,
                                         "scriptlet_path_virtualenv": 4}[kind],
                                requires=requires, post=post))
    top = tmp / f"top-{kind}"
    subprocess.run(["rpmbuild", "-bb", "--define", f"_topdir {top}", str(spec)],
                   check=True, capture_output=True, text=True)
    return next((top / "RPMS").rglob("*.rpm"))


class Lab:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.media = tmp / "media" / "ocp-rpms"
        self.app = tmp / "app"
        self.venv = self.app / "venv"

    def put_rpm(self, kind: str, name: str = "example-configurator-1.0-1.noarch.rpm") -> None:
        self.media.mkdir(parents=True, exist_ok=True)
        shutil.copy(_build_rpm(self.tmp, kind), self.media / name)

    def run(self, enabled: bool | None = None) -> subprocess.CompletedProcess[str]:
        variables = {
            "ocp_cluster_configurator_service_user_name": "configurator",
            "ocp_cluster_configurator_service_user_group": "configurator",
            "ocp_cluster_configurator_service_user_password": "!",
            "ocp_cluster_configurator_collector_app_dir": str(self.app),
            "ocp_cluster_configurator_rpm_dir": str(self.media),
            "ocp_cluster_configurator_rpm_pattern": "example-configurator-[0-9]*.rpm",
        }
        if enabled is not None:
            variables["ocp_cluster_configurator_enabled"] = enabled
        play = [{"hosts": "localhost", "connection": "local", "gather_facts": False,
                 "vars": variables, "roles": ["ocp_cluster_configurator"]}]
        playbook = self.tmp / "play.yml"
        playbook.write_text(yaml.safe_dump(play, sort_keys=False))
        env = os.environ.copy()
        env["ANSIBLE_ROLES_PATH"] = str(EDGE_ROLES)
        env["ANSIBLE_FORCE_COLOR"] = "0"
        env["ANSIBLE_NOCOLOR"] = "1"
        return subprocess.run(
            [_ansible(), "-i", "localhost,", str(playbook),
             "--skip-tags", "ocp_cluster_configurator_system"],
            cwd=str(self.tmp), env=env, text=True, capture_output=True, check=False)


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_default_is_off():
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yaml").read_text())
    assert defaults["ocp_cluster_configurator_enabled"] is False


def test_default_off_means_the_configurator_is_skipped(lab: Lab) -> None:
    lab.put_rpm("plain")
    result = lab.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ocp_cluster_configurator_enabled is false" in _flat(result.stdout)
    assert "Look for the configurator RPM on the media" not in result.stdout
    assert not lab.venv.exists()


def test_enabled_with_no_rpm_on_the_media_skips_with_a_message(lab: Lab) -> None:
    result = lab.run(enabled=True)
    assert result.returncode == 0, result.stdout + result.stderr
    flat = _flat(result.stdout)
    assert "no example-configurator-[0-9]*.rpm is in" in flat
    assert "The configurator is skipped" in flat
    assert "skipping: [localhost]" in result.stdout
    assert not lab.venv.exists()


def test_an_rpm_without_virtualenv_needs_creates_the_venv_with_python3_m_venv(lab: Lab) -> None:
    lab.put_rpm("plain")
    first = lab.run(enabled=True)
    assert first.returncode == 0, first.stdout + first.stderr
    assert "which is not staged" not in first.stdout
    assert (lab.venv / "bin" / "pip").exists()
    assert (lab.venv / "pyvenv.cfg").exists()
    second = lab.run(enabled=True)
    assert second.returncode == 0, second.stdout + second.stderr
    assert "changed=0" in second.stdout


def test_an_rpm_that_ships_its_own_venv_skips_our_venv_task(lab: Lab) -> None:
    lab.put_rpm("plain")
    (lab.venv / "bin").mkdir(parents=True)
    gunicorn = lab.venv / "bin" / "gunicorn"
    gunicorn.write_text("#!/bin/sh\n")
    result = lab.run(enabled=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (lab.venv / "bin" / "pip").exists()
    assert "skipping" in result.stdout


def test_enabled_with_only_a_sibling_data_rpm_skips_with_the_no_rpm_message(lab: Lab) -> None:
    # A sibling data package: same prefix, but a word rather than a version
    # digit follows it. It is not the configurator RPM.
    lab.put_rpm("plain", name="example-configurator-sibling-1.0-1.noarch.rpm")
    result = lab.run(enabled=True)
    assert result.returncode == 0, result.stdout + result.stderr
    flat = _flat(result.stdout)
    assert "no example-configurator-[0-9]*.rpm is in" in flat
    assert "The configurator is skipped" in flat
    assert "skipping: [localhost]" in result.stdout
    assert not lab.venv.exists()


@pytest.mark.parametrize(
    "kind", ["requires_virtualenv", "scriptlet_virtualenv", "scriptlet_path_virtualenv"]
)
def test_an_rpm_that_needs_virtualenv_fails_with_a_clear_message(lab: Lab, kind: str) -> None:
    lab.put_rpm(kind)
    result = lab.run(enabled=True)
    assert result.returncode != 0
    flat = _flat(result.stdout)
    assert "needs virtualenv (python3-virtualenv), which is not staged" in flat
    assert "CodeReady Builder" in flat
    assert not lab.venv.exists()
