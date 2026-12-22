"""The Semaphore vault task updates one key and uses the 2.18 vaults field."""
from pathlib import Path

import yaml

TASKS = Path(__file__).resolve().parents[1] / "tasks" / "semaphore-vault-password.yaml"


def test_keys_are_listed_before_create_and_update_uses_put():
    text = TASKS.read_text(encoding="utf-8")
    listed = text.index("List project access keys")
    created = text.index("Create the site-vault key")
    updated = text.index("Update the existing site-vault key")
    assert listed < created < updated
    assert "/keys/{{ _semaphore_vault_key_id }}" in text
    assert "/templates/{{ item.id }}" in text
    assert "/templates/{{ item.json.id }}" in text
    assert "/vaults" not in text
    assert "/etc/semaphore/site-vault.stamp" in text
    assert "ansible_failed_task.name" in text
    assert "ansible_failed_result.status" in text
    document = yaml.safe_load(text)
    names = []

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if "name" in node:
                names.append(node["name"])
            for value in node.values():
                walk(value)

    walk(document)
    assert names.index("List project access keys") < names.index("Create the site-vault key")
    assert "'type': 'password'" in text
    assert "v2.18" in text
    assert "site-vault.stamp" in text
