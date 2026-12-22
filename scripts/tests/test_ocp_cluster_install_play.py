"""playbooks/ocp-cluster-install.yaml end to end with fakes.

Fake openshift-install-fips (fake_openshift_install.py) and the Redfish
virtual media stub (redfish_vmedia_stub.py). No UI, no Semaphore.
"""

from __future__ import annotations

import grp
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
PLAYBOOK = ROOT / "collections" / "edge_host" / "playbooks" / "ocp-cluster-install.yaml"
ROLES = ROOT / "collections" / "edge_host" / "roles"
USERNAME = "not-a-real-ilo-user"
PASSWORD = "not-a-real-ilo-password"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_openshift_install as fake  # noqa: E402
from redfish_vmedia_stub import VmediaStub  # noqa: E402

INSTALL_CONFIG = (
    "apiVersion: v1\nbaseDomain: example.test\nmetadata:\n  name: ocp\n"
    "pullSecret: '{\"auths\":{\"r.example.test\":{\"auth\":\"fake-pull-secret-not-real\"}}}'\n"
    "imageDigestSources:\n- mirrors:\n  - r.example.test:8443/ocp/openshift/release\n"
    "  source: quay.io/openshift-release-dev/ocp-v4.0-art-dev\n"
    "additionalTrustBundle: |\n  -----BEGIN CERTIFICATE-----\n  bm90LXJlYWw=\n  -----END CERTIFICATE-----\n"
)
GROUP = grp.getgrgid(os.getgid()).gr_name
AGENT_CONFIG = "apiVersion: v1alpha1\nkind: AgentConfig\nrendezvousIP: 192.0.2.21\n"


def _playbook_bin():
    return shutil.which("ansible-playbook") or str(Path.home() / ".local" / "bin" / "ansible-playbook")


def _setup(tmp_path, pair_in="install"):
    base = tmp_path / "baremetal"
    install = base / "install"
    install.mkdir(parents=True)
    fake.install(base)
    src = install if pair_in == "install" else tmp_path / pair_in
    if pair_in == "ui-workspace":
        src = src / "cluster-install"
    src.mkdir(parents=True, exist_ok=True)
    (src / "install-config.yaml").write_text(INSTALL_CONFIG)
    (src / "agent-config.yaml").write_text(AGENT_CONFIG)
    nmstatectl = tmp_path / "nmstatectl"
    nmstatectl.write_text("#!/bin/sh\nexit 0\n")
    nmstatectl.chmod(0o755)
    return base, install


def _run(tmp_path, base, extra=None, playbook=None, cwd=None, config=None, roles_path=None):
    values = {
        # Tests run unprivileged; the play uses become on the edge host.
        "ansible_become": False,
        "ocp_cluster": {"installer_dir": str(base), "install_dir": str(base / "install"),
                        "agent_iso_stage_dir": str(tmp_path / "www" / "pub")},
        "ocp_cluster_install_ui_workspace": str(tmp_path / "no-ui"),
        "ocp_cluster_install_iso_url": "http://192.0.2.10/pub/ocp-agent/agent.x86_64.iso",
        "ocp_cluster_agent_iso_nmstatectl_path": str(tmp_path / "nmstatectl"),
        "ocp_cluster_agent_iso_publish_group": GROUP,
        "ocp_cluster_agent_iso_publish_httpd_conf": str(tmp_path / "httpd" / "btb-ocp-agent-iso.conf"),
        "ocp_cluster_agent_iso_publish_httpd_reload": False,
        "ocp_cluster_install_wait_retry_delay_seconds": 0,
        # The ocpadmin step is on by default; its own tests turn it on.
        "btb_install_step_ocpadmin_enabled": False,
    }
    values.update(extra or {})
    extra_file = tmp_path / "extra.yml"
    extra_file.write_text(yaml.safe_dump(values))
    inventory = tmp_path / "hosts.yml"
    inventory.write_text(
        "edge_mirror_registry:\n  hosts:\n    edge-example:\n      ansible_connection: local\n"
    )
    command = [_playbook_bin(), "-i", str(inventory), str(playbook or PLAYBOOK), "-e", f"@{extra_file}"]
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = roles_path if roles_path is not None else str(ROLES)
    if not env["ANSIBLE_ROLES_PATH"]:
        env.pop("ANSIBLE_ROLES_PATH")
    env["ANSIBLE_CONFIG"] = str(config or (ROOT / "ansible.cfg"))
    env["ANSIBLE_PYTHON_INTERPRETER"] = sys.executable
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["ANSIBLE_DEPRECATION_WARNINGS"] = "False"
    result = subprocess.run(command, cwd=str(cwd or ROOT), env=env, text=True, capture_output=True, check=False)
    result.output = result.stdout + result.stderr
    return result


def _changed(output):
    found = re.findall(r"changed=(\d+)", output)
    assert found, output
    return int(found[-1])


def _no_secrets(output):
    assert "fake-pull-secret-not-real" not in output
    assert "not-a-real-kubeadmin-password" not in output
    assert PASSWORD not in output


def _kinds(base):
    return [" ".join(c.split()[:3]) for c in fake.calls(base)]


def test_manual_flow_from_the_cli(tmp_path):
    base, install = _setup(tmp_path)
    result = _run(tmp_path, base)
    assert result.returncode == 0, result.output
    _no_secrets(result.output)
    assert _kinds(base) == ["agent create image", "agent wait-for bootstrap-complete",
                            "agent wait-for install-complete"]
    # Published for the boot, removed once the install finished.
    assert "Copy the ISO to the publish directory" in result.output
    assert not (tmp_path / "www" / "pub" / "ocp-agent" / "agent.x86_64.iso").exists()
    assert (install / ".btb-install-complete.json").is_file()
    assert (install / ".btb-install-started.json").is_file()
    assert "Boot every node once from the agent ISO" in result.output
    assert "https://console-openshift-console.apps.ocp.example.test" in result.output
    assert "sudo cat" in result.output
    assert "shared edge password" not in result.output
    assert "(off: ocpadmin)" in result.output


def test_rerun_after_install_changes_nothing(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, base).returncode == 0
    calls = len(fake.calls(base))
    result = _run(tmp_path, base)
    assert result.returncode == 0, result.output
    assert len(fake.calls(base)) == calls
    assert _changed(result.output) == 0, result.output


def test_reads_the_pair_from_the_ui_workspace(tmp_path):
    base, install = _setup(tmp_path, pair_in="ui-workspace")
    result = _run(tmp_path, base, extra={"ocp_cluster_install_ui_workspace": str(tmp_path / "ui-workspace")})
    assert result.returncode == 0, result.output
    assert f"Config pair from: {tmp_path / 'ui-workspace' / 'cluster-install'}" in result.output
    assert (install / ".btb-src" / "install-config.yaml").read_text() == INSTALL_CONFIG
    # The UI's copy is left alone; only the install dir's copy is consumed.
    assert (tmp_path / "ui-workspace" / "cluster-install" / "install-config.yaml").is_file()


def test_source_dir_override_wins(tmp_path):
    base, install = _setup(tmp_path, pair_in="cli-dir")
    (tmp_path / "ui-workspace").mkdir()
    result = _run(tmp_path, base, extra={"ocp_cluster_install_source_dir": str(tmp_path / "cli-dir")})
    assert result.returncode == 0, result.output
    assert f"Config pair from: {tmp_path / 'cli-dir'}" in result.output


def test_redfish_flow_boots_then_ejects(tmp_path):
    stub = VmediaStub(USERNAME, PASSWORD, power_state="Off")
    stub.start()
    try:
        base, install = _setup(tmp_path)
        url = "http://192.0.2.10/pub/ocp-agent/agent.x86_64.iso"
        result = _run(tmp_path, base, extra={
            "ocp_cluster": {"installer_dir": str(base), "install_dir": str(install),
                            "agent_iso_stage_dir": str(tmp_path / "www" / "pub"),
                            "nodes": [{"name": "control1", "bmc_address": f"127.0.0.1:{stub.port}"},
                                      {"name": "no-bmc"}]},
            "ocp_cluster_node_boot_method": "redfish_virtual_media",
            "ocp_cluster_node_boot_bmc_username": USERNAME,
            "ocp_cluster_node_boot_bmc_password": PASSWORD,
            "ocp_cluster_node_boot_validate_certs": False,
        })
        assert result.returncode == 0, result.output
        _no_secrets(result.output)
        state = stub.state()
        assert state["reset_types"] == ["On"]
        paths = [w["path"].rsplit("/", 1)[-1] for w in state["writes"]]
        assert paths[0] == "VirtualMedia.InsertMedia"
        assert paths[-1] == "VirtualMedia.EjectMedia"
        assert state["cd"]["Inserted"] is False
        assert list(json.loads((install / ".btb-nodes-booted.json").read_text())["nodes"]) == ["control1"]
        assert url in result.output
    finally:
        stub.stop()


def test_staged_layout_runs_the_play(tmp_path):
    dest = tmp_path / "oem"
    dest.mkdir()
    staged = subprocess.run(
        ["bash", str(ROOT / "scripts" / "stage-drive-payload.sh"), str(ROOT), str(dest)],
        check=False, text=True, capture_output=True,
    )
    assert staged.returncode == 0, staged.stdout + staged.stderr
    play = dest / "ansible" / "playbooks" / "ocp-cluster-install.yaml"
    assert play.read_bytes() == PLAYBOOK.read_bytes()
    assert not (dest / "ansible" / "playbooks" / "ocp-cluster-metal.yaml").exists()
    assert not (dest / "ansible" / "playbooks" / "ocp-cluster-vsphere.yaml").exists()
    base, install = _setup(tmp_path)
    result = _run(tmp_path, base, playbook=play, cwd=dest / "ansible",
                  config=dest / "ansible" / "ansible.cfg", roles_path="")
    assert result.returncode == 0, result.output
    assert (install / ".btb-install-complete.json").is_file()


def test_step_02_builds_the_iso_through_the_role():
    tasks = yaml.safe_load(
        (ROLES / "ocp_cluster_pre_install" / "tasks" / "ocp-generate-install-files.yaml").read_text()
    )
    metal = [t for t in tasks if "baremetal" in str(t.get("when", ""))]
    assert len(metal) == 2, metal
    # Hard dependency asserted first, then the role builds the ISO.
    assert "ocp_cluster_agent_iso" in metal[0]["ansible.builtin.assert"]["fail_msg"]
    assert metal[1]["ansible.builtin.include_role"]["name"] == "ocp_cluster_agent_iso"
    assert metal[1]["vars"]["ocp_cluster_agent_iso_installer_bin"].endswith("/openshift-install-fips")
    meta = yaml.safe_load((ROLES / "ocp_cluster_pre_install" / "meta" / "main.yaml").read_text())
    assert meta["dependencies"] == []
    assert "ocp_cluster_agent_iso" in (ROLES / "ocp_cluster_pre_install" / "README.md").read_text()
    assert "agent create image" not in yaml.safe_dump(tasks)


def test_ocpadmin_step_is_on_by_default_and_can_be_turned_off(tmp_path):
    # the maintainer, Dec 9 2026: on by default. The role's own master switch keeps
    # this test from needing a cluster; the step is included either way.
    base, install = _setup(tmp_path)
    values = {"ocp_cluster_admin_user_enabled": False}
    on = _run(tmp_path, base, extra={**values, "btb_install_step_ocpadmin_enabled": True})
    assert on.returncode == 0, on.output
    assert "Steps: iso, boot, wait, eject, ocpadmin" in on.output
    assert "(off:" not in on.output
    assert re.search(r"TASK \[ocp_cluster_admin_user", on.output), on.output
    off = _run(tmp_path, base, extra={**values, "btb_install_step_ocpadmin_enabled": False})
    assert off.returncode == 0, off.output
    assert not re.search(r"TASK \[ocp_cluster_admin_user", off.output)


def test_play_defaults_leave_every_step_on():
    # No inventory value and no -e: every step flag defaults to true, and
    # none is a play var (play vars would outrank the inventory).
    play = yaml.safe_load(PLAYBOOK.read_text())[0]
    assert not [k for k in play.get("vars", {}) if k.startswith("btb_install_step_")]
    text = PLAYBOOK.read_text()
    for step in ("iso", "boot", "wait", "eject", "ocpadmin"):
        assert f"btb_install_step_{step}_enabled | default(true) | bool" in text, step


def test_step_flags_turn_steps_off(tmp_path):
    base, install = _setup(tmp_path)
    result = _run(tmp_path, base, extra={"btb_install_step_wait_enabled": False,
                                         "btb_install_step_boot_enabled": False})
    assert result.returncode == 0, result.output
    assert _kinds(base) == ["agent create image"]
    assert "(off: boot, wait, ocpadmin)" in result.output
    assert not (install / ".btb-install-complete.json").exists()
    # Not finished, so the ISO stays published for a later boot.
    assert (tmp_path / "www" / "pub" / "ocp-agent" / "agent.x86_64.iso").is_file()
    second = tmp_path / "second"
    second.mkdir()
    base2, install2 = _setup(second)
    skipped = _run(second, base2, extra={"btb_install_step_iso_enabled": False,
                                         "btb_install_step_wait_enabled": False})
    assert skipped.returncode == 0, skipped.output
    assert fake.calls(base2) == []


def test_version_fallback_reads_the_pins(tmp_path):
    base, install = _setup(tmp_path)
    off = {"btb_install_step_iso_enabled": False, "btb_install_step_boot_enabled": False,
           "btb_install_step_wait_enabled": False, "btb_install_step_eject_enabled": False}
    values = {**off, "ocp_cluster": {"agent_iso_stage_dir": str(tmp_path / "www" / "pub")},
              "openshift_releases": [{"version": "4.99.1"}]}
    result = _run(tmp_path, base, extra=values)
    assert result.returncode == 0, result.output
    assert "Install dir: /opt/ocp/baremetal/4.99.1/install" in result.output
    assert "Installer: /opt/ocp/baremetal/4.99.1/openshift-install-fips" in result.output
    latest = _run(tmp_path, base, extra={**values, "openshift_releases": [{"version": "latest"}]})
    assert latest.returncode != 0
    assert "ocp_cluster_install_version" in latest.output
    pinned = _run(tmp_path, base, extra={**values, "openshift_releases": [{"version": "latest"}],
                                         "ocp_cluster_install_version": "4.20.36"})
    assert pinned.returncode == 0, pinned.output
    assert "Install dir: /opt/ocp/baremetal/4.20.36/install" in pinned.output


def _run_without_url(tmp_path, base, extra):
    _run(tmp_path, base, extra={**extra, "btb_install_step_iso_enabled": False,
                                "btb_install_step_wait_enabled": False})
    extra_file = tmp_path / "extra.yml"
    data = yaml.safe_load(extra_file.read_text())
    data.pop("ocp_cluster_install_iso_url")
    extra_file.write_text(yaml.safe_dump(data))
    env = os.environ.copy()
    env.update({"ANSIBLE_ROLES_PATH": str(ROLES), "ANSIBLE_CONFIG": str(ROOT / "ansible.cfg"),
                "ANSIBLE_PYTHON_INTERPRETER": sys.executable, "ANSIBLE_FORCE_COLOR": "0",
                "ANSIBLE_DEPRECATION_WARNINGS": "False"})
    result = subprocess.run(
        [_playbook_bin(), "-i", str(tmp_path / "hosts.yml"), str(PLAYBOOK), "-e", f"@{extra_file}"],
        cwd=str(ROOT), env=env, text=True, capture_output=True, check=False)
    result.output = result.stdout + result.stderr
    return result


def test_iso_url_uses_httpd_port_8080(tmp_path):
    base, install = _setup(tmp_path)
    cluster = {"installer_dir": str(base), "install_dir": str(install)}
    result = _run_without_url(tmp_path, base, {
        "ocp_cluster": {**cluster, "agent_iso_stage_dir": "/var/www/html/pub"},
        "hostname": "edge", "network": {"domain_name": "example.test"}})
    assert result.returncode == 0, result.output
    assert "ISO URL for the BMCs: http://edge.example.test:8080/pub/ocp-agent/agent.x86_64.iso" in result.output
    bad = _run_without_url(tmp_path, base, {
        "ocp_cluster": {**cluster, "agent_iso_stage_dir": str(tmp_path / "elsewhere")},
        "hostname": "edge", "network": {"domain_name": "example.test"}})
    assert bad.returncode != 0
    assert "Set ocp_cluster_install_iso_url" in bad.output


def test_ui_inventory_is_read_as_data(tmp_path):
    stub = VmediaStub(USERNAME, PASSWORD, power_state="Off")
    stub.start()
    try:
        base, install = _setup(tmp_path)
        inventory = tmp_path / "ui-inventory.yml"
        inventory.write_text(yaml.safe_dump({"all": {"children": {
            "ocp": {"hosts": {
                "control1": {"serial_number": "SN1", "bmc_address": f"https://127.0.0.1:{stub.port}"},
                "no-bmc": {"serial_number": "SN2"}}},
            "mgmt": {"hosts": {"dns": {}}}}}}))
        result = _run(tmp_path, base, extra={
            "ocp_cluster_install_node_inventory_file": str(inventory),
            "ocp_cluster_node_boot_method": "redfish_virtual_media",
            "ocp_cluster_node_boot_bmc_username": USERNAME,
            "ocp_cluster_node_boot_bmc_password": PASSWORD,
            "ocp_cluster_node_boot_validate_certs": False,
        })
        assert result.returncode == 0, result.output
        _no_secrets(result.output)
        assert stub.state()["reset_types"] == ["On"]
        assert list(json.loads((install / ".btb-nodes-booted.json").read_text())["nodes"]) == ["control1"]
    finally:
        stub.stop()


def test_ui_inventory_values_are_never_templated(tmp_path):
    base, install = _setup(tmp_path)
    canary = tmp_path / "templated"
    evil = tmp_path / "evil-inventory.yml"
    evil.write_text(yaml.safe_dump({"all": {"children": {"ocp": {"hosts": {
        "control1": {"bmc_address": "{{ lookup('ansible.builtin.pipe', 'touch " + str(canary) + "') }}"}}}}}}))
    refused = _run(tmp_path, base, extra={"ocp_cluster_install_node_inventory_file": str(evil)})
    assert refused.returncode != 0
    assert "not a plain host name or address" in refused.output
    assert not canary.exists()
    assert fake.calls(base) == []


def test_runner_extra_vars_match_the_play(tmp_path):
    # ocp-install-runner (#51) passes these in extra-vars.json; the run
    # dir holds the config pair and the UI inventory.
    base, install = _setup(tmp_path, pair_in="runner-run")
    inventory = tmp_path / "runner-run" / "inventory.yml"
    inventory.write_text("all:\n  children:\n    ocp:\n      hosts: {}\n")
    result = _run(tmp_path, base, extra={
        "ocp_cluster_install_request_id": "example-request",
        "ocp_cluster_install_source_dir": str(tmp_path / "runner-run"),
        "ocp_cluster_agent_iso_source_dir": str(tmp_path / "runner-run"),
        "ocp_cluster_install_node_inventory_file": str(inventory),
    })
    assert result.returncode == 0, result.output
    assert f"Config pair from: {tmp_path / 'runner-run'}" in result.output
    assert (install / ".btb-install-complete.json").is_file()


def test_rerun_after_stopping_before_the_wait_does_not_rebuild(tmp_path):
    base, install = _setup(tmp_path)
    off = {"btb_install_step_wait_enabled": False}
    assert _run(tmp_path, base, extra=off).returncode == 0
    again = _run(tmp_path, base, extra=off)
    assert again.returncode == 0, again.output
    assert _kinds(base) == ["agent create image"]
    assert _changed(again.output) == 0, again.output
