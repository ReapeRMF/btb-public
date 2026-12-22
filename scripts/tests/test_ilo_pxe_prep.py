"""ilo_pxe_prep against a local Redfish stub. Addresses in fixtures are examples."""

from __future__ import annotations

import importlib.util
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
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ilo_pxe_prep"
PLAYBOOK = ROOT / "collections" / "edge_host" / "playbooks" / "ilo_pxe_prep.yml"
ROLE = ROOT / "collections" / "edge_host" / "roles" / "ilo_pxe_prep"
USERNAME = "not-a-real-ilo-user"
PASSWORD = "not-a-real-ilo-password"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ilo_redfish_stub import RedfishStub  # noqa: E402


def _filters():
    path = ROLE / "filter_plugins" / "ilo_pxe_prep.py"
    spec = importlib.util.spec_from_file_location("ilo_pxe_prep_filters", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _playbook_bin():
    found = shutil.which("ansible-playbook")
    if found:
        return found
    return str(Path.home() / ".local" / "bin" / "ansible-playbook")


def _collections_path():
    for key in ("ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_COLLECTIONS_PATHS"):
        value = os.environ.get(key)
        if value:
            return value
    home = Path.home() / ".ansible" / "collections"
    if (home / "ansible_collections" / "community" / "general" / "MANIFEST.json").is_file():
        return str(home)
    return ""


def _run(
    tmp_path,
    server,
    host,
    extra=None,
    check=False,
    tags=None,
    env_update=None,
    cwd=None,
    playbook=None,
    roles_path=None,
    ansible_config=None,
):
    inventory = tmp_path / f"{host}.ini.yml"
    inventory.write_text(
        textwrap.dedent(
            f"""
            ilo_pxe_prep:
              hosts:
                {host}:
                  ilo_host: 127.0.0.1:{server.port}
                  ansible_connection: local
            """
        ).lstrip(),
        encoding="utf-8",
    )
    values = {
        "ilo_pxe_prep_username": USERNAME,
        "ilo_pxe_prep_password": PASSWORD,
        "ilo_pxe_prep_snapshot_dir": str(tmp_path / "snapshots"),
        # The stub certificate is self-signed. Production default is true.
        "ilo_pxe_prep_validate_certs": False,
    }
    if extra:
        values.update(extra)
    extra_file = tmp_path / f"{host}-extra.yml"
    extra_file.write_text(yaml.safe_dump(values), encoding="utf-8")
    command = [
        _playbook_bin(),
        "-i",
        str(inventory),
        str(playbook or PLAYBOOK),
        "-e",
        f"@{extra_file}",
    ]
    if check:
        command.append("--check")
    if tags:
        command.extend(["--tags", tags])
    env = os.environ.copy()
    if roles_path is None:
        env["ANSIBLE_ROLES_PATH"] = str(ROOT / "collections" / "edge_host" / "roles")
    elif roles_path:
        env["ANSIBLE_ROLES_PATH"] = roles_path
    else:
        env.pop("ANSIBLE_ROLES_PATH", None)
    env["ANSIBLE_CONFIG"] = str(ansible_config or (ROOT / "ansible.cfg"))
    collections = _collections_path()
    if collections and "ANSIBLE_COLLECTIONS_PATH" not in env:
        env["ANSIBLE_COLLECTIONS_PATH"] = collections
    env["ANSIBLE_PYTHON_INTERPRETER"] = sys.executable
    env["ANSIBLE_HOST_KEY_CHECKING"] = "False"
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["ANSIBLE_DEPRECATION_WARNINGS"] = "False"
    if env_update:
        env.update(env_update)
    result = subprocess.run(
        command,
        cwd=str(cwd or ROOT),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    result.output = result.stdout + result.stderr
    return result


def _changed(output):
    matches = re.findall(r"changed=(\d+)", output)
    assert matches, output
    return int(matches[-1])


def _assert_no_creds(output):
    assert USERNAME not in output
    assert PASSWORD not in output


def _writes(state, method, suffix):
    return [
        item
        for item in state["writes"]
        if item["method"] == method and item["path"].rstrip("/").endswith(suffix)
    ]


@pytest.fixture
def servers():
    running = []

    def start(name, fixture=None, refuse_reset=False):
        payload = fixture if fixture is not None else _fixture(name)
        server = RedfishStub(payload, USERNAME, PASSWORD, refuse_reset=refuse_reset)
        server.start()
        running.append(server)
        return server

    yield start
    for server in running:
        server.stop()


def test_fixtures_use_example_addresses_and_serials():
    seen = set()
    for name in ("gen10.json", "gen11.json", "gen9.json", "gen10_compliant.json"):
        payload = _fixture(name)
        assert payload["example_bmc"].startswith("192.0.2.")
        assert payload["serial"].startswith("EXAMPLE-")
        seen.add(payload["example_bmc"])
    assert {"192.0.2.10", "192.0.2.11", "192.0.2.12"} <= seen


def test_gen11_legacy_and_unknown_generation_fail_in_the_filter():
    filters = _filters()
    current = {
        "model": "ProLiant DL380 Gen11",
        "manager_model": "iLO 6",
        "firmware_version": "iLO 6 v1.58",
        "bios": {},
        "secure_boot_enable": True,
        "persistent_boot_config_order": ["NIC.LOM.1.1.IPv4"],
        "boot_sources": [],
        "standard_boot_entries": [],
    }
    with pytest.raises(filters.AnsibleFilterError, match="Gen11 has no legacy BIOS"):
        filters.ilo_pxe_prep_plan(
            current,
            "apply",
            "legacy",
            {"Gen10": {"boot_mode": "uefi"}, "Gen11": {"boot_mode": "uefi"}},
            {"location": "lom", "instance": 1, "port": 1},
        )
    current["model"] = "ProLiant DL380 Gen9"
    with pytest.raises(filters.AnsibleFilterError, match="Gen10 or Gen11"):
        filters.ilo_pxe_prep_plan(
            current,
            "apply",
            "",
            {"Gen10": {"boot_mode": "uefi"}, "Gen11": {"boot_mode": "uefi"}},
            {"location": "lom", "instance": 1, "port": 1},
        )


def test_gen10_uefi_default_applies_once(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(tmp_path, server, "dl380-gen10-example")
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    state = server.snapshot_state()
    assert state["bios"]["BootMode"] == "Uefi"
    assert state["bios"]["NicBoot1"] == "NetworkBoot"
    assert state["bios"]["NicBoot2"] == "Disabled"
    assert state["bios"]["PrebootNetworkEnvPolicy"] == "IPv4"
    assert state["bios"]["PreBootNetwork"] == "EmbNicPort1"
    assert state["secure_boot_enable"] is False
    assert state["persistent_boot_config_order"][0] == "NIC.LOM.1.1.IPv4"
    ipv4 = next(item for item in state["boot_options"] if item["DisplayName"] == "NIC.LOM.1.1.IPv4")
    assert state["standard_boot_order"][0] == ipv4["BootOptionReference"]
    assert state["reset_count"] == 1
    assert len(_writes(state, "POST", "/Actions/ComputerSystem.Reset")) == 1
    overrides = [
        item
        for item in _writes(state, "PATCH", "/Systems/1")
        if "BootSourceOverrideTarget" in json.dumps(item["body"])
    ]
    assert len(overrides) == 1
    assert overrides[0]["body"]["Boot"]["BootSourceOverrideEnabled"] == "Once"
    assert overrides[0]["body"]["Boot"]["BootSourceOverrideTarget"] == "Pxe"
    assert overrides[0]["body"]["Boot"]["BootSourceOverrideMode"] == "UEFI"
    assert state["boot_override"]["BootSourceOverrideEnabled"] == "Disabled"
    snapshot = json.loads((tmp_path / "snapshots" / "dl380-gen10-example.json").read_text(encoding="utf-8"))
    assert snapshot["boot_mode"] == "LegacyBios"
    assert snapshot["secure_boot_enable"] is True
    assert snapshot["nic_boot"]["NicBoot1"] == "Disabled"
    assert snapshot["pxe_policy"] == "Auto"
    assert snapshot["persistent_boot_config_order"][0] == "HD.Emb.1.1"
    assert PASSWORD not in json.dumps(snapshot)
    assert USERNAME not in json.dumps(snapshot)
    mode = (tmp_path / "snapshots" / "dl380-gen10-example.json").stat().st_mode & 0o777
    assert mode == 0o600
    assert (tmp_path / "snapshots").stat().st_mode & 0o777 == 0o700


def test_gen10_legacy_override(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={"ilo_pxe_prep_boot_mode": "legacy"},
    )
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    state = server.snapshot_state()
    assert state["bios"]["BootMode"] == "LegacyBios"
    assert state["persistent_boot_config_order"][0] == "NIC.LOM.1.1"
    assert state["bios"]["PrebootNetworkEnvPolicy"] == "IPv4"
    assert state["secure_boot_enable"] is False
    assert state["reset_count"] == 1
    overrides = [
        item
        for item in _writes(state, "PATCH", "/Systems/1")
        if "BootSourceOverrideMode" in json.dumps(item["body"])
    ]
    assert overrides[0]["body"]["Boot"]["BootSourceOverrideMode"] == "Legacy"


def test_gen11_uefi_and_legacy_refusal(tmp_path, servers):
    server = servers("gen11.json")
    ok = _run(tmp_path, server, "dl380-gen11-example")
    assert ok.returncode == 0, ok.output
    _assert_no_creds(ok.output)
    state = server.snapshot_state()
    assert "BootMode" not in state["bios"]
    assert state["bios"]["NicBoot1"] == "NetworkBoot"
    assert state["secure_boot_enable"] is False
    assert state["persistent_boot_config_order"][0] == "NIC.LOM.1.1.IPv4"
    assert state["reset_count"] == 1

    legacy_dir = tmp_path / "legacy"
    legacy_dir.mkdir()
    refused = servers("gen11.json")
    bad = _run(
        legacy_dir,
        refused,
        "dl380-gen11-example",
        extra={"ilo_pxe_prep_boot_mode": "legacy"},
    )
    assert bad.returncode != 0, bad.output
    assert "Gen11 has no legacy BIOS" in bad.output
    _assert_no_creds(bad.output)
    assert refused.snapshot_state()["writes"] == []
    assert refused.snapshot_state()["reset_count"] == 0


def test_unknown_generation_fails_before_writes(tmp_path, servers):
    server = servers("gen9.json")
    result = _run(tmp_path, server, "dl380-gen9-example")
    assert result.returncode != 0, result.output
    assert "Gen10 or Gen11" in result.output
    _assert_no_creds(result.output)
    assert server.snapshot_state()["writes"] == []


def test_compliant_host_does_not_patch_or_reboot(tmp_path, servers):
    server = servers("gen10_compliant.json")
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir(mode=0o700)
    snapshot = snapshot_dir / "dl380-gen10-example.json"
    snapshot.write_text('{"kept": true}\n', encoding="utf-8")
    snapshot.chmod(0o600)
    result = _run(tmp_path, server, "dl380-gen10-example")
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    assert "ilo_pxe_prep: no change" in result.output
    assert "not overwritten" in result.output
    assert _changed(result.output) == 0
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 0
    assert snapshot.read_text(encoding="utf-8") == '{"kept": true}\n'


def test_check_mode_does_not_write(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(tmp_path, server, "dl380-gen10-example", check=True)
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    assert "ilo_pxe_prep would change:" in result.output
    assert "BootMode=Uefi" in result.output
    assert "one_time_pxe_boot" in result.output
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 0
    assert server.snapshot_state()["bios"]["BootMode"] == "LegacyBios"
    assert not (tmp_path / "snapshots" / "dl380-gen10-example.json").exists()


def test_apply_refuses_when_the_snapshot_cannot_be_written(tmp_path, servers):
    server = servers("gen10.json")
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("file", encoding="utf-8")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={"ilo_pxe_prep_snapshot_dir": str(blocked / "snapshots")},
    )
    assert result.returncode != 0, result.output
    _assert_no_creds(result.output)
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 0


def test_apply_restore_round_trip_keeps_the_first_snapshot(tmp_path, servers):
    server = servers("gen10.json")
    host = "dl380-gen10-example"
    first = _run(tmp_path, server, host)
    assert first.returncode == 0, first.output
    _assert_no_creds(first.output)
    path = tmp_path / "snapshots" / f"{host}.json"
    original = json.loads(path.read_text(encoding="utf-8"))
    snapshot_bytes = path.read_bytes()
    assert original["boot_mode"] == "LegacyBios"
    assert original["serial"] == "EXAMPLE-GEN10-0001"

    server.clear_writes()
    second = _run(tmp_path, server, host)
    assert second.returncode == 0, second.output
    _assert_no_creds(second.output)
    assert "not overwritten" in second.output
    assert path.read_bytes() == snapshot_bytes
    assert _changed(second.output) == 0
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 1

    server.clear_writes()
    restored = _run(
        tmp_path,
        server,
        host,
        extra={"ilo_pxe_prep_action": "restore"},
        tags="restore",
    )
    assert restored.returncode == 0, restored.output
    _assert_no_creds(restored.output)
    state = server.snapshot_state()
    assert state["bios"]["BootMode"] == original["boot_mode"]
    assert state["bios"]["NicBoot1"] == original["nic_boot"]["NicBoot1"]
    assert state["bios"]["NicBoot2"] == original["nic_boot"]["NicBoot2"]
    assert state["bios"]["Slot1NicBoot1"] == original["nic_boot"]["Slot1NicBoot1"]
    assert state["bios"]["PrebootNetworkEnvPolicy"] == original["pxe_policy"]
    assert state["bios"]["PreBootNetwork"] == original["preboot_network"]
    assert state["secure_boot_enable"] is original["secure_boot_enable"]
    assert state["persistent_boot_config_order"] == original["persistent_boot_config_order"]
    assert state["standard_boot_order"] == original["standard_boot_order"]
    assert state["boot_override"]["BootSourceOverrideEnabled"] == "Disabled"
    assert state["boot_override"]["BootSourceOverrideTarget"] == "None"
    assert state["reset_count"] == 2
    assert len(_writes(state, "POST", "/Actions/ComputerSystem.Reset")) == 1

    server.clear_writes()
    again = _run(
        tmp_path,
        server,
        host,
        extra={"ilo_pxe_prep_action": "restore"},
        tags="restore",
    )
    assert again.returncode == 0, again.output
    _assert_no_creds(again.output)
    assert "ilo_pxe_prep: no change" in again.output
    assert _changed(again.output) == 0
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 2


def test_restore_without_a_snapshot_fails(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={"ilo_pxe_prep_action": "restore"},
        tags="restore",
    )
    assert result.returncode != 0, result.output
    assert "No iLO snapshot exists" in result.output
    _assert_no_creds(result.output)
    assert server.snapshot_state()["writes"] == []


def test_restore_clears_a_one_time_override_without_reboot(tmp_path, servers):
    fixture = _fixture("gen10_compliant.json")
    fixture["boot_override"]["BootSourceOverrideEnabled"] = "Once"
    fixture["boot_override"]["BootSourceOverrideTarget"] = "Pxe"
    server = servers("override", fixture=fixture)
    host = "dl380-gen10-example"
    filters = _filters()
    current = {
        "model": fixture["model"],
        "serial": fixture["serial"],
        "manager_model": fixture["manager_model"],
        "firmware_version": fixture["firmware_version"],
        "bios": fixture["bios"],
        "secure_boot_enable": fixture["secure_boot_enable"],
        "persistent_boot_config_order": fixture["persistent_boot_config_order"],
        "boot_sources": fixture["boot_sources"],
        "standard_boot_entries": [],
        "boot_override_enabled": "Disabled",
        "boot_override_target": "None",
        "boot_override_mode": "UEFI",
    }
    document = filters.ilo_pxe_prep_snapshot(current, "192.0.2.10", host, "2026-12-03T00:00:00Z")
    by_name = {
        source["StructuredBootString"]: f"Boot{index:04d}"
        for index, source in enumerate(fixture["boot_sources"])
    }
    document["standard_boot_order"] = [by_name[name] for name in fixture["persistent_boot_config_order"]]
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir(mode=0o700)
    (snapshot_dir / f"{host}.json").write_text(json.dumps(document), encoding="utf-8")
    result = _run(
        tmp_path,
        server,
        host,
        extra={"ilo_pxe_prep_action": "restore"},
        tags="restore",
    )
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    state = server.snapshot_state()
    assert state["reset_count"] == 0
    assert state["boot_override"]["BootSourceOverrideEnabled"] == "Disabled"
    assert state["boot_override"]["BootSourceOverrideTarget"] == "None"
    assert state["bios"]["BootMode"] == "Uefi"
    clears = [
        item
        for item in _writes(state, "PATCH", "/Systems/1")
        if item["body"].get("Boot", {}).get("BootSourceOverrideEnabled") == "Disabled"
    ]
    assert len(clears) == 1
    server.clear_writes()
    again = _run(
        tmp_path,
        server,
        host,
        extra={"ilo_pxe_prep_action": "restore"},
        tags="restore",
    )
    assert again.returncode == 0, again.output
    assert _changed(again.output) == 0
    assert server.snapshot_state()["writes"] == []


def test_default_certificate_check_fails_closed(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={"ilo_pxe_prep_validate_certs": True},
    )
    assert result.returncode != 0, result.output
    assert "ilo_pxe_prep_validate_certs" in result.output
    assert "fails closed" in result.output or "stops" in result.output
    _assert_no_creds(result.output)
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 0


def test_restore_rewrites_pending_when_the_reboot_was_refused(tmp_path, servers):
    server = servers("gen10.json", refuse_reset=True)
    host = "dl380-gen10-example"
    failed = _run(tmp_path, server, host)
    assert failed.returncode != 0, failed.output
    _assert_no_creds(failed.output)
    mid = server.snapshot_state()
    assert mid["reset_count"] == 0
    assert mid["bios"]["BootMode"] == "LegacyBios"
    assert mid["pending_bios"]["BootMode"] == "Uefi"
    assert mid["pending_secure"] is False
    assert mid["pending_order"][0] == "NIC.LOM.1.1.IPv4"
    snapshot = json.loads((tmp_path / "snapshots" / f"{host}.json").read_text(encoding="utf-8"))
    restored = _run(
        tmp_path,
        server,
        host,
        extra={"ilo_pxe_prep_action": "restore"},
        tags="restore",
    )
    assert restored.returncode == 0, restored.output
    _assert_no_creds(restored.output)
    state = server.snapshot_state()
    assert state["reset_count"] == 0
    assert state["pending_bios"]["BootMode"] == snapshot["boot_mode"]
    assert state["pending_bios"]["NicBoot1"] == snapshot["nic_boot"]["NicBoot1"]
    assert state["pending_bios"]["PrebootNetworkEnvPolicy"] == snapshot["pxe_policy"]
    assert state["pending_bios"]["PreBootNetwork"] == snapshot["preboot_network"]
    assert state["pending_secure"] is snapshot["secure_boot_enable"]
    assert state["pending_order"] == snapshot["persistent_boot_config_order"]
    assert state["bios"]["BootMode"] == "LegacyBios"


def test_power_off_uses_power_on_instead_of_reset(tmp_path, servers):
    fixture = _fixture("gen10.json")
    fixture["power_state"] = "Off"
    server = servers("off", fixture=fixture)
    result = _run(tmp_path, server, "dl380-gen10-example")
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    state = server.snapshot_state()
    assert state["reset_count"] == 1
    resets = _writes(state, "POST", "/Actions/ComputerSystem.Reset")
    assert len(resets) == 1
    assert resets[0]["body"]["ResetType"] == "On"
    assert "power_on" in result.output
    assert state["bios"]["BootMode"] == "Uefi"


def test_staged_layout_includes_the_role(tmp_path, servers):
    dest = tmp_path / "oem"
    dest.mkdir()
    staged = subprocess.run(
        ["bash", str(ROOT / "scripts" / "stage-drive-payload.sh"), str(ROOT), str(dest)],
        check=False,
        text=True,
        capture_output=True,
    )
    assert staged.returncode == 0, staged.stdout + staged.stderr
    staged_role = dest / "ansible" / "roles" / "ilo_pxe_prep"
    staged_play = dest / "ansible" / "playbooks" / "ilo_pxe_prep.yml"
    assert (staged_role / "tasks" / "main.yml").is_file()
    assert (staged_role / "meta" / "argument_specs.yml").is_file()
    assert (staged_role / "defaults" / "main.yml").is_file()
    assert (staged_role / "filter_plugins" / "ilo_pxe_prep.py").is_file()
    assert staged_play.is_file()
    example = (staged_role / "examples" / "hosts.yml").read_text(encoding="utf-8")
    assert "192.0.2.10" in example
    assert "192.0.2.11" in example
    defaults = (staged_role / "defaults" / "main.yml").read_text(encoding="utf-8")
    assert "ilo_pxe_prep_validate_certs: true" in defaults
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        cwd=dest / "ansible",
        playbook=staged_play,
        roles_path="",
        ansible_config=dest / "ansible" / "ansible.cfg",
        env_update={"ANSIBLE_COLLECTIONS_PATH": _collections_path()},
    )
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    state = server.snapshot_state()
    assert state["reset_count"] == 1
    assert state["bios"]["BootMode"] == "Uefi"


def test_restore_tag_without_the_action_fails(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(tmp_path, server, "dl380-gen10-example", tags="restore")
    assert result.returncode != 0, result.output
    assert "ilo_pxe_prep_action=restore" in result.output
    assert server.snapshot_state()["writes"] == []

def test_ca_path_is_used_for_the_preflight_and_uri_calls(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={
            "ilo_pxe_prep_validate_certs": True,
            "ilo_pxe_prep_ca_path": server.cert_path,
        },
    )
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    state = server.snapshot_state()
    assert _writes(state, "PATCH", "/Bios/Settings")
    assert _writes(state, "PATCH", "/SecureBoot")
    assert state["reset_count"] == 1


def test_wrong_ca_path_fails_the_preflight(tmp_path, servers):
    server = servers("gen10.json")
    other = tmp_path / "other-ca.pem"
    key = tmp_path / "other-key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-keyout",
            str(key),
            "-out",
            str(other),
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/CN=other-ca",
        ],
        check=True,
        capture_output=True,
    )
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={
            "ilo_pxe_prep_validate_certs": True,
            "ilo_pxe_prep_ca_path": str(other),
        },
    )
    assert result.returncode != 0, result.output
    assert "ilo_pxe_prep_ca_path" in result.output
    _assert_no_creds(result.output)
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 0


def _write_stub_general_collection(root, version):
    collection = root / "ansible_collections" / "community" / "general"
    collection.mkdir(parents=True)
    (collection / "__init__.py").write_text("", encoding="utf-8")
    (root / "ansible_collections" / "community" / "__init__.py").write_text("", encoding="utf-8")
    (root / "ansible_collections" / "__init__.py").write_text("", encoding="utf-8")
    manifest = {
        "collection_info": {
            "namespace": "community",
            "name": "general",
            "version": version,
            "readme": "README.md",
            "authors": ["test"],
        },
        "file_manifest_file": {
            "name": "FILES.json",
            "ftype": "file",
            "chksum_type": "sha256",
            "chksum_sha256": "0" * 64,
            "format": 1,
        },
        "format": 1,
    }
    (collection / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    return collection


def test_version_assert_fails_when_community_general_is_old(tmp_path, servers):
    collections = tmp_path / "old-collections"
    _write_stub_general_collection(collections, "7.4.0")
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        env_update={"ANSIBLE_COLLECTIONS_PATH": str(collections)},
    )
    assert result.returncode != 0, result.output
    assert "7.5.0" in result.output
    assert "7.4.0" in result.output
    assert "SetSecureBoot" in result.output or "boot_override_mode" in result.output
    assert "for SetSecureBoot." not in result.output
    _assert_no_creds(result.output)
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 0


def test_mixed_case_nic_location_is_accepted(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={"ilo_pxe_prep_nic": {"location": "LOM", "instance": 1, "port": 1}},
    )
    assert result.returncode == 0, result.output
    _assert_no_creds(result.output)
    state = server.snapshot_state()
    assert state["reset_count"] == 1
    assert state["bios"]["BootMode"] == "Uefi"
    assert state["bios"]["NicBoot1"] == "NetworkBoot"
    assert state["persistent_boot_config_order"][0] == "NIC.LOM.1.1.IPv4"


def test_invalid_boot_mode_fails_with_a_readable_message(tmp_path, servers):
    server = servers("gen10.json")
    result = _run(
        tmp_path,
        server,
        "dl380-gen10-example",
        extra={"ilo_pxe_prep_boot_mode": "bios"},
    )
    assert result.returncode != 0, result.output
    assert "must be one of: , uefi, legacy" not in result.output
    assert "empty" in result.output
    assert "uefi" in result.output
    assert "legacy" in result.output
    assert "bios" in result.output
    _assert_no_creds(result.output)
    assert server.snapshot_state()["writes"] == []
    assert server.snapshot_state()["reset_count"] == 0
