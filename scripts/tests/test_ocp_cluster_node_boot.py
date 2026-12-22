"""ocp_cluster_node_boot: Redfish virtual media boot, re-run safety, eject.

redfish_vmedia_stub.py stands in for each iLO.
"""

from __future__ import annotations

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
ROLES = ROOT / "collections" / "edge_host" / "roles"
ROLE = ROLES / "ocp_cluster_node_boot"
USERNAME = "not-a-real-ilo-user"
PASSWORD = "not-a-real-ilo-password"
ISO_URL = "http://192.0.2.10/pub/ocp-agent/agent.x86_64.iso"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from redfish_vmedia_stub import VmediaStub  # noqa: E402


@pytest.fixture
def stubs():
    started = []

    def make(**kwargs):
        stub = VmediaStub(USERNAME, PASSWORD, **kwargs)
        stub.start()
        started.append(stub)
        return stub

    yield make
    for stub in started:
        stub.stop()


def _playbook_bin():
    return shutil.which("ansible-playbook") or str(Path.home() / ".local" / "bin" / "ansible-playbook")


def _install_dir(tmp_path, agent_stamp='{"inputs": {"a": "1"}}\n'):
    install = tmp_path / "install"
    install.mkdir(exist_ok=True)
    if agent_stamp is not None:
        (install / ".btb-agent-iso.json").write_text(agent_stamp)
    return install


def _run(tmp_path, install, servers, extra=None, check=False, roles_path=None, cwd=None, config=None):
    play = tmp_path / "play.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: Node boot under test
              hosts: all
              gather_facts: false
              roles:
                - ocp_cluster_node_boot
            """
        ).lstrip()
    )
    values = {
        "ocp_cluster_node_boot_method": "redfish_virtual_media",
        "ocp_cluster_node_boot_iso_url": ISO_URL,
        "ocp_cluster_node_boot_nodes": [
            {"name": f"master-{i}", "bmc_address": f"127.0.0.1:{s.port}"} for i, s in enumerate(servers)
        ],
        "ocp_cluster_node_boot_bmc_username": USERNAME,
        "ocp_cluster_node_boot_bmc_password": PASSWORD,
        # The stub certificate is self-signed. Production default is true.
        "ocp_cluster_node_boot_validate_certs": False,
        "ocp_cluster_node_boot_install_dir": str(install),
    }
    values.update(extra or {})
    extra_file = tmp_path / "extra.yml"
    extra_file.write_text(yaml.safe_dump(values))
    inventory = tmp_path / "hosts.yml"
    inventory.write_text("all:\n  hosts:\n    edge-example:\n      ansible_connection: local\n")
    command = [_playbook_bin(), "-i", str(inventory), str(play), "-e", f"@{extra_file}"]
    if check:
        command.append("--check")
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


def _assert_no_creds(output):
    assert PASSWORD not in output
    assert USERNAME not in output


def test_boots_off_and_on_nodes_and_stamps(tmp_path, stubs):
    off, on = stubs(power_state="Off"), stubs(power_state="On")
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [off, on])
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    for stub, reset in ((off, "On"), (on, "ForceRestart")):
        state = stub.state()
        assert state["cd"] == {"Inserted": True, "Image": ISO_URL}
        assert state["boot"]["BootSourceOverrideTarget"] == "Cd"
        assert state["boot"]["BootSourceOverrideEnabled"] == "Once"
        assert state["reset_types"] == [reset]
    stamp = json.loads((install / ".btb-nodes-booted.json").read_text())
    assert sorted(stamp["nodes"]) == ["master-0", "master-1"]
    assert "iso_url" not in stamp
    assert all(len(v) == 64 for v in stamp["nodes"].values())


def test_rerun_never_reboots(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    assert _run(tmp_path, install, [node]).returncode == 0
    writes = len(node.state()["writes"])
    result = _run(tmp_path, install, [node])
    assert result.returncode == 0, result.output
    assert _changed(result.output) == 0, result.output
    assert len(node.state()["writes"]) == writes
    assert node.state()["reset_types"] == ["ForceRestart"]
    assert "already booted from this ISO" in result.output


def test_rebuilt_iso_boots_again(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    assert _run(tmp_path, install, [node]).returncode == 0
    (install / ".btb-agent-iso.json").write_text('{"inputs": {"a": "2"}}\n')
    result = _run(tmp_path, install, [node])
    assert result.returncode == 0, result.output
    assert node.state()["reset_types"] == ["ForceRestart", "ForceRestart"]
    # Same URL already inserted: no eject, no second insert.
    inserts = [w for w in node.state()["writes"] if w["path"].endswith("InsertMedia")]
    assert len(inserts) == 1


def test_finished_install_never_reboots_even_with_new_inputs(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    (install / ".btb-install-complete.json").write_text("{}\n")
    result = _run(tmp_path, install, [node])
    assert result.returncode == 0, result.output
    assert node.state()["writes"] == []
    assert "Not booting any node" in result.output
    forced = _run(tmp_path, install, [node], extra={"ocp_cluster_install_force": True})
    assert forced.returncode == 0, forced.output
    assert node.state()["reset_types"] == ["ForceRestart"]


def test_other_media_is_ejected_first(tmp_path, stubs):
    node = stubs(image="http://192.0.2.99/old.iso")
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node])
    assert result.returncode == 0, result.output
    paths = [w["path"].rsplit("/", 1)[-1] for w in node.state()["writes"]]
    assert paths[:2] == ["VirtualMedia.EjectMedia", "VirtualMedia.InsertMedia"]
    assert node.state()["cd"]["Image"] == ISO_URL


def test_non_hpe_bmc_is_refused(tmp_path, stubs):
    node = stubs(vendor="Dell")
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node])
    assert result.returncode != 0
    assert "HPE iLO only" in result.output
    assert "manual" in result.output
    assert node.state()["writes"] == []
    _assert_no_creds(result.output)


def test_wrong_password_names_the_node_not_the_password(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_bmc_password": "wrong-not-real"})
    assert result.returncode != 0
    assert "master-0" in result.output
    assert "wrong-not-real" not in result.output
    assert node.state()["writes"] == []


def test_missing_password_fails_before_any_call(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_bmc_password": ""})
    assert result.returncode != 0
    assert node.state()["writes"] == []
    _assert_no_creds(result.output)
    # The assert is not no_log, so its message shows (#49 S1).
    assert "shared iLO account" in result.output
    assert "censored" not in result.output


def test_check_mode_reads_only(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], check=True)
    assert result.returncode == 0, result.output
    assert node.state()["writes"] == []
    assert "Would" in result.output
    assert not (install / ".btb-nodes-booted.json").exists()
    _assert_no_creds(result.output)


def test_manual_prints_instructions_and_changes_nothing(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_method": "manual"})
    assert result.returncode == 0, result.output
    assert ISO_URL in result.output
    assert "master-0" in result.output
    assert node.state()["writes"] == []
    assert _changed(result.output) == 0
    assert not (install / ".btb-nodes-booted.json").exists()


def test_none_does_nothing(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_method": "none"})
    assert result.returncode == 0, result.output
    assert node.state()["writes"] == []


def test_eject_removes_only_the_agent_iso(tmp_path, stubs):
    ours, other = stubs(image=ISO_URL), stubs(image="http://192.0.2.99/other.iso")
    install = _install_dir(tmp_path)
    (install / ".btb-install-complete.json").write_text("{}\n")
    result = _run(tmp_path, install, [ours, other], extra={"ocp_cluster_node_boot_action": "eject"})
    assert result.returncode == 0, result.output
    assert ours.state()["cd"]["Inserted"] is False
    assert other.state()["cd"]["Image"] == "http://192.0.2.99/other.iso"
    assert ours.state()["reset_types"] == [] and other.state()["reset_types"] == []
    again = _run(tmp_path, install, [ours, other], extra={"ocp_cluster_node_boot_action": "eject"})
    assert _changed(again.output) == 0, again.output


def test_password_is_no_log_in_specs_and_needles():
    spec = yaml.safe_load((ROLE / "meta" / "argument_specs.yml").read_text())
    options = spec["argument_specs"]["main"]["options"]
    assert options["ocp_cluster_node_boot_bmc_password"]["no_log"] is True
    assert "_bmc_password" in (ROOT / "scripts" / "check-secret-no-log.py").read_text()
    assert "192.0.2." in (ROLE / "examples" / "hosts.yml").read_text()


def test_staged_layout_runs_the_role(tmp_path, stubs):
    dest = tmp_path / "oem"
    dest.mkdir()
    staged = subprocess.run(
        ["bash", str(ROOT / "scripts" / "stage-drive-payload.sh"), str(ROOT), str(dest)],
        check=False, text=True, capture_output=True,
    )
    assert staged.returncode == 0, staged.stdout + staged.stderr
    staged_role = dest / "ansible" / "roles" / "ocp_cluster_node_boot"
    for rel in ("tasks/main.yml", "tasks/redfish.yml", "tasks/node.yml", "tasks/find_cd.yml",
                "tasks/eject.yml", "meta/argument_specs.yml", "defaults/main.yml", "README.md"):
        assert (staged_role / rel).is_file(), rel
    node = stubs()
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], roles_path="", cwd=dest / "ansible",
                  config=dest / "ansible" / "ansible.cfg")
    assert result.returncode == 0, result.output
    assert node.state()["reset_types"] == ["ForceRestart"]


def _resets(stub):
    return stub.state()["reset_types"]


def test_new_iso_url_for_the_same_iso_reboots_nothing(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    assert _run(tmp_path, install, [node]).returncode == 0
    result = _run(tmp_path, install, [node],
                  extra={"ocp_cluster_node_boot_iso_url": "https://edge.example.test/pub/ocp-agent/agent.x86_64.iso"})
    assert result.returncode == 0, result.output
    assert _resets(node) == ["ForceRestart"]
    assert _changed(result.output) == 0, result.output


def test_added_worker_boots_only_the_new_node(tmp_path, stubs):
    first, second = stubs(), stubs()
    install = _install_dir(tmp_path)
    assert _run(tmp_path, install, [first]).returncode == 0
    result = _run(tmp_path, install, [first, second])
    assert result.returncode == 0, result.output
    assert _resets(first) == ["ForceRestart"]
    assert _resets(second) == ["ForceRestart"]
    assert sorted(json.loads((install / ".btb-nodes-booted.json").read_text())["nodes"]) == ["master-0", "master-1"]


def test_retry_after_a_failed_node_boots_only_that_node(tmp_path, stubs):
    good, bad = stubs(), stubs(fail_reset=True)
    install = _install_dir(tmp_path)
    failed = _run(tmp_path, install, [good, bad])
    assert failed.returncode != 0
    assert "master-1" in failed.output
    _assert_no_creds(failed.output)
    assert list(json.loads((install / ".btb-nodes-booted.json").read_text())["nodes"]) == ["master-0"]
    bad.fail_reset = False
    retry = _run(tmp_path, install, [good, bad])
    assert retry.returncode == 0, retry.output
    assert _resets(good) == ["ForceRestart"]
    assert _resets(bad) == ["ForceRestart"]


def test_started_install_reboots_nothing(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    assert _run(tmp_path, install, [node]).returncode == 0
    (install / ".btb-install-started.json").write_text("{}\n")
    writes = len(node.state()["writes"])
    result = _run(tmp_path, install, [node])
    assert result.returncode == 0, result.output
    assert len(node.state()["writes"]) == writes
    assert "has started" in result.output


def test_started_install_with_an_unbooted_node_fails_and_resets_nothing(tmp_path, stubs):
    first, second = stubs(), stubs()
    install = _install_dir(tmp_path)
    assert _run(tmp_path, install, [first]).returncode == 0
    (install / ".btb-install-started.json").write_text("{}\n")
    (install / ".btb-agent-iso.json").write_text('{"inputs": {"a": "2"}}\n')
    result = _run(tmp_path, install, [first, second])
    assert result.returncode != 0, result.output
    assert "master-0, master-1 were not booted from this ISO" in result.output
    assert _resets(first) == ["ForceRestart"]
    assert second.state()["writes"] == []
    forced = _run(tmp_path, install, [first, second], extra={"ocp_cluster_install_force": True})
    assert forced.returncode == 0, forced.output
    assert _resets(first) == ["ForceRestart", "ForceRestart"]


def test_eject_without_an_iso_url_ejects_nothing(tmp_path, stubs):
    node = stubs(image="http://192.0.2.99/firmware.iso")
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_action": "eject",
                                                    "ocp_cluster_node_boot_iso_url": ""})
    assert result.returncode != 0
    assert "ocp_cluster_node_boot_iso_url" in result.output
    assert node.state()["cd"]["Inserted"] is True
    assert node.state()["writes"] == []


def test_eject_with_empty_credentials_fails_before_any_call(tmp_path, stubs):
    node = stubs(image=ISO_URL)
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_action": "eject",
                                                    "ocp_cluster_node_boot_bmc_password": ""})
    assert result.returncode != 0
    assert "shared iLO account" in result.output
    assert node.state()["writes"] == []


def test_duplicate_names_and_empty_bmc_address_are_refused(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    for nodes in ([{"name": "master-0", "bmc_address": f"127.0.0.1:{node.port}"},
                   {"name": "master-0", "bmc_address": f"127.0.0.1:{node.port}"}],
                  [{"name": "master-0", "bmc_address": " "}]):
        result = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_nodes": nodes})
        assert result.returncode != 0
        assert "unique name" in result.output
        assert node.state()["writes"] == []
        _assert_no_creds(result.output)


def test_ca_path_verifies_the_ilo_certificate(tmp_path, stubs):
    node = stubs()
    install = _install_dir(tmp_path)
    untrusted = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_validate_certs": True})
    assert untrusted.returncode != 0
    assert "ocp_cluster_node_boot_ca_path" in untrusted.output
    _assert_no_creds(untrusted.output)
    trusted = _run(tmp_path, install, [node], extra={"ocp_cluster_node_boot_validate_certs": True,
                                                     "ocp_cluster_node_boot_ca_path": node.cert_path})
    assert trusted.returncode == 0, trusted.output
    assert _resets(node) == ["ForceRestart"]


def test_system_and_manager_are_discovered(tmp_path, stubs):
    node = stubs(member_id="XYZ1")
    install = _install_dir(tmp_path)
    result = _run(tmp_path, install, [node])
    assert result.returncode == 0, result.output
    assert _resets(node) == ["ForceRestart"]
    assert all("/XYZ1" in w["path"] for w in node.state()["writes"])
