"""P2 site carve-out: cluster.yml overlay, placeholder defaults, and asserts."""

from __future__ import annotations

import ipaddress
import json
import re
import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
EDGE_HOST = ROOT / "collections" / "edge_host"
EDGE_ROLES = EDGE_HOST / "roles"

MAC_RE = re.compile(r"(?i)(?<![0-9a-f:])(?:[0-9a-f]{2}:){5}[0-9a-f]{2}(?![0-9a-f:])")
IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
# Documentation-only MAC prefixes: QEMU/KVM OUI and the locally administered 02:00:00.
EXAMPLE_MAC_PREFIXES = ("52:54:00:", "02:00:00:")
# RFC 5737 documentation networks, loopback, the unspecified address, and
# the default podman bridge range (a container default, not a site network).
EXAMPLE_IP_NETS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "192.0.2.0/24",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "127.0.0.0/8",
        "0.0.0.0/32",
        "10.88.0.0/16",
    )
)


def _assert_only_example_macs_and_ips(path: Path) -> None:
    """Structural check: no real hardware or site address, without naming any."""
    text = path.read_text(encoding="utf-8")
    for mac in MAC_RE.findall(text):
        assert mac.lower().startswith(EXAMPLE_MAC_PREFIXES), f"{path}: non-example MAC address"
    for ip in IPV4_RE.findall(text):
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        assert any(addr in net for net in EXAMPLE_IP_NETS), f"{path}: non-example IPv4 address"


def _ansible_env() -> dict[str, str]:
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(EDGE_ROLES)
    env["ANSIBLE_COLLECTIONS_PATH"] = str(ROOT / "collections")
    env["ANSIBLE_STDOUT_CALLBACK"] = "default"
    return env


def _run_play(tmp: Path, tasks: list[dict], extra: dict | None = None) -> subprocess.CompletedProcess[str]:
    tmp.mkdir(parents=True, exist_ok=True)
    hosts = tmp / "hosts"
    hosts.write_text("localhost ansible_connection=local\n", encoding="utf-8")
    play = tmp / "play.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "P2 assert test",
                    "hosts": "localhost",
                    "gather_facts": False,
                    "tasks": tasks,
                }
            ]
        ),
        encoding="utf-8",
    )
    cmd = ["ansible-playbook", "-i", str(hosts), str(play)]
    if extra:
        extra_file = tmp / "extra.json"
        extra_file.write_text(json.dumps(extra), encoding="utf-8")
        cmd.extend(["-e", f"@{extra_file}"])
    return subprocess.run(cmd, cwd=tmp, env=_ansible_env(), text=True, capture_output=True, check=False)


def _assert_tasks_only(role: str) -> list[dict]:
    """Return the deprecated-names, placeholder set_fact, and assert tasks from a role's tasks/main.yaml."""
    tasks = yaml.safe_load((EDGE_ROLES / role / "tasks" / "main.yaml").read_text(encoding="utf-8"))
    out = [
        {
            "ansible.builtin.include_role": {
                "name": role,
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            }
        }
    ]
    for task in tasks:
        if isinstance(task, dict) and (
            "ansible.builtin.assert" in task or "ansible.builtin.set_fact" in task
        ):
            out.append(task)
    assert len(out) > 1, f"No assert tasks found in {role}/tasks/main.yaml"
    return out


def test_edge_vars_has_no_site_hardware_or_real_ips() -> None:
    edge_vars_text = (EDGE_HOST / "group_vars" / "all" / "edge_vars.yaml").read_text(encoding="utf-8")
    _assert_only_example_macs_and_ips(EDGE_HOST / "group_vars" / "all" / "edge_vars.yaml")
    edge_vars = yaml.safe_load(edge_vars_text)
    assert "boot_drive_device" not in edge_vars
    assert "connections" not in edge_vars
    assert edge_vars["ocp_cluster"]["nodes"] == "{{ site_cluster.nodes }}"
    assert edge_vars["services"]["dhcp"]["subnets"][0]["hosts"] == "{{ site_dhcp_hosts }}"

    example_cluster = ROOT / "site-example" / "edge" / "group_vars" / "all" / "cluster.yml"
    baked_cluster = EDGE_HOST / "group_vars" / "all" / "cluster.yml"
    assert example_cluster.read_bytes() == baked_cluster.read_bytes()
    cluster_data = yaml.safe_load(example_cluster.read_text(encoding="utf-8"))
    _assert_only_example_macs_and_ips(example_cluster)
    _assert_only_example_macs_and_ips(ROOT / "site-example" / "vault" / "edge-secrets.yml.example")
    assert cluster_data["btb_site_example_marker"] is True
    for node in cluster_data["site_cluster"]["nodes"]:
        assert node["nic_mac"].startswith("52:54:00:00:01:")


def test_role_defaults_have_no_real_creds_or_site_hardware() -> None:
    for rel in (
        "ocp_cluster_pre_install/defaults/main.yaml",
        "ocp_imageset_central/defaults/main.yaml",
        "ocp_imageset_edge/defaults/main.yaml",
    ):
        text = (EDGE_ROLES / rel).read_text(encoding="utf-8")
        assert "REPLACE_WITH_BASE64_BASIC_AUTH" in text, rel
        _assert_only_example_macs_and_ips(EDGE_ROLES / rel)
    pre_text = (EDGE_ROLES / "ocp_cluster_pre_install/defaults/main.yaml").read_text(encoding="utf-8")
    assert "default('192.0.2')" in pre_text
    assert "52:54:00:00:01:01" in pre_text


def test_vault_example_exists_and_has_placeholders_only() -> None:
    vault_ex = ROOT / "site-example" / "vault" / "edge-secrets.yml.example"
    assert vault_ex.is_file()
    data = yaml.safe_load(vault_ex.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and data
    for key, val in data.items():
        assert isinstance(val, str) and "REPLACE_" in val, (key, val)


def test_edge_inventory_resolves_carved_vars_from_baked_cluster(tmp_path: Path) -> None:
    out = tmp_path / "resolved.json"
    play = tmp_path / "inspect.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Resolve carved edge vars",
                    "hosts": "edge_mirror_registry",
                    "gather_facts": False,
                    "connection": "local",
                    "tasks": [
                        {
                            "ansible.builtin.copy": {
                                "dest": str(out),
                                "content": (
                                    "{{ {'boot_drive_device': boot_drive_device, "
                                    "'connections': connections, "
                                    "'api_ip': ocp_cluster.api_ip, "
                                    "'apps_ip': ocp_cluster.apps_ip, "
                                    "'nodes': ocp_cluster.nodes, "
                                    "'dhcp_hosts': services.dhcp.subnets[0].hosts} | to_json }}"
                                ),
                            }
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    res = subprocess.run(
        ["ansible-playbook", "-i", str(EDGE_HOST / "hosts.yml"), str(play)],
        cwd=EDGE_HOST,
        env=_ansible_env(),
        text=True,
        capture_output=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["boot_drive_device"] == "nvme0n1"
    assert len(data["connections"]) == 2
    assert str(data["api_ip"]) == "221"
    assert str(data["apps_ip"]) == "222"
    assert len(data["nodes"]) == 3
    assert data["nodes"][0]["nic_mac"] == "52:54:00:00:01:01"
    assert len(data["dhcp_hosts"]) == 3
    assert data["dhcp_hosts"][0]["ipv4_ip"] == "192.0.2.249"


def test_pre_install_asserts_refuse_placeholders_and_accept_real_values(tmp_path: Path) -> None:
    tasks = _assert_tasks_only("ocp_cluster_pre_install")
    good = {
        "ocp_cluster_pre_install_pull_secret_contents": '{"auths":{"edge.test":{"auth":"dXNlcjpwYXNz"}}}',
        "ocp_cluster_pre_install_site_network_address": "198.51.100",
        "ocp_cluster_pre_install_ocp_nodes": [
            {"name": "control1", "nic_mac": "02:00:00:00:00:01", "nic_ip": "198.51.100.249"}
        ],
    }

    # Defaults alone must fail loudly.
    assert _run_play(tmp_path / "defaults", tasks).returncode != 0

    # REPLACE_ME pull secret must fail.
    bad_ps = {**good, "ocp_cluster_pre_install_pull_secret_contents": '{"auths":{"edge.test":{"auth":"REPLACE_ME"}}}'}
    assert _run_play(tmp_path / "bad_ps", tasks, bad_ps).returncode != 0

    # Example 192.0.2 network must fail.
    bad_net = {**good, "ocp_cluster_pre_install_site_network_address": "192.0.2"}
    assert _run_play(tmp_path / "bad_net", tasks, bad_net).returncode != 0

    # Example 52:54:00:00:01:* MAC must fail.
    bad_mac = {
        **good,
        "ocp_cluster_pre_install_ocp_nodes": [
            {"name": "control1", "nic_mac": "52:54:00:00:01:01", "nic_ip": "198.51.100.249"}
        ],
    }
    assert _run_play(tmp_path / "bad_mac", tasks, bad_mac).returncode != 0

    # vSphere platform with REPLACE_ME password must fail.
    bad_vs = {**good, "ocp_cluster_pre_install_platform": "vsphere", "ocp_cluster_pre_install_vsphere_password": "REPLACE_ME"}
    assert _run_play(tmp_path / "bad_vs", tasks, bad_vs).returncode != 0

    # Real non-placeholder values must pass (baremetal and vsphere).
    ok_bm = _run_play(tmp_path / "ok_bm", tasks, good)
    assert ok_bm.returncode == 0, ok_bm.stdout + ok_bm.stderr

    ok_vs = _run_play(
        tmp_path / "ok_vs",
        tasks,
        {**good, "ocp_cluster_pre_install_platform": "vsphere", "ocp_cluster_pre_install_vsphere_password": "real-pass"},
    )
    assert ok_vs.returncode == 0, ok_vs.stdout + ok_vs.stderr


def test_imageset_central_and_edge_asserts_refuse_placeholders(tmp_path: Path) -> None:
    cent_tasks = _assert_tasks_only("ocp_imageset_central")
    assert _run_play(tmp_path / "cent_def", cent_tasks).returncode != 0
    assert _run_play(
        tmp_path / "cent_me", cent_tasks, {"ocp_imageset_central_quay_mirror_push_secret": "REPLACE_ME"}
    ).returncode != 0
    cent_ok = _run_play(
        tmp_path / "cent_ok", cent_tasks, {"ocp_imageset_central_quay_mirror_push_secret": "dXNlcjpwYXNz"}
    )
    assert cent_ok.returncode == 0, cent_ok.stdout + cent_ok.stderr

    edge_tasks = _assert_tasks_only("ocp_imageset_edge")
    assert _run_play(tmp_path / "edge_def", edge_tasks).returncode != 0
    assert _run_play(
        tmp_path / "edge_me_push",
        edge_tasks,
        {
            "ocp_imageset_edge_quay_mirror_push_secret": "REPLACE_ME",
            "ocp_imageset_edge_quay_mirror_pull_secret": "dXNlcjpwYXNz",
        },
    ).returncode != 0
    assert _run_play(
        tmp_path / "edge_me_pull",
        edge_tasks,
        {
            "ocp_imageset_edge_quay_mirror_push_secret": "dXNlcjpwYXNz",
            "ocp_imageset_edge_quay_mirror_pull_secret": "REPLACE_ME",
        },
    ).returncode != 0
    edge_ok = _run_play(
        tmp_path / "edge_ok",
        edge_tasks,
        {
            "ocp_imageset_edge_quay_mirror_push_secret": "dXNlcjpwYXNz",
            "ocp_imageset_edge_quay_mirror_pull_secret": "dXNlcjpwYXNz",
        },
    )
    assert edge_ok.returncode == 0, edge_ok.stdout + edge_ok.stderr


# --- rev50 review fixes -----------------------------------------------------

STAGE = ROOT / "scripts" / "stage-drive-payload.sh"
REPO_IGNORE = __import__("shutil").ignore_patterns(
    ".git", "cache", "artifacts", "reference", "__pycache__"
)


def _repo_copy(tmp_path: Path) -> Path:
    import shutil

    repo = tmp_path / "repo"
    shutil.copytree(ROOT, repo, ignore=REPO_IGNORE, symlinks=True)
    return repo


def _stage(repo: Path, dest: Path, **updates: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for name in ("BTB_SITE_DIR", "BTB_SITE_WARNED", "BTB_INVENTORY"):
        env.pop(name, None)
    env.update(updates)
    return subprocess.run(
        ["bash", str(repo / "scripts" / "stage-drive-payload.sh"), str(repo), str(dest)],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _site_overlay(tmp_path: Path, cluster: str | None) -> Path:
    import shutil

    site = tmp_path / "site"
    (site / "edge" / "group_vars" / "all").mkdir(parents=True)
    (site / "site.env").write_text(
        "NET_ADDRESS=198.51.100\nHOST_OCTET=10\nGATEWAY_OCTET=1\n"
        "DNS_OCTET=10\nVLAN_ID=1\nNETMASK=255.255.255.0\n"
        "HOSTNAME=edge.overlay.example\nDOMAIN=overlay.example\n",
        encoding="utf-8",
    )
    shutil.copytree(ROOT / "site-example" / "inventory", site / "inventory")
    if cluster is not None:
        (site / "edge" / "group_vars" / "all" / "cluster.yml").write_text(cluster, encoding="utf-8")
    return site


REAL_CLUSTER = (
    "boot_drive_device: nvme0n1\n"
    "connections: []\n"
    "site_cluster:\n"
    "  api_ip: 231\n"
    "  apps_ip: 232\n"
    "  pull_secret:\n"
    "  ssh_key:\n"
    "  nodes:\n"
    "    - name: control1\n"
    "      nic_device: ens1f0\n"
    "      nic_mac: \"02:00:00:00:00:11\"\n"
    "site_dhcp_hosts: []\n"
)


def _vault_encrypt(path: Path, tmp_path: Path) -> None:
    pw = tmp_path / "test-vault-pass"
    pw.write_text("test-only-passphrase\n", encoding="utf-8")
    res = subprocess.run(
        ["ansible-vault", "encrypt", "--vault-password-file", str(pw), str(path)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr


def test_legacy_staging_warns_when_example_cluster_is_staged(tmp_path: Path) -> None:
    repo = _repo_copy(tmp_path)
    (repo / "payload" / "site.env").write_text(
        "NET_ADDRESS=203.0.113\nHOST_OCTET=10\nGATEWAY_OCTET=1\n"
        "DNS_OCTET=10\nVLAN_ID=1\nNETMASK=255.255.255.0\n"
        "HOSTNAME=edge.legacy.example\nDOMAIN=legacy.example\n",
        encoding="utf-8",
    )
    dest = tmp_path / "staged"
    res = _stage(repo, dest)
    assert res.returncode == 0, res.stderr
    assert "legacy site layout in use" in res.stderr
    assert "btb_site_example_marker" in res.stderr
    assert "cluster.yml" in res.stderr
    assert "$BTB_SITE_DIR/edge/group_vars/all/cluster.yml" in res.stderr
    staged = dest / "ansible" / "group_vars" / "all" / "cluster.yml"
    assert "btb_site_example_marker" in staged.read_text(encoding="utf-8")


def test_legacy_staging_with_quoted_marker_key_still_warns(tmp_path: Path) -> None:
    repo = _repo_copy(tmp_path)
    (repo / "payload" / "site.env").write_text("NET_ADDRESS=203.0.113\n", encoding="utf-8")
    cluster = repo / "collections" / "edge_host" / "group_vars" / "all" / "cluster.yml"
    text = cluster.read_text(encoding="utf-8").replace(
        "btb_site_example_marker: true", '"btb_site_example_marker": true'
    )
    cluster.write_text(text, encoding="utf-8")
    res = _stage(repo, tmp_path / "staged")
    assert res.returncode == 0, res.stderr
    assert "legacy site layout in use" in res.stderr


def test_overlay_staging_with_quoted_marker_key_fails(tmp_path: Path) -> None:
    repo = _repo_copy(tmp_path)
    site = _site_overlay(tmp_path, REAL_CLUSTER + '"btb_site_example_marker": true\n')
    res = _stage(repo, tmp_path / "staged", BTB_SITE_DIR=str(site))
    assert res.returncode != 0
    assert "btb_site_example_marker" in res.stderr


def test_overlay_vault_files_are_staged_encrypted_into_group_vars(tmp_path: Path) -> None:
    repo = _repo_copy(tmp_path)
    site = _site_overlay(tmp_path, REAL_CLUSTER)
    vault = site / "vault"
    vault.mkdir()
    secret = vault / "edge-secrets.yml"
    secret.write_text(
        (ROOT / "site-example" / "vault" / "edge-secrets.yml.example").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (vault / "edge-secrets.yml.example").write_text("ignored: true\n", encoding="utf-8")
    _vault_encrypt(secret, tmp_path)
    dest = tmp_path / "staged"
    res = _stage(repo, dest, BTB_SITE_DIR=str(site))
    assert res.returncode == 0, res.stderr
    staged = dest / "ansible" / "group_vars" / "all" / "edge-secrets.yml"
    assert staged.is_file()
    assert staged.read_bytes() == secret.read_bytes()
    assert staged.read_text(encoding="utf-8").startswith("$ANSIBLE_VAULT;")
    assert oct(staged.stat().st_mode & 0o777) == "0o600"
    assert not (dest / "ansible" / "group_vars" / "all" / "edge-secrets.yml.example").exists()
    # Idempotent on --refresh.
    again = subprocess.run(
        ["bash", str(repo / "scripts" / "stage-drive-payload.sh"), str(repo), str(dest), "--refresh"],
        cwd=repo,
        env={**os.environ, "BTB_SITE_DIR": str(site)},
        text=True,
        capture_output=True,
        check=False,
    )
    assert again.returncode == 0, again.stderr
    assert staged.read_bytes() == secret.read_bytes()


def test_overlay_vault_plaintext_file_is_refused(tmp_path: Path) -> None:
    repo = _repo_copy(tmp_path)
    site = _site_overlay(tmp_path, REAL_CLUSTER)
    vault = site / "vault"
    vault.mkdir()
    (vault / "edge-secrets.yml").write_text(
        "ocp_imageset_central_quay_mirror_push_secret: plaintext-not-encrypted\n", encoding="utf-8"
    )
    dest = tmp_path / "staged"
    res = _stage(repo, dest, BTB_SITE_DIR=str(site))
    assert res.returncode != 0
    assert "not Ansible Vault encrypted" in res.stderr
    assert "plaintext-not-encrypted" not in res.stdout + res.stderr
    assert not (dest / "ansible" / "group_vars" / "all" / "edge-secrets.yml").exists()


def test_legacy_staging_does_not_pick_up_site_example_vault(tmp_path: Path) -> None:
    repo = _repo_copy(tmp_path)
    dest = tmp_path / "staged"
    res = _stage(repo, dest)
    assert res.returncode == 0, res.stderr
    assert not (dest / "ansible" / "group_vars" / "all" / "edge-secrets.yml").exists()


def _resolve_edge(cwd: Path, tmp_path: Path) -> dict:
    out = tmp_path / "resolved.json"
    play = tmp_path / "inspect.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Resolve carved edge vars",
                    "hosts": "edge_mirror_registry",
                    "gather_facts": False,
                    "connection": "local",
                    "tasks": [
                        {
                            "ansible.builtin.copy": {
                                "dest": str(out),
                                "content": (
                                    "{{ {'api_ip': ocp_cluster.api_ip, "
                                    "'api_ip_type': ocp_cluster.api_ip | type_debug, "
                                    "'apps_ip': ocp_cluster.apps_ip, "
                                    "'apps_ip_type': ocp_cluster.apps_ip | type_debug, "
                                    "'pull_secret': ocp_cluster.pull_secret, "
                                    "'ssh_key': ocp_cluster.ssh_key, "
                                    "'nodes': ocp_cluster.nodes} | to_json }}"
                                ),
                            }
                        }
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    res = subprocess.run(
        ["ansible-playbook", "-i", "hosts.yml", str(play)],
        cwd=cwd,
        env=_ansible_env(),
        text=True,
        capture_output=True,
        check=False,
    )
    assert res.returncode == 0, res.stdout + res.stderr
    return json.loads(out.read_text(encoding="utf-8"))


def test_overlay_cluster_wins_over_baked_cluster(tmp_path: Path) -> None:
    repo = _repo_copy(tmp_path)
    site = _site_overlay(tmp_path, REAL_CLUSTER)
    dest = tmp_path / "staged"
    res = _stage(repo, dest, BTB_SITE_DIR=str(site))
    assert res.returncode == 0, res.stderr
    data = _resolve_edge(dest / "ansible", tmp_path)
    assert str(data["api_ip"]) == "231"
    assert str(data["apps_ip"]) == "232"
    assert data["nodes"][0]["nic_mac"] == "02:00:00:00:00:11"
    assert data["nodes"][0]["nic_device"] == "ens1f0"


def test_baked_cluster_keeps_pre_carveout_effective_types(tmp_path: Path) -> None:
    """Record the effective types after the carve-out (review nit S6).

    api_ip/apps_ip resolve as strings and pull_secret/ssh_key as ""
    because edge_vars references them through Jinja expressions and the
    edge ansible.cfg does not enable Jinja native types (None renders as
    ""). Before the carve-out they were int and None. No consumer depends
    on the type, so this test pins the current result.
    """
    data = _resolve_edge(EDGE_HOST, tmp_path)
    assert data["api_ip_type"] == "str"
    assert str(data["api_ip"]) == "221"
    assert data["pull_secret"] == ""
    assert data["ssh_key"] == ""


def test_secret_assert_fail_msg_is_not_censored(tmp_path: Path) -> None:
    cases = {
        "ocp_cluster_pre_install": "Supply real registry",
        "ocp_imageset_central": "Supply real Quay robot",
        "ocp_imageset_edge": "Supply real Quay robot",
    }
    for role, needle in cases.items():
        res = _run_play(tmp_path / role, _assert_tasks_only(role))
        out = res.stdout + res.stderr
        assert res.returncode != 0, role
        assert needle in out, (role, out)
        assert "censored" not in out, (role, out)
        assert "REPLACE_WITH_BASE64_BASIC_AUTH" not in out, (role, out)


def test_pre_install_asserts_refuse_empty_values(tmp_path: Path) -> None:
    tasks = _assert_tasks_only("ocp_cluster_pre_install")
    good = {
        "ocp_cluster_pre_install_pull_secret_contents": '{"auths":{"edge.test":{"auth":"dXNlcjpwYXNz"}}}',
        "ocp_cluster_pre_install_site_network_address": "198.51.100",
        "ocp_cluster_pre_install_ocp_nodes": [
            {"name": "control1", "nic_mac": "02:00:00:00:00:01", "nic_ip": "198.51.100.249"}
        ],
    }
    bad_cases = {
        "empty_ps": {"ocp_cluster_pre_install_pull_secret_contents": ""},
        "empty_net": {"ocp_cluster_pre_install_site_network_address": ""},
        "empty_nodes": {"ocp_cluster_pre_install_ocp_nodes": []},
        "node_without_mac": {
            "ocp_cluster_pre_install_ocp_nodes": [{"name": "control1", "nic_ip": "198.51.100.249"}]
        },
        "node_with_empty_mac": {
            "ocp_cluster_pre_install_ocp_nodes": [{"name": "control1", "nic_mac": ""}]
        },
        "node_with_null_mac": {
            "ocp_cluster_pre_install_ocp_nodes": [{"name": "control1", "nic_mac": None}]
        },
    }
    for name, change in bad_cases.items():
        res = _run_play(tmp_path / name, tasks, {**good, **change})
        assert res.returncode != 0, (name, res.stdout + res.stderr)
    empty_vs = _run_play(
        tmp_path / "empty_vs",
        tasks,
        {**good, "ocp_cluster_pre_install_platform": "vsphere", "ocp_cluster_pre_install_vsphere_password": ""},
    )
    assert empty_vs.returncode != 0, empty_vs.stdout + empty_vs.stderr
    assert "vsphere_password" in empty_vs.stdout + empty_vs.stderr
    assert "censored" not in empty_vs.stdout + empty_vs.stderr


def test_imageset_asserts_refuse_empty_values(tmp_path: Path) -> None:
    cent = _assert_tasks_only("ocp_imageset_central")
    assert _run_play(
        tmp_path / "cent_empty", cent, {"ocp_imageset_central_quay_mirror_push_secret": ""}
    ).returncode != 0
    edge = _assert_tasks_only("ocp_imageset_edge")
    assert _run_play(
        tmp_path / "edge_empty_push",
        edge,
        {"ocp_imageset_edge_quay_mirror_push_secret": "", "ocp_imageset_edge_quay_mirror_pull_secret": "dXNlcjpwYXNz"},
    ).returncode != 0
    assert _run_play(
        tmp_path / "edge_empty_pull",
        edge,
        {"ocp_imageset_edge_quay_mirror_push_secret": "dXNlcjpwYXNz", "ocp_imageset_edge_quay_mirror_pull_secret": ""},
    ).returncode != 0
