"""configure.sh launches the edge play from the flat inventory."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KS = ROOT / "payload" / "ks.cfg"
CONFIG = ROOT / "collections" / "edge_host" / "ansible.cfg"
HOSTS = ROOT / "collections" / "edge_host" / "hosts.yml"


def test_kickstart_launch_uses_the_flat_inventory() -> None:
    text = KS.read_text(encoding="utf-8")
    assert "ANSIBLE_CONFIG=/var/lib/edge-ansible/ansible.cfg" in text
    assert "ANSIBLE_COLLECTIONS_PATH=/var/lib/edge-ansible/collections" in text
    assert "ANSIBLE_REMOTE_TEMP=/var/tmp/edge-ansible" in text
    assert "-i /var/lib/edge-ansible/hosts.yml" in text
    assert "-c local" in text
    assert "/var/lib/edge-ansible/playbooks/edge-mirror-registry.yaml" in text
    assert "--vault-id edge@/usr/local/sbin/site-vault-id" in text
    assert "cat > /var/lib/edge-ansible/hosts " not in text
    assert "/var/lib/edge-ansible/hosts <<" not in text
    assert "ANSIBLE_ROLES_PATH=/var/lib/edge-ansible/roles" not in text
    assert "install -d -m 1777 /var/tmp/edge-ansible" in text


def test_edge_ansible_cfg_names_roles_and_collections() -> None:
    text = CONFIG.read_text(encoding="utf-8")
    assert "roles_path = roles" in text
    assert "collections_path = collections" in text
    assert "collections_paths" not in text
    assert "inventory = hosts.yml" in text
    assert "inventory/example" not in text
    assert "collections/drive_builder/roles" not in text


def test_shared_inventory_does_not_force_a_local_connection() -> None:
    text = HOSTS.read_text(encoding="utf-8")
    assert "ansible_connection" not in text
    assert "ansible_remote_tmp" not in text
    assert "ansible_python_interpreter" not in text
    assert "placeholders" in text
