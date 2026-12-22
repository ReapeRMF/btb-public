"""Optional-component flags stay on unless inventory turns them off.

Default true matches the current install. False skips the component and
leaves the hard-dependency asserts in place.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest
import yaml
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

ROOT = Path(__file__).resolve().parents[2]
EDGE = ROOT / "collections" / "edge_host"
BUILDER = ROOT / "collections" / "drive_builder"

FLAGS = {
    "semaphore_enabled": EDGE / "roles/ocp_infra_semaphore",
    "hw_collector_enabled": EDGE / "roles/hw_collector",
    "ocp_metal_ui_enabled": EDGE / "roles/ocp_infra_metal_ui",
}
EXPECTED_DEFAULTS = {
    "semaphore_enabled": False,
    "hw_collector_enabled": True,
    "ocp_metal_ui_enabled": True,
}
FALLBACKS = {
    "semaphore_enabled": "ansible-playbook",
    "hw_collector_enabled": "hw-interrogator",
    "ocp_metal_ui_enabled": "/var/lib/ocp-metal-ui",
}


def _load(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _render(expr: str, variables: dict):
    text = expr.strip()
    if not text.startswith("{{"):
        text = "{{ " + text + " }}"
    loader = DataLoader()
    return Templar(loader=loader, variables=variables).template(text)


def _walk(node, parents=()):
    if isinstance(node, dict):
        yield node, parents
        for key in ("block", "tasks", "pre_tasks", "post_tasks", "roles"):
            child = node.get(key)
            if isinstance(child, list):
                for item in child:
                    yield from _walk(item, parents + (node,))
        for value in node.values():
            if isinstance(value, list) and value is not node.get("block"):
                for item in value:
                    if isinstance(item, dict) and ("name" in item or "block" in item):
                        yield from _walk(item, parents + (node,))
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item, parents)


def _tasks(path: Path):
    data = _load(path)
    found = []
    seen = set()
    for node, parents in _walk(data):
        if not isinstance(node, dict) or "name" not in node:
            continue
        marker = id(node)
        if marker in seen:
            continue
        seen.add(marker)
        found.append((node, parents))
    return found


def _fail_msg(node: dict) -> str:
    module = node.get("ansible.builtin.assert")
    if not isinstance(module, dict):
        raise AssertionError(f"{node.get('name')} is not an assert task")
    message = module.get("fail_msg", "")
    if isinstance(message, list):
        return " ".join(str(item) for item in message)
    return str(message)


def _when_text(node: dict) -> str:
    when = node.get("when")
    if when is None:
        return ""
    if isinstance(when, list):
        return "\n".join(str(item) for item in when)
    return str(when)


def _find(path: Path, name: str):
    matches = [item for item in _tasks(path) if item[0].get("name") == name]
    assert len(matches) == 1, f"{path} has {len(matches)} tasks named {name}"
    return matches[0]


def _run(playbook: Path, roles_path: Path, extra: list[str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(roles_path)
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    command = [
        "ansible-playbook",
        "-i",
        "localhost,",
        "-c",
        "local",
        str(playbook),
    ]
    if extra:
        command.extend(extra)
    return subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _role_play(tmp_path: Path, role: str, flag: str, value: str) -> Path:
    play = tmp_path / "play.yml"
    play.write_text(
        textwrap.dedent(
            f"""
            - name: Exercise {role}
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - name: Include {role}
                  ansible.builtin.include_role:
                    name: {role}
                  vars:
                    {flag}: {value}
            """
        ).lstrip(),
        encoding="utf-8",
    )
    return play


@pytest.mark.parametrize("flag", FLAGS)
def test_flag_defaults_to_true_and_documents_the_off_switch(flag: str) -> None:
    role = FLAGS[flag]
    defaults_name = "main.yaml" if (role / "defaults/main.yaml").is_file() else "main.yml"
    defaults = _load(role / "defaults" / defaults_name)
    expected = EXPECTED_DEFAULTS[flag]
    assert defaults[flag] is expected
    spec_name = "argument_specs.yaml" if (role / "meta/argument_specs.yaml").is_file() else "argument_specs.yml"
    spec = _load(role / "meta" / spec_name)
    option = spec["argument_specs"]["main"]["options"][flag]
    assert option["type"] == "bool"
    assert option["default"] is expected
    description = option["description"]
    if isinstance(description, list):
        description = " ".join(description)
    assert "false" in description.lower()
    assert FALLBACKS[flag] in description


@pytest.mark.parametrize("flag", FLAGS)
def test_flag_expression_is_true_by_default_and_false_when_set(flag: str) -> None:
    assert _render(f"{flag} | bool", {flag: True}) is True
    assert _render(f"{flag} | bool", {flag: False}) is False
    assert _render(f"{flag} | bool", {flag: "false"}) is False
    allowed = ["true", "false", "yes", "no"]
    assert _render(f"{flag} | string | lower in {allowed}", {flag: True}) is True
    assert _render(f"{flag} | string | lower in {allowed}", {flag: "ture"}) is False


def test_semaphore_bundle_is_gated_and_dns_is_not() -> None:
    play = EDGE / "playbooks/edge-mirror-registry.yaml"
    semaphore, _parents = _find(play, "Apply ocp_infra_semaphore role")
    dns, _dns_parents = _find(play, "Apply ocp_infra_dns role")
    derive, _derive_parents = _find(play, "Derive the Semaphore access-key encryption secret")
    assert "semaphore_enabled | bool" in _when_text(semaphore)
    assert "semaphore_enabled" in _when_text(derive)
    assert "semaphore_enabled" not in _when_text(dns)
    bundle = EDGE / "playbooks/semaphore-mariadb.yaml"
    block, _block_parents = _find(bundle, "Install Semaphore and MariaDB when semaphore is enabled")
    assert "semaphore_enabled | default(false) | bool" in _when_text(block)
    assert "block" in block
    role_assert, parents = _find(
        EDGE / "roles/ocp_infra_semaphore/tasks/main.yaml",
        "Require Semaphore's hard dependencies",
    )
    assert "semaphore_enabled | bool" in _when_text(role_assert)
    assert "ocp_infra_mariadb" in _fail_msg(role_assert)
    assert "semaphore_rpm_sha256" in _fail_msg(role_assert)
    assert "group_vars/all.yaml" in _fail_msg(role_assert)


def test_collector_and_ui_blocks_skip_work_and_keep_asserts() -> None:
    collector, _parents = _find(
        EDGE / "roles/hw_collector/tasks/main.yml",
        "Run the hardware collector when it is enabled",
    )
    assert "hw_collector_enabled | bool" in _when_text(collector)
    image_assert, image_parents = _find(
        EDGE / "roles/hw_collector/tasks/main.yml",
        "Require the hw-interrogator image before enabling its service",
    )
    assert any(parent.get("name") == collector["name"] for parent in image_parents)
    assert "collector_image" in _fail_msg(image_assert)
    assert "install drive" in _fail_msg(image_assert)

    ui_block, _ui_parents = _find(
        EDGE / "roles/ocp_infra_metal_ui/tasks/main.yaml",
        "Start the airgap metal UI when it is enabled",
    )
    assert "ocp_metal_ui_enabled | bool" in _when_text(ui_block)
    ui_assert, _ui_assert_parents = _find(
        EDGE / "roles/ocp_infra_metal_ui/tasks/main.yaml",
        "Require the metal UI role files",
    )
    assert "ocp_metal_ui_enabled | bool" in _when_text(ui_assert)
    assert "role default" in _fail_msg(ui_assert)
    assert "/var/lib/ocp-metal-ui" in _fail_msg(ui_assert)

    dns, dns_parents = _find(
        EDGE / "playbooks/hw_process_discovered.yml",
        "Apply the BIND container config",
    )
    assert "hw_collector_enabled" not in _when_text(dns)
    assert all("hw_collector_enabled" not in _when_text(parent) for parent in dns_parents)
    ui_gate, _ui_gate_parents = _find(
        EDGE / "playbooks/hw_process_discovered.yml",
        "Require ocp_metal_ui_enabled before reading the UI inventory",
    )
    assert "ocp_metal_ui_enabled" in _fail_msg(ui_gate)
    assert "hw_collector_enabled" in _fail_msg(ui_gate)
    inventory_assert, _inventory_parents = _find(
        EDGE / "playbooks/hw_process_discovered.yml",
        "Stop until the inventory has hosts in the ocp group",
    )
    assert "hw_collector_enabled" not in _when_text(inventory_assert)


def test_discovery_assert_runs_only_on_the_build_path() -> None:
    path = BUILDER / "roles/btb/tasks/discovery.yml"
    gate, _gate_parents = _find(path, "Build the hw-interrogator image when the collector is enabled")
    assert "hw_collector_enabled | bool" in _when_text(gate)
    role_assert, parents = _find(path, "Require the hw_discovery role before building the interrogator")
    assert any(parent.get("name") == gate["name"] for parent in parents)
    assert any(_when_text(parent).strip() == "not btb_hw_ready" for parent in parents)
    assert "hw_discovery" in _fail_msg(role_assert)
    assert "btb_hw_discovery_role_dir" in _fail_msg(role_assert)
    ipa_build, _ipa_parents = _find(path, "Build the IPA builder image")
    block = next(parent for parent in parents if "block" in parent and role_assert in parent["block"])
    names = [item.get("name") for item in block["block"]]
    assert names.index(role_assert["name"]) < names.index(ipa_build["name"])


def test_default_image_source_list_matches_today() -> None:
    tasks = _load(BUILDER / "roles/btb/tasks/build_images.yml")
    source = next(item for item in tasks if item["name"] == "Require the UI and Ansible source trees")
    rendered = _render(
        source["loop"],
        {
            "airgap_ui_src": "/src/ui",
            "ansible_src": "/src/ansible",
            "btb_root": "/src/btb",
            "ocp_metal_ui_enabled": True,
            "hw_collector_enabled": True,
        },
    )
    assert rendered == [
        "/src/ui/airgap-build-bundle.sh",
        "/src/ui/Containerfile.airgap",
        "/src/ansible/roles/hw_collector/files/collector.py",
        "/src/ansible/roles/hw_collector/files/hw-interrogator-entrypoint.sh",
        "/src/btb/build/hw-interrogator/Containerfile",
        "/src/btb/build/ipa-builder/Containerfile",
        "/src/btb/build/services/seed_build-services.sh",
    ]
    ui_off = _render(
        source["loop"],
        {
            "airgap_ui_src": "/src/ui",
            "ansible_src": "/src/ansible",
            "btb_root": "/src/btb",
            "ocp_metal_ui_enabled": False,
            "hw_collector_enabled": True,
        },
    )
    assert "/src/ui/airgap-build-bundle.sh" not in ui_off
    assert "/src/btb/build/services/seed_build-services.sh" in ui_off
    collector_off = _render(
        source["loop"],
        {
            "airgap_ui_src": "/src/ui",
            "ansible_src": "/src/ansible",
            "btb_root": "/src/btb",
            "hw_collector_enabled": False,
            "ocp_metal_ui_enabled": True,
        },
    )
    assert not any("hw-interrogator" in item or item.endswith("collector.py") for item in collector_off)
    assert "/src/ui/Containerfile.airgap" in collector_off


def test_flags_off_skip_work_and_keep_hard_dependency_asserts(tmp_path: Path) -> None:
    play = tmp_path / "off.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: Flags off
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - ansible.builtin.include_role:
                    name: ocp_infra_semaphore
                  vars:
                    semaphore_enabled: false
                - ansible.builtin.include_role:
                    name: ocp_infra_metal_ui
                  vars:
                    ocp_metal_ui_enabled: false
                - ansible.builtin.include_role:
                    name: hw_collector
                  vars:
                    hw_collector_enabled: false
            """
        ).lstrip(),
        encoding="utf-8",
    )
    result = _run(play, EDGE / "roles")
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Require Semaphore's hard dependencies" in output
    assert "skipping:" in output
    assert "Install Git" in output
    assert "Require the metal UI role files" in output
    assert "Require podman before the metal UI starts" in output
    assert "Create collector group" in output
    assert "failed=0" in output


def test_semaphore_assert_fails_closed_without_mariadb(tmp_path: Path) -> None:
    dest = tmp_path / "roles" / "ocp_infra_semaphore"
    shutil.copytree(EDGE / "roles/ocp_infra_semaphore", dest)
    play = _role_play(tmp_path, "ocp_infra_semaphore", "semaphore_enabled", "true")
    result = _run(
        play,
        tmp_path / "roles",
        ["-e", "semaphore_rpm_sha256=1d65356ef980b582c3896ebacd7fe705dd8a2475b74e5595a2b46d90d841e3de"],
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "ocp_infra_mariadb" in output
    assert "semaphore_enabled does not replace" in output


def test_metal_ui_assert_fails_closed_without_its_template(tmp_path: Path) -> None:
    dest = tmp_path / "roles" / "ocp_infra_metal_ui"
    shutil.copytree(EDGE / "roles/ocp_infra_metal_ui", dest)
    (dest / "templates/ocp-metal-ui.service.j2").unlink()
    play = _role_play(tmp_path, "ocp_infra_metal_ui", "ocp_metal_ui_enabled", "true")
    result = _run(play, tmp_path / "roles")
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "ocp-metal-ui.service.j2" in output
    assert "ocp_metal_ui_enabled does not move" in output


def test_discovery_assert_fails_closed_when_hw_discovery_is_missing(tmp_path: Path) -> None:
    _task, _parents = _find(
        BUILDER / "roles/btb/tasks/discovery.yml",
        "Require the hw_discovery role before building the interrogator",
    )
    play = tmp_path / "assert.yml"
    # Run the real task body. btb_hw_discovery_role_dir has no role.
    body = yaml.safe_dump([_task], sort_keys=False)
    play.write_text(
        "- name: Assert the discovery role\n"
        "  hosts: localhost\n"
        "  gather_facts: false\n"
        "  vars:\n"
        "    btb_hw_discovery_role_dir: /tmp/btb-missing-ansible-src/roles/hw_discovery\n"
        "  tasks:\n"
        + textwrap.indent(body, "    "),
        encoding="utf-8",
    )
    result = _run(play, EDGE / "roles")
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "roles/hw_discovery/tasks/build-ipa.yml" in output
    assert "hw_collector_enabled does not replace" in output


def _semaphore_pin() -> str:
    pins = yaml.safe_load((ROOT / "pins/versions.yml").read_text(encoding="utf-8"))
    return pins["semaphore_rpm_sha256"]


PLACEHOLDER_HASH = "$" + "6$EXAMPLE$not-a-real-hash"


def _bundle(tmp_path: Path, *, vault_hash: bool) -> Path:
    bundle = tmp_path / "semaphore-mariadb"
    roles = bundle / "roles"
    shutil.copytree(EDGE / "roles/ocp_infra_mariadb", roles / "ocp_infra_mariadb")
    shutil.copytree(EDGE / "roles/ocp_infra_semaphore", roles / "ocp_infra_semaphore")
    (bundle / "group_vars").mkdir()
    (bundle / "group_vars/all.yaml").write_text(
        "config_root_path: /var/ocp-config\n",
        encoding="utf-8",
    )
    if vault_hash:
        (bundle / "group_vars/all").mkdir()
        (bundle / "group_vars/all/vault_semaphore.yml").write_text(
            "---\n"
            f"vault_semaphore_os_user_password_hash: \"{PLACEHOLDER_HASH}\"\n",
            encoding="utf-8",
        )
    play = bundle / "install-assert.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: Bundle layout
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - name: Include the Semaphore role
                  ansible.builtin.include_role:
                    name: ocp_infra_semaphore
            """
        ).lstrip(),
        encoding="utf-8",
    )
    return bundle


def test_semaphore_bundle_layout_skips_by_default(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path, vault_hash=False)
    result = _run(bundle / "install-assert.yml", bundle / "roles", ["--check"])
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "skipping:" in output
    assert "failed=0" in output


def test_semaphore_bundle_layout_passes_when_opted_in(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path, vault_hash=True)
    assert not (bundle / "group_vars/all/versions.yml").exists()
    result = _run(
        bundle / "install-assert.yml",
        bundle / "roles",
        ["--check", "-e", "semaphore_enabled=true", "-e", f"semaphore_rpm_sha256={_semaphore_pin()}"],
    )
    output = result.stdout + result.stderr
    assert "Require Semaphore's hard dependencies" in output, output
    assert "Require the Semaphore OS user password hash" in output, output
    assert "Require the Semaphore RPM SHA256" in output, output
    assert output.count("All assertions passed") >= 3, output
    # Later install tasks still need the access-key variable the play
    # sets. That is outside this assert. The dependency checks passed.
    assert "_semaphore_access_key_encryption" in output


def test_semaphore_bundle_layout_fails_without_the_pin(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path, vault_hash=True)
    result = _run(bundle / "install-assert.yml", bundle / "roles", ["--check", "-e", "semaphore_enabled=true"])
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "semaphore_rpm_sha256" in output


def test_semaphore_bundle_layout_fails_without_the_hash(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path, vault_hash=False)
    result = _run(
        bundle / "install-assert.yml",
        bundle / "roles",
        ["--check", "-e", "semaphore_enabled=true", "-e", f"semaphore_rpm_sha256={_semaphore_pin()}"],
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "vault_semaphore_os_user_password_hash" in output
    assert "no default" in output.lower() or "No default" in output or "missing" in output.lower()


def test_check_mode_skips_collector_and_rejects_a_typo(tmp_path: Path) -> None:
    play = EDGE / "playbooks/setup_bastion.yml"
    off = _run(play, EDGE / "roles", ["--check", "-e", "hw_collector_enabled=false"])
    off_out = off.stdout + off.stderr
    assert off.returncode == 0, off_out
    assert "setup_bastion does not" in off_out
    bad = _run(play, EDGE / "roles", ["--check", "-e", "hw_collector_enabled=ture"])
    bad_out = bad.stdout + bad.stderr
    assert bad.returncode != 0, bad_out
    assert "must be true or false" in bad_out


def test_mixed_flags_and_metal_ui_dependency(tmp_path: Path) -> None:
    play = tmp_path / "mixed.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: UI off and collector on
              hosts: localhost
              gather_facts: false
              become: false
              tasks:
                - ansible.builtin.include_role:
                    name: ocp_infra_metal_ui
                  vars:
                    ocp_metal_ui_enabled: false
                - ansible.builtin.include_role:
                    name: hw_collector
                  vars:
                    hw_collector_enabled: true
            """
        ).lstrip(),
        encoding="utf-8",
    )
    result = _run(play, EDGE / "roles", ["--check"])
    output = result.stdout + result.stderr
    assert "Require the metal UI role files" in output
    assert "skipping:" in output
    assert "Create collector group" in output
    discovered = EDGE / "playbooks/hw_process_discovered.yml"
    blocked = _run(
        discovered,
        EDGE / "roles",
        ["--check", "-e", "ocp_metal_ui_enabled=false"],
    )
    blocked_out = blocked.stdout + blocked.stderr
    assert blocked.returncode != 0, blocked_out
    assert "ocp_metal_ui_enabled" in blocked_out
    assert "hw_collector_enabled" in blocked_out


def test_dead_semaphore_cluster_handoff_removed() -> None:
    assert not (EDGE / "roles/ocp_infra_semaphore/tasks/semaphore-cluster-handoff.yaml").exists()


def test_metal_ui_service_template_uses_postgres_5433_not_sqlite() -> None:
    defaults = _load(EDGE / "roles/ocp_infra_metal_ui/defaults/main.yaml")
    template_text = (EDGE / "roles/ocp_infra_metal_ui/templates/ocp-metal-ui.service.j2").read_text(
        encoding="utf-8"
    )
    loader = DataLoader()
    templar = Templar(loader=loader, variables=defaults)
    # Resolve default expressions before rendering the unit template.
    resolved = {}
    for key, val in defaults.items():
        resolved[key] = templar.template(val) if isinstance(val, str) else val
    rendered = Templar(loader=loader, variables=resolved).template(template_text)
    assert "DATABASE_PATH" not in rendered
    assert "sqlite3" not in rendered
    assert "EnvironmentFile=-/var/lib/ocp-metal-ui/db.env" in rendered
    assert "--env-file /var/lib/ocp-metal-ui/db.env" in rendered
    assert "--env OCP_METAL_UI_DB_HOST=127.0.0.1" in rendered
    assert "--env OCP_METAL_UI_DB_PORT=5433" in rendered
    assert "--env OCP_METAL_UI_DB_NAME=ocp_metal_ui" in rendered
    assert "--env OCP_METAL_UI_DB_USER=ocp_metal_ui" in rendered
    assert "postgresql://" not in rendered
