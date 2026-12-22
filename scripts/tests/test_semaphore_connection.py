"""Semaphore templates use ssh, not the first-boot local connection."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKUP = (
    ROOT
    / "collections/edge_host/roles/ocp_infra_edge_mirror_registry/files/semaphore-backup-edge.json"
)
HOSTS = ROOT / "collections" / "edge_host" / "hosts.yml"


def test_semaphore_templates_use_ssh_against_the_shared_inventory() -> None:
    backup = json.loads(BACKUP.read_text(encoding="utf-8"))
    inventory = next(item for item in backup["inventories"] if item["name"] == "OCP Inventory")
    assert inventory["inventory"] == "hosts.yml"
    assert inventory["type"] == "file"
    assert inventory["ssh_key"] == "ansible-local"
    templates = backup["templates"]
    assert templates, "Semaphore backup has no templates"
    for template in templates:
        assert template["inventory"] == "OCP Inventory", template["name"]
    env = json.loads(next(item for item in backup["environments"] if item["name"] == "Configuration Root Path")["env"])
    assert "ANSIBLE_CONNECTION" not in env
    assert env["ANSIBLE_COLLECTIONS_PATH"] == "/var/lib/edge-ansible/collections"
    hosts = HOSTS.read_text(encoding="utf-8")
    assert "ansible_connection" not in hosts
    # The ansible-local key is an ssh login. The shared inventory does not
    # override it with ansible_connection: local, so these templates use ssh.
    key = next(item for item in backup["keys"] if item["name"] == "ansible-local")
    assert key["type"] == "login_password"
