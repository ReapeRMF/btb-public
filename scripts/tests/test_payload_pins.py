"""The staged drive tree keeps the baked group_vars and the pins."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "pins" / "versions.yml"
STAGE = ROOT / "scripts" / "stage-version-pins.sh"
APPLY = ROOT / "payload" / "apply-site.sh"
CHECKOUT = ROOT / "collections" / "edge_host" / "group_vars" / "all" / "versions.yml"
SITE = ROOT / "collections" / "edge_host" / "group_vars" / "all" / "site.yml"
PINS = (
    "openshift_client_sha256",
    "oc_mirror_sha256",
    "openshift_install_sha256",
    "rhcos_live_iso_sha256",
    "semaphore_rpm_sha256",
)


def test_checkout_symlink_is_versions_yml() -> None:
    assert CHECKOUT.is_symlink()
    assert CHECKOUT.resolve() == SOURCE.resolve()
    assert CHECKOUT.read_bytes() == SOURCE.read_bytes()
    assert os.readlink(CHECKOUT) == "../../../../pins/versions.yml"
    assert SITE.is_file()
    assert not SITE.is_symlink()
    assert not (SITE.parent / "profile.yaml").exists()
    assert not (SITE.parent.parent / "all.yaml").exists()


def test_staged_group_vars_apply_site_and_pins(tmp_path: Path) -> None:
    ansible = tmp_path / "ansible"
    shutil.copytree(
        ROOT / "collections" / "edge_host" / "group_vars",
        ansible / "group_vars",
        symlinks=True,
    )
    subprocess.run(
        ["bash", str(STAGE), str(ROOT), str(ansible)],
        check=True,
        text=True,
    )
    baked = ansible / "group_vars" / "all" / "site.yml"
    assert baked.is_file()
    assert not baked.is_symlink()
    assert baked.read_bytes() == SITE.read_bytes()
    assert not (ansible / "group_vars" / "all.yaml").exists()
    assert not (ansible / "group_vars" / "all" / "profile.yaml").exists()
    assert not (ansible / "playbooks" / "group_vars").exists()
    assert not (ansible / "playbooks" / "hosts").exists()
    staged = ansible / "group_vars" / "all" / "versions.yml"
    assert staged.is_file()
    assert not staged.is_symlink()
    assert staged.read_bytes() == SOURCE.read_bytes()

    fallback = tmp_path / "ocp-config" / "infra"
    fallback.mkdir(parents=True)
    (fallback / "global_vars.yaml").write_text(
        "config_root_path: /var/ocp-config/ocp/dev/old-name\n"
        "network:\n"
        "  domain_name: old.example\n"
        "  address: 10.0.0\n"
        "  address_reverse: 0.0.10\n"
        "  subnet_mask: 255.255.255.0\n"
        "  dns1_ipv4_ip: 1\n"
        "  dns2_ipv4_ip: 1\n"
        "  gateway_ipv4_ip: 1\n"
        "    edge_mirror_registry:\n"
        "      nic_port: eth0\n"
        "      ipv4_ip: 10\n"
        "      vlan_id: 1\n"
        "      hostname: oldhost\n"
    )
    edge = fallback / "edge_vars.yaml"
    edge.write_text("hostname: oldhost\n")
    site = tmp_path / "site.env"
    site.write_text(
        "NET_ADDRESS=192.0.2\n"
        "HOST_OCTET=24\n"
        "GATEWAY_OCTET=1\n"
        "DNS_OCTET=24\n"
        "VLAN_ID=1\n"
        "NETMASK=255.255.255.0\n"
        "HOSTNAME=edge.example.internal\n"
        "DOMAIN=example.internal\n"
    )
    env = os.environ.copy()
    env.update(
        {
            "SITE_FILE": str(site),
            "GROUP_VARS": str(baked),
            "OCP_CONFIG_ROOT": str(tmp_path / "ocp-config"),
            "HOST_NIC_FILE": str(tmp_path / "missing-nic"),
        }
    )
    env.pop("HOST_NIC", None)
    env.pop("GLOBAL_VARS", None)
    env.pop("EDGE_VARS", None)
    applied = subprocess.run(
        ["bash", str(APPLY)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert applied.returncode == 0, applied.stdout + applied.stderr
    rewritten = baked.read_text()
    assert "config_root_path: /var/ocp-config\n" in rewritten
    assert 'address: "192.0.2"\n' in rewritten
    assert 'ipv4_ip: "24"\n' in rewritten
    assert "old-name" not in (fallback / "global_vars.yaml").read_text()
    assert edge.read_text().startswith("hostname: edge\n")

    pins = yaml.safe_load(SOURCE.read_text())
    checks = "\n".join(
        f"          - {name} == '{pins[name]}'" for name in PINS
    )
    hosts = tmp_path / "hosts"
    hosts.write_text(
        "[edge_mirror_registry]\n"
        "localhost ansible_connection=local\n"
    )
    play = ansible / "check-pins.yml"
    play.write_text(
        "---\n"
        "- name: Resolve the baked group_vars and the staged pins\n"
        "  hosts: edge_mirror_registry\n"
        "  gather_facts: false\n"
        "  tasks:\n"
        "    - name: Require site.yml and the five checksums\n"
        "      ansible.builtin.assert:\n"
        "        that:\n"
        "          - config_root_path == '/var/ocp-config'\n"
        "          - global_vars_file == config_root_path ~ '/infra/global_vars.yaml'\n"
        f"{checks}\n"
        "        fail_msg: The baked group_vars or a download pin did not load.\n"
    )
    result = subprocess.run(
        ["ansible-playbook", "-i", str(hosts), str(play)],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
