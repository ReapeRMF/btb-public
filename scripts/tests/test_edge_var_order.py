"""Baked edge vars win over the optional configurator fallback."""

from __future__ import annotations

import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
PLAY = ROOT / "collections/edge_host/playbooks/edge-mirror-registry.yaml"


def _real_pre_tasks() -> list:
    loaded = yaml.safe_load(PLAY.read_text(encoding="utf-8"))
    pre_tasks = loaded[0]["pre_tasks"]
    reapply = next(
        task for task in pre_tasks if task["name"].startswith("Reapply baked edge vars")
    )
    assert "playbook_dir | dirname" in reapply["ansible.builtin.include_vars"]["file"]
    assert "playbook_dir | dirname" in reapply["when"]
    return pre_tasks


def test_baked_edge_vars_win_over_fallback_global(tmp_path: Path) -> None:
    playbooks = tmp_path / "playbooks"
    playbooks.mkdir()
    edge_dir = tmp_path / "group_vars" / "all"
    edge_dir.mkdir(parents=True)
    fallback = tmp_path / "fallback" / "global_vars.yaml"
    fallback.parent.mkdir()
    fallback.write_text(
        "hostname: from-fallback\nshared_key: from-fallback\n",
        encoding="utf-8",
    )
    (edge_dir / "edge_vars.yaml").write_text(
        "hostname: from-edge\nshared_key: from-edge\n",
        encoding="utf-8",
    )
    hosts = tmp_path / "hosts"
    hosts.write_text("localhost ansible_connection=local\n", encoding="utf-8")
    play = playbooks / "order.yml"
    document = [
        {
            "name": "Check fallback then baked edge vars",
            "hosts": "localhost",
            "gather_facts": False,
            "vars": {
                "global_vars_file": str(fallback),
                "hostname": "from-all",
                "shared_key": "from-all",
            },
            "pre_tasks": _real_pre_tasks(),
            "tasks": [
                {
                    "name": "Baked edge vars win on a shared key",
                    "ansible.builtin.assert": {
                        "that": [
                            "shared_key == 'from-edge'",
                            "hostname == 'from-edge'",
                        ],
                        "fail_msg": "The configurator fallback overrode baked edge vars.",
                    },
                }
            ],
        }
    ]
    play.write_text(yaml.safe_dump(document), encoding="utf-8")
    result = subprocess.run(
        ["ansible-playbook", "-i", str(hosts), str(play)],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
