"""apply-site writes baked group_vars and does not require a profile tree."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APPLY = ROOT / "payload" / "apply-site.sh"
EXAMPLE = ROOT / "site-example" / "site.env"
KS = ROOT / "payload" / "ks.cfg"
BAKED = ROOT / "collections" / "edge_host" / "group_vars" / "all" / "site.yml"


def _run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged.update(env)
    merged.pop("HOST_NIC", None)
    return subprocess.run(
        ["bash", str(APPLY), *args],
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )


def test_missing_group_vars_is_a_clear_error(tmp_path: Path) -> None:
    missing = tmp_path / "missing" / "site.yml"
    result = _run(
        {
            "SITE_FILE": str(EXAMPLE),
            "GROUP_VARS": str(missing),
            "OCP_CONFIG_ROOT": str(tmp_path / "absent"),
            "HOST_NIC_FILE": str(tmp_path / "no-nic"),
        }
    )
    assert result.returncode == 1
    assert "GROUP_VARS is missing or not writable" in result.stderr
    assert not missing.exists()
    assert not (tmp_path / "absent").exists()


def test_example_site_rewrites_baked_group_vars_and_print_is_eval_safe(tmp_path: Path) -> None:
    group = tmp_path / "group_vars" / "all" / "site.yml"
    group.parent.mkdir(parents=True)
    group.write_text(BAKED.read_text(encoding="utf-8"))
    edge = group.parent / "edge_vars.yaml"
    edge.write_text("hostname: edge\nname: edge\n")
    printed = _run(
        {
            "SITE_FILE": str(EXAMPLE),
            "HOST_NIC_FILE": str(tmp_path / "no-nic"),
        },
        "--print",
    )
    assert printed.returncode == 0, printed.stderr
    assert printed.stderr == "" or printed.stderr.endswith("\n")
    assignments = dict(
        line.split("=", 1) for line in printed.stdout.splitlines() if "=" in line
    )
    assert assignments["NET_ADDRESS"] == "192.0.2"
    assert assignments["HOST_OCTET"] == "10"
    assert assignments["VLAN_ID"] == "1"
    assert assignments["HOSTNAME"] == "edge.example.internal"
    assert assignments["DOMAIN"] == "example.internal"
    assert assignments["HOST_IP"] == "192.0.2.10"
    forbidden = "CONFIG" + "_PROFILE"
    assert forbidden not in printed.stdout
    assert forbidden not in printed.stderr

    applied = _run(
        {
            "SITE_FILE": str(EXAMPLE),
            "GROUP_VARS": str(group),
            "OCP_CONFIG_ROOT": str(tmp_path / "no-rpm-tree"),
            "HOST_NIC_FILE": str(tmp_path / "no-nic"),
        }
    )
    assert applied.returncode == 0, applied.stdout + applied.stderr
    text = group.read_text(encoding="utf-8")
    assert "config_root_path: /var/ocp-config\n" in text
    assert 'address: "192.0.2"\n' in text
    assert "domain_name: example.internal\n" in text
    assert 'ipv4_ip: "10"\n' in text
    assert "vlan_id: 1\n" in text
    assert "hostname: edge\n" in text
    assert forbidden not in text
    assert "edm-" not in text
    assert edge.read_text(encoding="utf-8").startswith("hostname: edge\n")
    assert not (tmp_path / "no-rpm-tree").exists()
    again = _run(
        {
            "SITE_FILE": str(EXAMPLE),
            "GROUP_VARS": str(group),
            "OCP_CONFIG_ROOT": str(tmp_path / "no-rpm-tree"),
            "HOST_NIC_FILE": str(tmp_path / "no-nic"),
        }
    )
    assert again.returncode == 0, again.stderr
    assert group.read_text(encoding="utf-8") == text


def test_semaphore_bundle_group_vars_still_rewrites(tmp_path: Path) -> None:
    group = tmp_path / "semaphore" / "group_vars" / "all.yaml"
    group.parent.mkdir(parents=True)
    group.write_text("config_root_path: /var/ocp-config\n", encoding="utf-8")
    applied = _run(
        {
            "SITE_FILE": str(EXAMPLE),
            "GROUP_VARS": str(group),
            "OCP_CONFIG_ROOT": str(tmp_path / "absent"),
            "HOST_NIC_FILE": str(tmp_path / "no-nic"),
        }
    )
    assert applied.returncode == 0, applied.stdout + applied.stderr
    text = group.read_text(encoding="utf-8")
    assert text.startswith("config_root_path: /var/ocp-config\n")
    assert "\nnetwork:\n" in text
    assert 'address: "192.0.2"\n' in text
    assert "domain_name: example.internal\n" in text
    assert 'ipv4_ip: "10"\n' in text
    assert "hostname: edge.example.internal\n" in text
    assert not (group.parent / "all" / "edge_vars.yaml").exists()
    assert not (tmp_path / "absent").exists()


def test_kickstart_does_not_require_a_profile_directory() -> None:
    text = KS.read_text(encoding="utf-8")
    helper = (ROOT / "scripts" / "relocate-ocp-config.sh").read_text(encoding="utf-8")
    assert 'relocate-ocp-config.sh" "$src"' in text
    assert "WARNING: site_name is example." in text
    assert "such as example.internal." in text
    assert "baked group_vars are missing and there is no configurator fallback." in text
    assert "imageset=/var/ocp-config/imageset" in text
    assert "GROUP_VARS=/var/lib/edge-ansible/group_vars/all/site.yml" in text
    assert "ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg" in text
    assert "-i /var/lib/edge-ansible/hosts.yml" in text
    assert "playbooks/group_vars" not in text
    assert "ocp/dev/" not in text
    assert "No configurator RPM on the install media. Using baked group_vars." in helper
    assert "the configurator RPM is present but unreadable." in helper
    assert "https://edge.example.internal" in text
    forbidden = "CONFIG" + "_PROFILE"
    assert forbidden not in text
    assert "/etc/genesis/edge_vars.yaml" not in text
