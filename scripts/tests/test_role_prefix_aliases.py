"""Role-prefixed variable names and their deprecation aliases.

ansible-lint's var-naming[no-role-prefix] wants every role variable to
start with the role directory name. The ocp_cluster_*, ocp_operator_osus
and ocp_imageset_* roles were renamed that way. Each defaults/main.yaml entry reads the
pre-prefix name first, so an inventory that still sets the old name
keeps working:

    ocp_operator_osus_namespace: "{{ osus_namespace | default('...') }}"

These tests check that an old name still drives behavior, that the new
name wins when both are set, that the warning fires once, that every
alias is listed in docs/upgrading.md, and that argument_specs agree with
defaults wherever a role has both.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EDGE_ROLES = ROOT / "collections" / "edge_host" / "roles"
UPGRADING = ROOT / "docs" / "upgrading.md"

# Roles whose variables carry the role prefix, with the deprecated prefix
# the aliases accept.
RENAMED_ROLES = {
    "ocp_cluster_clients_oc": "ocp_clients_oc_",
    "ocp_cluster_clients_oc_mirror": "ocp_clients_oc_mirror_",
    "ocp_cluster_configurator": "ocp_configurator_",
    "ocp_cluster_installer": "ocp_installer_",
    "ocp_cluster_post_install": "ocp_post_install_",
    "ocp_cluster_pre_install": "ocp_pre_install_",
    "ocp_operator_osus": "osus_",
}

# ocp_imageset_*: the old name is the role name without the ocp_imageset_
# prefix (quay_db_password -> ocp_imageset_quay_db_password). Some old
# prefixes (central_, edge_) are shared with variables of ocp_infra_*
# roles that are not renamed yet, so these roles accept exact names only.
IMAGESET_ROLES = sorted(p.name for p in EDGE_ROLES.glob("ocp_imageset_*") if p.is_dir())

# Old names that no alias reads. The role never used them, so renaming is
# all that was done (docs/upgrading.md lists them).
UNREAD_OLD_NAMES = (
    "clair_container_image",
    "clair_container_local_image",
    "clair_container_name",
    "imageset_config_ocp_config_staging_root_dir",
    "imageset_config_ocp_imageset_config_filename",
)

# ocp_infra_*: also renamed by exact name. The old prefixes (central_,
# edge_, dns, yum_, semaphore_ ...) are shared with other roles and with
# inventory, so no prefix pattern is safe.
# ocp_infra_isc_dhcpd and ocp_infra_tftp are NOT renamed: their variables
# feed DHCP/TFTP boot options and the iPXE files, and a boot-path change
# needs the PXE rig.
INFRA_KEPT_ROLES = {"ocp_infra_isc_dhcpd", "ocp_infra_tftp"}
INFRA_ROLES = sorted(
    p.name for p in EDGE_ROLES.glob("ocp_infra_*") if p.is_dir() and p.name not in INFRA_KEPT_ROLES
)
# Variables in a renamed role's defaults that keep their names: component
# flags that payload/ks.cfg, scripts/assemble-drive.sh, group_vars, the
# example inventory and the drive builder read.
KEPT_NAMES = {"semaphore_enabled", "ocp_metal_ui_enabled"}

EXACT_ROLES = IMAGESET_ROLES + INFRA_ROLES
ALL_RENAMED_ROLES = sorted(RENAMED_ROLES) + EXACT_ROLES

# new_name: "{{ old_name | default(...) }}"  or  new_name: "{{ old_name }}"
# (also the folded >- form, where the expression starts on the next line).
_ALIAS = re.compile(
    r"^(?P<new>_?[a-z0-9_]+):\s*(?:>-\s*\n\s*)?\"?\{\{\s*(?P<old>_?[a-z0-9_]+)\s*(?:\||\}\})",
    re.MULTILINE,
)


def _aliases(role: str) -> dict[str, str]:
    text = (EDGE_ROLES / role / "defaults" / "main.yaml").read_text(encoding="utf-8")
    return {m["old"]: m["new"] for m in _ALIAS.finditer(text) if m["old"] != m["new"]}


def _deprecated_aliases(role: str) -> dict[str, str]:
    """Aliases whose source is a pre-prefix name (not a pin or an internal helper)."""
    found = {}
    for old, new in _aliases(role).items():
        if old.lstrip("_").startswith(f"{role}_"):
            continue
        if role in RENAMED_ROLES and not old.lstrip("_").startswith(RENAMED_ROLES[role]):
            # A pin such as openshift_client_sha256 is read inside the
            # default(), not as the alias source.
            continue
        found[old] = new
    return found


def _warning_regex(role: str) -> re.Pattern[str]:
    """The pattern the role's warning task searches variable names with."""
    task = yaml.safe_load((EDGE_ROLES / role / "tasks" / "deprecated-names.yaml").read_text(encoding="utf-8"))[0]
    query = task["vars"]["_old"]
    listed = re.search(r"\((_\w+_deprecated_names) \| join", query)
    if listed:
        defaults = yaml.safe_load((EDGE_ROLES / role / "defaults" / "main.yaml").read_text(encoding="utf-8"))
        assert listed.group(1) == f"_{role}_deprecated_names", listed.group(1)
        return re.compile("^(?:" + "|".join(defaults[listed.group(1)]) + ")$")
    found = re.search(r"varnames', '([^']+)'", query)
    assert found, task
    return re.compile(found.group(1))


def _old_name_pattern() -> re.Pattern[str]:
    """Every pre-prefix name: group 1 by prefix, ocp_imageset_* by exact name."""
    exact = {old for role in EXACT_ROLES for old in _deprecated_aliases(role)} | set(UNREAD_OLD_NAMES)
    return re.compile(
        r"(?<![A-Za-z0-9_])(?:_?(?:"
        + "|".join(re.escape(p) for p in RENAMED_ROLES.values())
        + r")[a-z0-9_]+|"
        + "|".join(re.escape(n) for n in sorted(exact, key=len, reverse=True))
        + r")(?![A-Za-z0-9_])"
    )


def _ansible(command: str) -> str:
    found = shutil.which(command)
    return found or str(Path(sys.executable).with_name(command))


def _run(
    tmp: Path,
    tasks: list[dict],
    extra: dict | None = None,
    *,
    hosts: tuple[str, ...] = ("localhost",),
    plays: list[dict] | None = None,
    host_vars: dict[str, dict] | None = None,
) -> subprocess.CompletedProcess:
    """Run a playbook on local connections. `plays` replaces the single play of `tasks`.

    `host_vars` maps a host name to the inventory variables of that host only.
    """
    if plays is None:
        plays = [{"hosts": "all", "gather_facts": False, "tasks": tasks}]
    playbook = tmp / "play.yml"
    playbook.write_text(yaml.safe_dump(plays, sort_keys=False), encoding="utf-8")
    env = os.environ.copy()
    for key in ("ANSIBLE_CONFIG", "ANSIBLE_COLLECTIONS_PATH", "ANSIBLE_COLLECTIONS_PATHS"):
        env.pop(key, None)
    env["ANSIBLE_ROLES_PATH"] = str(EDGE_ROLES)
    env["ANSIBLE_FORCE_COLOR"] = "0"
    env["ANSIBLE_PYTHON_INTERPRETER"] = sys.executable
    inventory = ",".join(hosts) + ","
    if host_vars is not None:
        inventory_file = tmp / "inventory.yml"
        inventory_file.write_text(
            # Keep the host order: the first host is the one run_once looks at.
            yaml.safe_dump({"all": {"hosts": {host: host_vars.get(host, {}) for host in hosts}}}, sort_keys=False),
            encoding="utf-8",
        )
        inventory = str(inventory_file)
    command = [_ansible("ansible-playbook"), "-i", inventory, "-c", "local", str(playbook)]
    if extra is not None:
        extra_file = tmp / "extra.json"
        extra_file.write_text(json.dumps(extra), encoding="utf-8")
        command += ["-e", f"@{extra_file}"]
    return subprocess.run(command, cwd=str(tmp), env=env, text=True, capture_output=True, check=False)


def _role_value(tmp: Path, role: str, name: str, extra: dict) -> tuple[str, str]:
    """Load a role's defaults (no cluster calls) and print one variable."""
    out = tmp / "value.txt"
    tasks = [
        {
            "name": "Load the role defaults and run only the warning task",
            "ansible.builtin.include_role": {
                "name": role,
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            },
        },
        {"ansible.builtin.copy": {"dest": str(out), "content": "{{ " + name + " }}", "mode": "0644"}},
    ]
    result = _run(tmp, tasks, extra)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    return out.read_text(encoding="utf-8"), output


def _osus_value(tmp: Path, name: str, extra: dict) -> tuple[str, str]:
    return _role_value(tmp, "ocp_operator_osus", name, extra)


def test_an_old_name_still_drives_the_role(tmp_path: Path) -> None:
    value, output = _osus_value(
        tmp_path,
        "ocp_operator_osus_kubeconfig_filename",
        {"osus_ocp_install_dir": "/example/install"},
    )
    # The old install dir flows through the new name and into a default
    # that is built from it.
    assert value == "/example/install/auth/kubeconfig"
    assert "Deprecated variable names are set: osus_ocp_install_dir" in output


def test_the_new_name_wins_when_both_are_set(tmp_path: Path) -> None:
    value, _ = _osus_value(
        tmp_path,
        "ocp_operator_osus_namespace",
        {"osus_namespace": "old-namespace", "ocp_operator_osus_namespace": "new-namespace"},
    )
    assert value == "new-namespace"


def test_no_warning_and_the_old_default_without_old_names(tmp_path: Path) -> None:
    value, output = _osus_value(tmp_path, "ocp_operator_osus_kubeconfig_filename", {})
    assert value == "/var/ocp/metal/4.20.36/install/auth/kubeconfig"
    assert "Deprecated variable names are set" not in output


_RENDER_INPUTS = {
    "site_domain_name": "example.test",
    "ocp_cluster_name": "ocp-example",
    "site_network_cidr": "192.0.2.0/24",
    "edge_mirror_registry_fqdn": "edge.example.test",
    "ocp_master_replica_count": 3,
    "ocp_worker_replica_count": 0,
    "agent_platform": "baremetal",
    "ocp_api_vips": ["192.0.2.2"],
    "ocp_ingress_vips": ["192.0.2.3"],
    "rendezvous_ip": "192.0.2.11",
    "ntp_sources": ["192.0.2.10"],
    "pull_secret_contents": '{"auths":{}}',
    "ssh_key_contents": "ssh-ed25519 AAAA example-key",
    "ca_cert_contents": "EXAMPLE-CA",
    "ocp_nodes": [
        {
            "hostname": "control-01",
            "role": "master",
            "interfaces": [{"name": "eno5", "macAddress": "52:54:00:11:00:05"}],
            "root_device_hints": {"serialNumber": "EXAMPLE-1"},
            "network_config": {"interfaces": [{"name": "eno5", "type": "ethernet", "state": "up"}]},
        }
    ],
}


def _render(tmp: Path, prefix: str) -> dict[str, str]:
    render_dir = tmp / "render"
    render_dir.mkdir()
    extra = {f"{prefix}{key}": value for key, value in _RENDER_INPUTS.items()}
    extra["ocp_install_render_dir"] = str(render_dir)
    tasks = [
        {
            "ansible.builtin.include_role": {
                "name": "ocp_cluster_pre_install",
                "tasks_from": "render-configs.yaml",
            }
        }
    ]
    result = _run(tmp, tasks, extra)
    assert result.returncode == 0, result.stdout + result.stderr
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(render_dir.iterdir())}


def test_old_names_render_the_same_install_files_as_new_names(tmp_path: Path) -> None:
    (tmp_path / "old").mkdir()
    (tmp_path / "new").mkdir()
    old = _render(tmp_path / "old", "ocp_pre_install_")
    new = _render(tmp_path / "new", "ocp_cluster_pre_install_")
    assert set(old) == {"agent-config.yaml", "install-config.yaml"}
    assert old == new
    install = yaml.safe_load(old["install-config.yaml"])
    assert install["baseDomain"] == "example.test"
    assert install["metadata"]["name"] == "ocp-example"
    assert install["additionalTrustBundle"].strip() == "EXAMPLE-CA"
    agent = yaml.safe_load(old["agent-config.yaml"])
    assert agent["rendezvousIP"] == "192.0.2.11"


@pytest.mark.parametrize("role", ALL_RENAMED_ROLES)
def test_role_defaults_use_the_role_prefix(role: str) -> None:
    data = yaml.safe_load((EDGE_ROLES / role / "defaults" / "main.yaml").read_text(encoding="utf-8"))
    wrong = [
        name
        for name in data
        if not name.lstrip("_").startswith(f"{role}_") and name not in KEPT_NAMES
    ]
    assert not wrong, f"{role} defaults without the role prefix: {wrong}"


@pytest.mark.parametrize("role", ALL_RENAMED_ROLES)
def test_every_alias_reads_the_deprecated_name_and_is_warned_about(role: str) -> None:
    aliases = _deprecated_aliases(role)
    assert aliases, role
    regex = _warning_regex(role)
    for old, new in aliases.items():
        assert new.lstrip("_").startswith(f"{role}_"), (old, new)
        assert regex.search(old), f"{old} is not caught by the warning in {role}"


@pytest.mark.parametrize("role", EXACT_ROLES)
def test_the_warning_names_exact_old_names_only(role: str) -> None:
    """central_ and edge_ are shared with ocp_infra_* variables, so match whole names."""
    regex = _warning_regex(role)
    old = set(_deprecated_aliases(role))
    assert regex.pattern.startswith("^") and regex.pattern.endswith("$"), regex.pattern
    listed = yaml.safe_load((EDGE_ROLES / role / "defaults" / "main.yaml").read_text(encoding="utf-8"))
    assert sorted(listed[f"_{role}_deprecated_names"]) == sorted(old), "the list and the aliases differ"
    for name in ("central_mirror_registry_server_fqdn", "edge_mirror_registry_server_fqdn", "quay_tls_private_key"):
        assert name in old or not regex.search(name), f"{name} would be reported by {role}"
    assert not regex.search(f"{role}_anything")
    # A role reports its own names only, never another renamed role's.
    others = {o for r in EXACT_ROLES if r != role for o in _deprecated_aliases(r)} - old
    assert not [name for name in sorted(others) if regex.search(name)]
    # The kept DHCP/TFTP/flag names are never reported either.
    for name in ("isc_dhcpd_subnet", "tftp_root", "semaphore_enabled", "ocp_metal_ui_enabled"):
        assert not regex.search(name), name


def test_docs_upgrading_lists_every_alias() -> None:
    text = UPGRADING.read_text(encoding="utf-8")
    missing = []
    for role in ALL_RENAMED_ROLES:
        for old, new in _deprecated_aliases(role).items():
            if f"| `{old}` | `{new}` | `{role}` |" not in text:
                missing.append(f"{old} -> {new}")
    assert not missing, "docs/upgrading.md is missing: " + ", ".join(missing)


def test_every_documented_alias_is_still_an_alias() -> None:
    """An inventory key in the upgrade table must keep working until removal."""
    text = UPGRADING.read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([A-Za-z0-9_]+)` \| `([A-Za-z0-9_]+)` \| `([a-z0-9_]+)` \|$", text, re.M)
    assert rows
    broken = [f"{old} -> {new} ({role})" for old, new, role in rows if _aliases(role).get(old) != new]
    assert not broken, "documented aliases no longer in defaults: " + ", ".join(broken)


# The shim may be folded over several lines, so every gap is any whitespace.
# Role-internal set_facts use the same `old if old is defined else` guard so
# an extra-var old name still wins over the set_fact of the new name.
_SHIM = re.compile(r"(?<![A-Za-z0-9_])(_?[a-z0-9_]+)\s+if\s+\1\s+is\s+defined\s+else")
# A when-guard that honors -e old (S2) is also a legitimate read of the old name.
_DEFINED_GUARD = re.compile(r"(?<![A-Za-z0-9_])(_?[a-z0-9_]+)\s+is\s+not\s+defined")


def test_renamed_names_are_not_used_outside_the_aliases() -> None:
    """Callers, tasks and templates use the new names only."""
    old = _old_name_pattern()
    allowed = {
        "docs/upgrading.md",
        "docs/oemdrv-contract.md",  # a dated grep of the old payload tree
        # Needles are substrings, so "quay_db_password" also matches the new name.
        "scripts/check-secret-no-log.py",
        "scripts/tests/test_role_prefix_aliases.py",
        "scripts/tests/infra_role_defaults_from_main.json",  # golden of resolved pre-prefix defaults
        "collections/edge_host/playbooks/render_agent_install.yml",  # accepts the old secret names
    }
    offenders = []
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, text=True, capture_output=True, check=True
    ).stdout.split()
    for rel in tracked:
        if rel in allowed:
            continue
        if any(rel.startswith(f"collections/edge_host/roles/{r}/defaults/") for r in ALL_RENAMED_ROLES):
            continue
        if any(rel == f"collections/edge_host/roles/{r}/tasks/deprecated-names.yaml" for r in ALL_RENAMED_ROLES):
            continue
        path = ROOT / rel
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        # The plays write `old if old is defined else ...` so that an old
        # name set as an extra var still wins over the play's own value.
        # Role tasks do the same with `old is not defined` on a when.
        text = _DEFINED_GUARD.sub("", _SHIM.sub("", text))
        for match in old.finditer(text):
            offenders.append(f"{rel}: {match.group(0)}")
    assert not offenders, "\n".join(offenders[:40])


def test_an_old_imageset_name_still_drives_the_role(tmp_path: Path) -> None:
    value, output = _role_value(
        tmp_path, "ocp_imageset_quay", "ocp_imageset_quay_local_db_dir", {"quay_local_dir": "/example/quay"}
    )
    # The old directory flows through its new name into a default built from it.
    assert value == "/example/quay/postgres-quay"
    assert "Deprecated variable names are set: quay_local_dir" in output


def test_an_old_private_secret_name_still_reaches_the_new_name(tmp_path: Path) -> None:
    value, output = _role_value(
        tmp_path, "ocp_imageset_quay", "ocp_imageset_quay_db_password", {"_quay_db_password": "example-only"}
    )
    assert value == "example-only"
    assert "_quay_db_password" in output
    assert "example-only" not in output  # the warning lists names, never values


def test_the_new_imageset_name_wins_when_both_are_set(tmp_path: Path) -> None:
    value, _ = _role_value(
        tmp_path,
        "ocp_imageset_edge",
        "ocp_imageset_edge_mirror_registry_fqdn",
        {"edge_mirror_registry_fqdn": "old.example.test", "ocp_imageset_edge_mirror_registry_fqdn": "new.example.test"},
    )
    assert value == "new.example.test"


def test_a_variable_of_another_role_with_a_shared_prefix_is_not_reported(tmp_path: Path) -> None:
    """ocp_infra_central_mirror_registry owns central_mirror_registry_server_fqdn."""
    value, output = _role_value(
        tmp_path,
        "ocp_imageset_central",
        "ocp_imageset_central_mirror_registry_fqdn",
        {"central_mirror_registry_server_fqdn": "infra.example.test"},
    )
    assert value == "central.example.internal"
    assert "Deprecated variable names are set" not in output
    value, output = _role_value(
        tmp_path,
        "ocp_imageset_central",
        "ocp_imageset_central_mirror_registry_fqdn",
        {"central_mirror_registry_fqdn": "old.example.test"},
    )
    assert value == "old.example.test"
    assert "Deprecated variable names are set: central_mirror_registry_fqdn" in output


def _load_all_roles(
    tmp: Path, roles: list[str], names: list[str], extra: dict
) -> tuple[dict, str]:
    out = tmp / "values.json"
    tasks = [
        {
            "ansible.builtin.include_role": {
                "name": role,
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            }
        }
        for role in roles
    ]
    body = "{" + ",".join(f"'{n}': {n}" for n in names) + "}"
    tasks.append({"ansible.builtin.copy": {"dest": str(out), "content": "{{ " + body + " | to_json }}", "mode": "0600"}})
    result = _run(tmp, tasks, extra)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    return json.loads(out.read_text(encoding="utf-8")), output


def _load_all_imageset_roles(tmp: Path, names: list[str], extra: dict) -> tuple[dict, str]:
    return _load_all_roles(tmp, IMAGESET_ROLES, names, extra)


def _imageset_alias_pairs() -> dict[str, str]:
    return {old: new for role in IMAGESET_ROLES for old, new in _deprecated_aliases(role).items()}


def test_every_imageset_alias_passes_its_old_value_through(tmp_path: Path) -> None:
    pairs = _imageset_alias_pairs()
    assert len(pairs) > 90, len(pairs)
    # The ports are passed through as they are, with no int() cast that would
    # turn a typo into 0, so a non-numeric value stays visible.
    extra = {old: f"OLD-{old}" for old in pairs}
    values, output = _load_all_imageset_roles(tmp_path, sorted(pairs.values()), extra)
    wrong = {new: values[new] for old, new in pairs.items() if values[new] != extra[old]}
    assert not wrong, wrong
    for role in IMAGESET_ROLES:
        assert f"Warn about deprecated {role} variable names" in output, role


def test_every_imageset_new_name_wins_over_its_old_name(tmp_path: Path) -> None:
    pairs = _imageset_alias_pairs()
    extra = {}
    for old, new in pairs.items():
        extra[old] = f"OLD-{old}"
        extra[new] = f"NEW-{new}"
    values, _ = _load_all_imageset_roles(tmp_path, sorted(pairs.values()), extra)
    assert all(values[new] == f"NEW-{new}" for new in pairs.values())


def test_imageset_roles_are_silent_and_keep_their_defaults_without_old_names(tmp_path: Path) -> None:
    pairs = _imageset_alias_pairs()
    # quay_orgs, imageset_config_oc_mirror_workspace_dir: required inputs, no default.
    required = {"ocp_imageset_quay_orgs", "ocp_imageset_imageset_config_oc_mirror_workspace_dir"}
    extra = {new: ["example"] if "orgs" in new else "/example/ws" for new in required}
    names = sorted(set(pairs.values()) - required)
    values, output = _load_all_imageset_roles(tmp_path, names, extra)
    assert "Deprecated variable names are set" not in output
    assert values["ocp_imageset_quay_http_port"] == "80"
    assert values["ocp_imageset_quay_local_db_dir"] == "/var/quay/postgres-quay"
    assert values["ocp_imageset_central_mirror_registry_fqdn"] == "central.example.internal"
    assert values["ocp_imageset_quay_validate_cert"] is False
    assert values["ocp_imageset_quay_db_password"] == ""


def _infra_alias_pairs() -> dict[str, str]:
    return {old: new for role in INFRA_ROLES for old, new in _deprecated_aliases(role).items()}


def _load_all_infra_roles(tmp: Path, names: list[str], extra: dict) -> tuple[dict, str]:
    return _load_all_roles(tmp, INFRA_ROLES, names, extra)


_INFRA_DEFAULTS_GOLDEN = Path(__file__).resolve().parent / "infra_role_defaults_from_main.json"
# These hook names have no literal default on main; the golden was resolved
# with the same stubs the test passes.
_INFRA_DEFAULTS_CONTEXT = {
    "vault_semaphore_os_user_password_hash": "example-hash",
    "_semaphore_access_key_encryption": "example-sem-aek",
    "_dns_zone_serial": "2026010100",
}
# Templated aliases render numbers as text. Base had the int 3000 (N3).
_INFRA_DEFAULTS_TYPE_CHANGES = {"ocp_infra_semaphore_port": "3000"}


def test_infra_roles_keep_their_defaults_without_old_names(tmp_path: Path) -> None:
    """Every infra alias that had a default on main still resolves to that default.

    This is the check that catches a folded YAML default whose newlines
    were turned into spaces (_ocp_infra_dns_nm_mode_conf, B1).
    """
    pairs = _infra_alias_pairs()
    assert len(pairs) == 170, len(pairs)
    golden = json.loads(_INFRA_DEFAULTS_GOLDEN.read_text(encoding="utf-8"))
    assert golden["context"] == _INFRA_DEFAULTS_CONTEXT
    old_to_value = golden["values"]
    assert len(old_to_value) == 110, len(old_to_value)
    assert old_to_value["_dns_nm_mode_conf"] == "[main]\ndns=none\n"

    names = [pairs[old] for old in old_to_value]
    values, output = _load_all_infra_roles(tmp_path, names, _INFRA_DEFAULTS_CONTEXT)
    # Context stubs that are themselves old names may be warned about.
    reported = set()
    for match in re.finditer(r"Deprecated variable names are set: ([^.\"]+)", output):
        reported.update(name.strip() for name in match.group(1).split(","))
    unexpected = reported - set(_INFRA_DEFAULTS_CONTEXT)
    assert not unexpected, unexpected

    assert values[pairs["_dns_nm_mode_conf"]] == "[main]\ndns=none\n"

    wrong = {}
    for old, expected in old_to_value.items():
        new = pairs[old]
        got = values[new]
        if new in _INFRA_DEFAULTS_TYPE_CHANGES:
            assert got == _INFRA_DEFAULTS_TYPE_CHANGES[new], (new, got)
            assert str(expected) == got
            continue
        if got != expected:
            wrong[new] = {"got": got, "expected": expected}
    assert not wrong, wrong


def _role_tasks(role: str, filename: str, *task_names: str) -> list[dict]:
    tasks = yaml.safe_load((EDGE_ROLES / role / "tasks" / filename).read_text(encoding="utf-8"))
    by_name = {task["name"]: task for task in tasks if isinstance(task, dict) and "name" in task}
    missing = [name for name in task_names if name not in by_name]
    assert not missing, missing
    return [by_name[name] for name in task_names]


def test_the_dns_nm_mode_assert_accepts_the_bind_image_drop_in(tmp_path: Path) -> None:
    """install-dns.yaml:80-81 passes on a default run when the image file is exact."""
    dropin = tmp_path / "10-stig.conf"
    assert_task, copy_task = _role_tasks(
        "ocp_infra_dns",
        "install-dns.yaml",
        "Require the BIND image to carry the NetworkManager DNS mode",
        "CM-6 V-257949 Set DNS option for NetworkManager",
    )
    # The role writes as root. This host is not root, so keep the dest
    # and drop owner/group; the assert and the content are what we check.
    copy_args = dict(copy_task["ansible.builtin.copy"])
    copy_args["dest"] = str(dropin)
    copy_args.pop("owner", None)
    copy_args.pop("group", None)
    copy_task = {**copy_task, "ansible.builtin.copy": copy_args}
    copy_task.pop("notify", None)
    tasks = [
        {
            "ansible.builtin.include_role": {
                "name": "ocp_infra_dns",
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            }
        },
        {"ansible.builtin.set_fact": {"_dns_nm_stig": {"stdout": "[main]\ndns=none\n"}}},
        assert_task,
        copy_task,
    ]
    result = _run(tmp_path, tasks, {})
    assert result.returncode == 0, result.stdout + result.stderr
    assert dropin.read_text(encoding="utf-8") == "[main]\ndns=none\n"


def test_an_old_mgmt_record_list_survives_the_dns_set_fact(tmp_path: Path) -> None:
    """-e _dns_mgmt_a_records / _dns_mgmt_ptr_records wins over the accumulator set_fact (S1)."""
    records_a = [{"name": "custom-a", "value": "198.51.100.9"}]
    records_ptr = [{"name": "9", "value": "custom-a.mgmt.example.internal."}]
    tasks = [
        {
            "ansible.builtin.include_role": {
                "name": "ocp_infra_dns",
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            }
        },
        {"ansible.builtin.set_fact": {"_dns_mgmt_octets": {"dc01": "6", "dc02": "7"}}},
    ]
    tasks.extend(
        _role_tasks(
            "ocp_infra_dns",
            "configure-dns.yaml",
            "Clear management DNS address records",
            "Build management DNS addresses from the last octet",
        )
    )
    out = tmp_path / "records.json"
    tasks.append(
        {
            "ansible.builtin.copy": {
                "dest": str(out),
                "content": "{{ {'a': _ocp_infra_dns_mgmt_a_records, 'ptr': _ocp_infra_dns_mgmt_ptr_records} | to_json }}",
                "mode": "0600",
            }
        }
    )
    extra = {
        **_INFRA_DEFAULTS_CONTEXT,
        "_dns_mgmt_a_records": records_a,
        "_dns_mgmt_ptr_records": records_ptr,
    }
    result = _run(tmp_path, tasks, extra)
    assert result.returncode == 0, result.stdout + result.stderr
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got == {"a": records_a, "ptr": records_ptr}


def test_dns_mgmt_records_are_built_when_no_old_list_is_set(tmp_path: Path) -> None:
    """Without -e old, the accumulator still builds A and PTR records from octets."""
    tasks = [
        {
            "ansible.builtin.include_role": {
                "name": "ocp_infra_dns",
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            }
        },
        {"ansible.builtin.set_fact": {"_dns_mgmt_octets": {"dc01": "6", "dc02": "7"}}},
    ]
    tasks.extend(
        _role_tasks(
            "ocp_infra_dns",
            "configure-dns.yaml",
            "Clear management DNS address records",
            "Build management DNS addresses from the last octet",
        )
    )
    out = tmp_path / "records.json"
    tasks.append(
        {
            "ansible.builtin.copy": {
                "dest": str(out),
                "content": "{{ {'a': _ocp_infra_dns_mgmt_a_records, 'ptr': _ocp_infra_dns_mgmt_ptr_records} | to_json }}",
                "mode": "0600",
            }
        }
    )
    result = _run(tmp_path, tasks, _INFRA_DEFAULTS_CONTEXT)
    assert result.returncode == 0, result.stdout + result.stderr
    got = json.loads(out.read_text(encoding="utf-8"))
    assert [r["name"] for r in got["a"]] == ["dc01", "dc02"]
    assert [r["value"] for r in got["a"]] == ["198.51.100.6", "198.51.100.7"]
    assert got["ptr"]


def test_an_old_dns_podman_cmd_survives_the_linger_set_fact(tmp_path: Path) -> None:
    """-e _dns_podman_cmd wins when a linger user is set (S2)."""
    tasks = [
        {
            "ansible.builtin.include_role": {
                "name": "ocp_infra_dns",
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            }
        }
    ]
    tasks.extend(_role_tasks("ocp_infra_dns", "install-dns.yaml", "Use the linger account for BIND podman"))
    out = tmp_path / "cmd.json"
    tasks.append(
        {
            "ansible.builtin.copy": {
                "dest": str(out),
                "content": "{{ _ocp_infra_dns_podman_cmd | to_json }}",
                "mode": "0600",
            }
        }
    )
    extra = {
        **_INFRA_DEFAULTS_CONTEXT,
        "_ocp_infra_dns_runtime_user": "named",
        "_dns_podman_cmd": ["/usr/bin/custom-podman"],
    }
    result = _run(tmp_path, tasks, extra)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(out.read_text(encoding="utf-8")) == ["/usr/bin/custom-podman"]


def test_the_linger_set_fact_still_runs_when_no_old_podman_cmd_is_set(tmp_path: Path) -> None:
    """Without -e _dns_podman_cmd, a linger user still switches the podman command."""
    tasks = [
        {
            "ansible.builtin.include_role": {
                "name": "ocp_infra_dns",
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            }
        }
    ]
    tasks.extend(_role_tasks("ocp_infra_dns", "install-dns.yaml", "Use the linger account for BIND podman"))
    out = tmp_path / "cmd.json"
    tasks.append(
        {
            "ansible.builtin.copy": {
                "dest": str(out),
                "content": "{{ _ocp_infra_dns_podman_cmd | to_json }}",
                "mode": "0600",
            }
        }
    )
    extra = {**_INFRA_DEFAULTS_CONTEXT, "_ocp_infra_dns_runtime_user": "named"}
    result = _run(tmp_path, tasks, extra)
    assert result.returncode == 0, result.stdout + result.stderr
    cmd = json.loads(out.read_text(encoding="utf-8"))
    assert cmd[0] == "/usr/sbin/runuser"
    assert "named" in cmd


_IMAGESET_TEMPLATES = (
    ("ocp_imageset_central", "mirror-push.json.j2"),
    ("ocp_imageset_edge", "mirror-pull.json.j2"),
    ("ocp_imageset_edge", "mirror-push.json.j2"),
    ("ocp_imageset_imageset_config", "ocp-isc.yaml.j2"),
    ("ocp_imageset_quay", "quay-config.yaml.j2"),
)

_IMAGESET_OLD_INPUTS = {
    "central_mirror_registry_fqdn": "central.example.test",
    "central_quay_mirror_push_secret": "example-central-push",
    "edge_mirror_registry_fqdn": "edge.example.test",
    "edge_quay_mirror_push_secret": "example-edge-push",
    "edge_quay_mirror_pull_secret": "example-edge-pull",
    "quay_redis_container_name": "redis-example",
    "_quay_redis_password": "example-redis",
    "quay_db_username": "quayexample",
    "_quay_db_password": "example-db",
    "quay_db_container_name": "pg-example",
    "quay_server_fqdn": "quay.example.test",
    "quay_preferred_url_scheme": "https",
    "imageset_config_ocp_imageset_config_platform": {
        "channels": [{"name": "stable-4.20", "minVersion": "4.20.1", "maxVersion": "4.20.2"}],
        "graph": True,
    },
    "imageset_config_ocp_imageset_config_operators": [
        {
            "catalog": "registry.example.test/index:v4.20",
            "packages": [{"name": "example-operator", "channels": [{"name": "v1"}]}],
        }
    ],
}


def _render_imageset_templates(tmp: Path, extra: dict) -> dict[str, str]:
    out = tmp / "rendered"
    out.mkdir()
    tasks = [
        {"ansible.builtin.include_role": {"name": role, "tasks_from": "deprecated-names.yaml", "public": True}}
        for role in sorted({r for r, _ in _IMAGESET_TEMPLATES})
    ]
    for role, name in _IMAGESET_TEMPLATES:
        tasks.append(
            {
                "ansible.builtin.template": {
                    "src": str(EDGE_ROLES / role / "templates" / name),
                    "dest": str(out / f"{role}-{name}"),
                    "mode": "0600",
                }
            }
        )
    result = _run(tmp, tasks, extra)
    assert result.returncode == 0, result.stdout + result.stderr
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(out.iterdir())}


def test_old_and_new_imageset_names_render_the_same_files(tmp_path: Path) -> None:
    pairs = _imageset_alias_pairs()
    internal = {"_quay_database_secret_key": "EXAMPLE-DB-KEY", "_quay_secret_key": "EXAMPLE-SECRET"}
    old_inputs = {**_IMAGESET_OLD_INPUTS, **internal}
    new_inputs = {pairs.get(k, k): v for k, v in old_inputs.items()}
    (tmp_path / "old").mkdir()
    (tmp_path / "new").mkdir()
    old = _render_imageset_templates(tmp_path / "old", old_inputs)
    new = _render_imageset_templates(tmp_path / "new", new_inputs)
    assert len(old) == len(_IMAGESET_TEMPLATES)
    assert old == new
    assert "edge.example.test" in old["ocp_imageset_edge-mirror-pull.json.j2"]
    assert "minVersion: 4.20.1" in old["ocp_imageset_imageset_config-ocp-isc.yaml.j2"]
    quay = yaml.safe_load(old["ocp_imageset_quay-quay-config.yaml.j2"])
    assert quay["SERVER_HOSTNAME"] == "quay.example.test"
    assert quay["DB_URI"].startswith("postgresql://quayexample:example-db@pg-example:")
    assert quay["BUILDLOGS_REDIS"]["password"] == "example-redis"


def _argument_spec_roles() -> list[Path]:
    return sorted(p.parents[1] for p in ROOT.glob("collections/*/roles/*/meta/argument_specs.y*ml"))


@pytest.mark.parametrize("role_dir", _argument_spec_roles(), ids=lambda p: p.name)
def test_argument_specs_match_defaults(role_dir: Path) -> None:
    """Where a role has both files, they agree.

    A spec default is documentation; the role default is what runs. So a
    literal default in defaults/main must equal the spec default for the
    same option. A templated default ({{ ... }}) is skipped because the
    spec documents its rendered value. No spec option may use a
    deprecated pre-prefix name.
    """
    spec_file = next(role_dir.glob("meta/argument_specs.y*ml"))
    specs = yaml.safe_load(spec_file.read_text(encoding="utf-8"))["argument_specs"]
    defaults_files = list(role_dir.glob("defaults/main.y*ml"))
    defaults = {}
    if defaults_files:
        defaults = yaml.safe_load(defaults_files[0].read_text(encoding="utf-8")) or {}
    deprecated = tuple(RENAMED_ROLES.values())
    exact_old = _old_name_pattern()
    problems = []
    for entry, spec in specs.items():
        for name, option in (spec.get("options") or {}).items():
            if name.lstrip("_").startswith(deprecated) or exact_old.fullmatch(name):
                problems.append(f"{entry}.{name} uses a deprecated prefix")
            if "default" not in option or name not in defaults:
                continue
            if "{{" in json.dumps(defaults[name]):
                continue
            if option["default"] != defaults[name]:
                problems.append(
                    f"{entry}.{name}: spec default {option['default']!r} != defaults {defaults[name]!r}"
                )
    assert not problems, "\n".join(problems)


def test_the_argument_spec_check_catches_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    role = tmp_path / "example_role"
    (role / "meta").mkdir(parents=True)
    (role / "defaults").mkdir()
    (role / "defaults" / "main.yml").write_text("example_role_port: 5000\n", encoding="utf-8")
    (role / "meta" / "argument_specs.yml").write_text(
        "argument_specs:\n  main:\n    options:\n"
        "      example_role_port:\n        type: int\n        default: 8080\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError, match="8080"):
        test_argument_specs_match_defaults(role)


# --- the shipped plays set the new names themselves ---------------------
#
# A value that a play sets outranks a role default and inventory. Only an
# extra var is stronger. So each play sets
#     new: "{{ old if old is defined else <the play's own value> }}"
# and an old name passed with -e (or set in inventory) still takes effect.

PLAYBOOKS = ROOT / "collections" / "edge_host" / "playbooks"
SHIPPED_PLAYS = [
    "central-mirror-registry.yaml",
    "edge-mirror-registry.yaml",
    "mirror-registry-pickup.yaml",
    "ocp-operators.yaml",
    "ocp-postinstall-config.yaml",
    "ocp-preinstall-config.yaml",
    "render_agent_install.yml",
    "mirror-imageset-to-central.yaml",
    "mirror-imageset-to-edge.yaml",
    "mirror-imageset-to-pickup.yaml",
    "deploy_airgap_bastion.yml",
    "hw_process_discovered.yml",
    "reposync-yum-packages-to-seed.yaml",
    "reposync-yum-repos-to-seed.yaml",
    "semaphore-mariadb.yaml",
]


def _new_to_old() -> dict[str, str]:
    pairs = {new: old for role in RENAMED_ROLES for old, new in _aliases(role).items()}
    pairs.update({new: old for role in EXACT_ROLES for old, new in _deprecated_aliases(role).items()})
    return pairs


# render_agent_install.yml sets these two only when no secret was passed
# under either name (a `when` guards each), so their value reads no old name.
PLAY_FALLBACKS = {
    "render_agent_install.yml": {
        "ocp_cluster_pre_install_pull_secret_contents",
        "ocp_cluster_pre_install_ssh_key_contents",
    }
}


def _text(value: object) -> str:
    """A value as text, so a dict or list is searched for an old name too."""
    return value if isinstance(value, str) else json.dumps(value)


def _blocks_that_set_a_renamed_name(
    node: object, pairs: dict[str, str], found: list[dict], fallbacks: set[str]
) -> None:
    """Collect every mapping in a play that sets a renamed variable.

    The selection does not depend on the value. A line whose shim was
    reverted to the plain play expression is still collected, so the
    behavioral tests below fail on it instead of silently skipping it.
    """
    if isinstance(node, dict):
        mine = {
            key: value
            for key, value in node.items()
            if key in pairs and (pairs[key] in _text(value) or key not in fallbacks)
        }
        if mine:
            found.append(mine)
        for value in node.values():
            _blocks_that_set_a_renamed_name(value, pairs, found, fallbacks)
    elif isinstance(node, list):
        for value in node:
            _blocks_that_set_a_renamed_name(value, pairs, found, fallbacks)


def _plays_for(play_file: str, tag: str = "", host: str = "all") -> tuple[list[dict], dict[str, str]]:
    """One play per variable block, each printing what its variables resolve to.

    `tag` and `host` let several shipped plays share one ansible-playbook
    start: the output file names carry the tag, and each play runs on its
    own host.
    """
    pairs = _new_to_old()
    blocks: list[dict] = []
    _blocks_that_set_a_renamed_name(
        yaml.safe_load((PLAYBOOKS / play_file).read_text(encoding="utf-8")),
        pairs,
        blocks,
        PLAY_FALLBACKS.get(play_file, set()),
    )
    assert blocks, f"{play_file} sets no renamed variable from an old name"
    plays = []
    for index, block in enumerate(blocks):
        content = "{{ {" + ", ".join(f"'{key}': {key}" for key in block) + "} | to_json }}"
        plays.append(
            {
                "name": f"{tag}block {index}",
                "hosts": host,
                "gather_facts": False,
                "vars": block,
                "tasks": [
                    {
                        "ansible.builtin.copy": {
                            "dest": f"{{{{ playbook_dir }}}}/{tag}block-{index}.json",
                            "content": content,
                            "mode": "0644",
                        }
                    }
                ],
            }
        )
    return plays, pairs


_PLAY_MODES = ("old", "new")


def _play_case_extra(mode: str, names: list[str], pairs: dict[str, str]) -> dict:
    """old: every old name set. new: the old name and the new name both set."""
    extra = {pairs[name]: f"OLD<{pairs[name]}>" for name in names}
    if mode == "new":
        extra.update({name: f"NEW<{name}>" for name in names})
    return extra


@pytest.fixture(scope="module")
def play_cases(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Two ansible-playbook starts for the 30 shipped-play x mode cases.

    A case is one shipped play under one mode. All cases of one mode share
    one start. The inputs go in as extra vars (-e), as before, and they are
    the union over all shipped plays: for a variable name the value is
    OLD<old name> or NEW<name>, which does not depend on the play. A play only
    resolves the variables it sets itself, so an extra var for a variable of
    another play cannot change its result.
    """

    def build(work: Path) -> dict:
        found: dict[str, dict] = {}
        for mode in _PLAY_MODES:
            plays: list[dict] = []
            counts: dict[str, int] = {}
            keys: dict[str, set[str]] = {}
            names: set[str] = set()
            pairs: dict[str, str] = {}
            for play_file in SHIPPED_PLAYS:
                tag = play_file.replace(".", "_") + "-"
                case_plays, pairs = _plays_for(play_file, tag=tag, host=f"{play_file},{_SENTINEL}")
                for play in case_plays:
                    for task in play["tasks"]:
                        task["when"] = f"inventory_hostname != '{_SENTINEL}'"
                names |= {key for play in case_plays for key in play["vars"]}
                plays += case_plays
                counts[play_file] = len(case_plays)
                keys[play_file] = {key for play in case_plays for key in play["vars"]}
            extra = _play_case_extra(mode, sorted(names), pairs)
            # Each mode has its own directory, so a block that writes nothing in
            # one mode cannot be covered by the file another mode left behind.
            mode_work = work / mode
            mode_work.mkdir(exist_ok=True)
            result = _run(mode_work, [], extra, plays=plays, hosts=(*SHIPPED_PLAYS, _SENTINEL), host_vars={})
            output = result.stdout + result.stderr
            # A failing task fails only its own host, and a failed host is
            # skipped in later plays. Every case has its own host, so one
            # broken play fails its own case only, as when it ran alone.
            bad_hosts = {
                m["host"] for m in _RECAP_LINE.finditer(result.stdout) if int(m["failed"]) or int(m["unreachable"])
            }
            for play_file in SHIPPED_PLAYS:
                tag = play_file.replace(".", "_") + "-"
                resolved, missing = _read_blocks(mode_work, tag, counts[play_file])
                found[f"{mode}:{play_file}"] = {
                    "ok": play_file not in bad_hosts and (result.returncode == 0 or bool(bad_hosts)),
                    "resolved": resolved,
                    "missing": missing,
                    "expected": sorted(keys[play_file]),
                    "output": output if result.returncode != 0 else "",
                }
        return found

    return _batched(tmp_path_factory, "plays", build)


def _read_blocks(work: Path, tag: str, count: int) -> tuple[dict, list[str]]:
    """Merge every block's output file; list the block files that are missing.

    On main each case read every block-{index}.json and failed on a missing
    one. A missing file is reported, never skipped, so the case fails.
    """
    resolved: dict = {}
    missing: list[str] = []
    for index in range(count):
        path = work / f"{tag}block-{index}.json"
        if not path.exists():
            missing.append(path.name)
            continue
        resolved.update(json.loads(path.read_text(encoding="utf-8")))
    return resolved, missing


def _play_case(play_cases: dict, mode: str, play_file: str) -> dict:
    case = play_cases[f"{mode}:{play_file}"]
    assert case["ok"], case["output"]
    assert not case["missing"], f"{play_file} ({mode}): block output missing: {case['missing']}"
    assert sorted(case["resolved"]) == case["expected"], (play_file, mode, sorted(case["resolved"]), case["expected"])
    return case["resolved"]


def test_a_block_that_writes_no_output_fails_its_play_case(tmp_path: Path) -> None:
    """One block of a multi-block play that writes nothing must fail the case, not drop out."""
    plays = [
        {
            "name": f"block {index}",
            "hosts": "all",
            "gather_facts": False,
            "vars": {f"probe_{index}": f"V{index}"},
            "tasks": [
                {
                    "ansible.builtin.copy": {
                        "dest": f"{{{{ playbook_dir }}}}/t-block-{index}.json",
                        "content": f"{{{{ {{'probe_{index}': probe_{index}}} | to_json }}}}",
                        "mode": "0644",
                    },
                    # Block 0 writes nothing, like a block skipped by a broken shim.
                    "when": index != 0,
                }
            ],
        }
        for index in range(3)
    ]
    result = _run(tmp_path, [], plays=plays)
    assert result.returncode == 0, result.stdout + result.stderr
    resolved, missing = _read_blocks(tmp_path, "t-", 3)
    assert missing == ["t-block-0.json"]
    case = {"ok": True, "output": "", "resolved": resolved, "missing": missing, "expected": ["probe_0", "probe_1", "probe_2"]}
    with pytest.raises(AssertionError, match="block output missing"):
        _play_case({"old:probe.yaml": case}, "old", "probe.yaml")
    # The key check alone also catches it.
    with pytest.raises(AssertionError):
        _play_case({"old:probe.yaml": dict(case, missing=[])}, "old", "probe.yaml")


@pytest.mark.parametrize("play_file", SHIPPED_PLAYS)
def test_an_old_name_set_with_e_beats_what_the_play_sets(play_cases: dict, play_file: str) -> None:
    """Every renamed variable the play sets follows its old name, not the play's value.

    The play has no context here (no cluster, no hosts), so this also proves
    the play's own expression is not evaluated when the old name is set.
    """
    resolved = _play_case(play_cases, "old", play_file)
    pairs = _new_to_old()
    # Exact match: the value is the old name's value and nothing else.
    wrong = {k: v for k, v in resolved.items() if v != f"OLD<{pairs[k]}>"}
    assert not wrong, wrong


@pytest.mark.parametrize("play_file", SHIPPED_PLAYS)
def test_the_new_name_set_with_e_still_beats_the_old_name(play_cases: dict, play_file: str) -> None:
    resolved = _play_case(play_cases, "new", play_file)
    assert all(value == f"NEW<{key}>" for key, value in resolved.items()), resolved


def _settings_without_an_old_name(node: object, pairs: dict[str, str], found: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in pairs and pairs[key] not in _text(value):
                found.append(key)
            _settings_without_an_old_name(value, pairs, found)
    elif isinstance(node, list):
        for value in node:
            _settings_without_an_old_name(value, pairs, found)


def test_a_play_cannot_set_a_renamed_variable_without_reading_its_old_name() -> None:
    """A new shipped play line that skips the shim would silently ignore `-e old`.

    The only values that do not read an old name are the fallbacks in
    render_agent_install.yml, which run only when no secret was passed under
    either name (a `when` guards each of them).
    """
    pairs = _new_to_old()
    bare: dict[str, list[str]] = {}
    for play_file in SHIPPED_PLAYS:
        found: list[str] = []
        _settings_without_an_old_name(
            yaml.safe_load((PLAYBOOKS / play_file).read_text(encoding="utf-8")), pairs, found
        )
        if found:
            bare[play_file] = sorted(found)
    assert bare == {play: sorted(names) for play, names in PLAY_FALLBACKS.items()}, bare


def test_the_guard_looks_inside_dict_and_list_values() -> None:
    """A shim that was dropped from a dict or list setting must still be found."""
    pairs = {"new_a": "old_a", "new_b": "old_b", "new_c": "old_c", "new_d": "old_d"}
    node = {
        "vars": {
            "new_a": {"key": "plain"},  # dict, no old name
            "new_b": ["plain"],  # list, no old name
            "new_c": {"key": "{{ old_c }}"},  # dict that reads the old name
            "new_d": ["{{ old_d }}"],  # list that reads the old name
        }
    }
    bare: list[str] = []
    _settings_without_an_old_name(node, pairs, bare)
    assert sorted(bare) == ["new_a", "new_b"]
    blocks: list[dict] = []
    _blocks_that_set_a_renamed_name(node, pairs, blocks, set())
    assert blocks == [node["vars"]]


def test_the_etc_hosts_shim_hands_the_role_the_rendered_hostname(tmp_path: Path) -> None:
    """quay_etc_hosts: -e wins, and without it the role gets a real host entry.

    Ansible does not template dict keys, so a YAML or Jinja key written as
    '{{ hostname }}.{{ network.domain_name }}' would reach the Quay
    container as that literal text. The else branch uses a key expression
    so the container gets hostname.domain instead.
    """
    found: list[dict] = []
    _blocks_that_set_a_renamed_name(
        yaml.safe_load((PLAYBOOKS / "edge-mirror-registry.yaml").read_text(encoding="utf-8")),
        _new_to_old(),
        found,
        set(),
    )
    shim = next(block["ocp_imageset_quay_etc_hosts"] for block in found if "ocp_imageset_quay_etc_hosts" in block)
    assert isinstance(shim, str) and "quay_etc_hosts if quay_etc_hosts is defined" in shim

    def resolve(extra: dict) -> dict:
        context = {
            "hostname": "edge-host",
            "network": {"domain_name": "example.internal", "address": "192.0.2", "hosts": {"edge_mirror_registry": {"ipv4_ip": 14}}},
        }
        play = {
            "hosts": "all",
            "gather_facts": False,
            "vars": {**context, "ocp_imageset_quay_etc_hosts": shim},
            "tasks": [
                {
                    "ansible.builtin.copy": {
                        "dest": "{{ playbook_dir }}/etc-hosts.json",
                        "content": "{{ ocp_imageset_quay_etc_hosts | to_json }}",
                        "mode": "0644",
                    }
                }
            ],
        }
        result = _run(tmp_path, [], extra, plays=[play])
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads((tmp_path / "etc-hosts.json").read_text(encoding="utf-8"))

    assert resolve({}) == {"edge-host.example.internal": "192.0.2.14"}
    assert resolve({"quay_etc_hosts": {"a.example": "192.0.2.99"}}) == {"a.example": "192.0.2.99"}
    assert resolve({"ocp_imageset_quay_etc_hosts": {"b.example": "192.0.2.98"}}) == {
        "b.example": "192.0.2.98"
    }
    assert resolve(
        {
            "ocp_imageset_quay_etc_hosts": {"b.example": "192.0.2.98"},
            "quay_etc_hosts": {"a.example": "192.0.2.99"},
        }
    ) == {"b.example": "192.0.2.98"}


def test_the_etc_hosts_else_branch_does_not_use_a_literal_dict_key(tmp_path: Path) -> None:
    """The default key must be the rendered hostname, never the brace literal.

    This is the assertion that fails if the else branch goes back to
    {'{{ hostname }}.{{ network.domain_name }}': ...}, which Ansible would
    leave unrendered and pass into the container's etc_hosts.
    """
    found: list[dict] = []
    _blocks_that_set_a_renamed_name(
        yaml.safe_load((PLAYBOOKS / "edge-mirror-registry.yaml").read_text(encoding="utf-8")),
        _new_to_old(),
        found,
        set(),
    )
    shim = next(block["ocp_imageset_quay_etc_hosts"] for block in found if "ocp_imageset_quay_etc_hosts" in block)
    assert isinstance(shim, str)
    assert "quay_etc_hosts if quay_etc_hosts is defined" in shim
    assert "(hostname ~ '.' ~ network.domain_name)" in shim
    assert "{{ hostname }}.{{ network.domain_name }}" not in shim

    play = {
        "hosts": "all",
        "gather_facts": False,
        "vars": {
            "hostname": "edge-host",
            "network": {
                "domain_name": "example.internal",
                "address": "192.0.2",
                "hosts": {"edge_mirror_registry": {"ipv4_ip": 14}},
            },
            "ocp_imageset_quay_etc_hosts": shim,
        },
        "tasks": [
            {
                "ansible.builtin.copy": {
                    "dest": "{{ playbook_dir }}/etc-hosts.json",
                    "content": "{{ ocp_imageset_quay_etc_hosts | to_json }}",
                    "mode": "0644",
                }
            }
        ],
    }
    result = _run(tmp_path, [], {}, plays=[play])
    assert result.returncode == 0, result.stdout + result.stderr
    rendered = json.loads((tmp_path / "etc-hosts.json").read_text(encoding="utf-8"))
    assert "{{ hostname }}.{{ network.domain_name }}" not in rendered
    assert rendered == {"edge-host.example.internal": "192.0.2.14"}


def test_the_quay_unit_files_keep_their_text_without_a_helper_variable() -> None:
    """The three linger drop-ins render the same ExecStartPre line as before the rename."""
    from jinja2 import Environment

    path = EDGE_ROLES / "ocp_imageset_quay" / "tasks" / "install-quay.yaml"
    assert "_quay_unit_user" not in path.read_text(encoding="utf-8")
    contents = [
        task["ansible.builtin.copy"]["content"]
        for task in yaml.safe_load(path.read_text(encoding="utf-8"))
        if "ansible.builtin.copy" in task and "ExecStartPre=+" in task["ansible.builtin.copy"].get("content", "")
    ]
    assert len(contents) == 3
    for content in contents:
        lines = Environment().from_string(content).render(ocp_imageset_quay_runtime_user="svc").splitlines()
        assert "ExecStartPre=+/usr/bin/install -d -m 0700 -o svc -g svc /run/user/%U" in lines


def test_the_quay_ports_stay_text_and_keep_their_numbers(tmp_path: Path) -> None:
    """The aliases render text, as the base defaults did once a template reads them."""
    http, _ = _role_value(tmp_path, "ocp_imageset_quay", "ocp_imageset_quay_http_port", {})
    https, _ = _role_value(tmp_path, "ocp_imageset_quay", "ocp_imageset_quay_https_port", {})
    assert (http, https) == ("80", "443")
    moved, _ = _role_value(tmp_path, "ocp_imageset_quay", "ocp_imageset_quay_http_port", {"quay_http_port": 8080})
    assert moved == "8080"


# --- the deprecation warning is shown once per role and run ---------------

_WARNING = "Deprecated variable names are set"


def _batched(tmp_path_factory: pytest.TempPathFactory, name: str, build) -> dict:
    """Run `build(work_dir)` once per pytest run and share its JSON result.

    The cases of one family need many plays but not many ansible-playbook
    starts. Under pytest-xdist every worker asks for the result, so the
    first one builds it under a lock and the others read the file. The
    directory is the run's own base temp (a per-run parent under xdist),
    so nothing is shared between runs or with other tests.
    """
    base = tmp_path_factory.getbasetemp()
    if os.environ.get("PYTEST_XDIST_WORKER"):
        base = base.parent
    shared = base / f"batch-{name}"
    shared.mkdir(exist_ok=True)
    result = shared / "result.json"
    with open(shared / "lock", "a+", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not result.exists():
            work = shared / "work"
            work.mkdir(exist_ok=True)
            data = build(work)
            partial = shared / "result.json.part"
            partial.write_text(json.dumps(data), encoding="utf-8")
            partial.replace(result)
        return json.loads(result.read_text(encoding="utf-8"))


_SENTINEL = "sentinel-keeps-the-play-alive"

_PLAY_HEADER = re.compile(r"^PLAY \[(?P<name>[^\]]+)\] \*+$", re.MULTILINE)
_RECAP_LINE = re.compile(r"^(?P<host>\S+)\s*: ok=\d+ .*\bunreachable=(?P<unreachable>\d+)\s+failed=(?P<failed>\d+)", re.MULTILINE)


def _run_cases(tmp: Path, cases: dict[str, dict]) -> dict[str, dict]:
    """Run many independent cases in ONE ansible-playbook start.

    Every case is its own play on its own hosts. The host names are unique
    per case, so host facts (_ocp_deprecations_warned and friends) and host
    vars cannot leak from one case to another, exactly as when each case
    had its own run. A case is {"role", "hosts": ordered host names,
    "host_vars": {host: {var: value}}, "loop": bool}. The result maps a
    case key to {"output": that play's text, "ok": no host failed}.
    """
    plays = []
    host_vars: dict[str, dict] = {}
    all_hosts: list[str] = [_SENTINEL]
    for key, case in cases.items():
        hosts = [f"{key}--{name}" for name in case["hosts"]]
        all_hosts += hosts
        for name, values in case["host_vars"].items():
            host_vars[f"{key}--{name}"] = values
        task = {
            "ansible.builtin.include_role": {
                "name": case["role"],
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            },
            # The sentinel host is in every play so that a play whose own
            # hosts all fail does not stop the later plays (see _SENTINEL).
            "when": f"inventory_hostname != '{_SENTINEL}'",
        }
        if case.get("loop"):
            task["loop"] = [1, 2, 3]
        plays.append(
            {
                "name": f"case {key}",
                "hosts": ",".join(hosts + [_SENTINEL]),
                "gather_facts": False,
                "tasks": [task],
            }
        )
    result = _run(tmp, [], plays=plays, hosts=tuple(all_hosts), host_vars=host_vars)
    output = result.stdout + result.stderr
    sections: dict[str, str] = {}
    headers = list(_PLAY_HEADER.finditer(result.stdout))
    for index, header in enumerate(headers):
        end = headers[index + 1].start() if index + 1 < len(headers) else result.stdout.find("PLAY RECAP")
        sections[header["name"]] = result.stdout[header.end() : end if end > 0 else None]
    bad_hosts = {
        m["host"] for m in _RECAP_LINE.finditer(result.stdout) if int(m["failed"]) or int(m["unreachable"])
    }
    found = {}
    for key, case in cases.items():
        hosts = {f"{key}--{name}" for name in case["hosts"]}
        text = sections.get(f"case {key}")
        # A non-zero exit with a failed host in the recap is that host's own
        # failure. A non-zero exit with no failed host (a playbook error) fails
        # every case.
        ok = text is not None and not (hosts & bad_hosts) and (result.returncode == 0 or bool(bad_hosts))
        # A run that stopped early has no section for the later cases: keep
        # the whole output so the failure message shows why.
        found[key] = {"output": text if text is not None else output, "ok": ok, "run": output if not ok else ""}
    return found


def _first_old_name(role: str) -> str:
    return sorted(_deprecated_aliases(role))[0]


def _warn_in_a_loop(tmp: Path, roles: list[str], hosts: tuple[str, ...] = ("localhost",)) -> str:
    """Include each role's warning task in a 3-item loop, as a play loops over versions."""
    tasks = [
        {
            "name": f"Include {role} three times",
            "ansible.builtin.include_role": {
                "name": role,
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            },
            "loop": [1, 2, 3],
        }
        for role in roles
    ]
    extra = {_first_old_name(role): "example" for role in roles}
    result = _run(tmp, tasks, extra, hosts=hosts)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    return output


@pytest.fixture(scope="module")
def loop_cases(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """One ansible-playbook start for the 28 one-role loop cases."""

    def build(work: Path) -> dict:
        cases = {
            f"loop-{role}": {
                "role": role,
                "hosts": ("host",),
                "host_vars": {"host": {_first_old_name(role): "example"}},
                "loop": True,
            }
            for role in ALL_RENAMED_ROLES
        }
        return _run_cases(work, cases)

    return _batched(tmp_path_factory, "loop", build)


@pytest.mark.parametrize("role", ALL_RENAMED_ROLES)
def test_the_warning_is_shown_once_when_a_role_is_included_in_a_loop(loop_cases: dict, role: str) -> None:
    case = loop_cases[f"loop-{role}"]
    assert case["ok"], case["run"]
    output = case["output"]
    assert output.count(_WARNING) == 1, output
    assert _first_old_name(role) in output


def test_the_warning_is_shown_once_per_role_not_once_for_the_run(tmp_path: Path) -> None:
    roles = ALL_RENAMED_ROLES
    output = _warn_in_a_loop(tmp_path, roles)
    assert output.count(_WARNING) == len(roles), output
    for role in roles:
        assert f"Rename them with the {role}_ prefix" in " ".join(output.split()), role


def test_the_warning_is_shown_once_for_each_host_in_the_run(tmp_path: Path) -> None:
    """run_once picks one host, so two hosts still give one message per role."""
    output = _warn_in_a_loop(tmp_path, ["ocp_cluster_installer"], hosts=("host-a", "host-b"))
    assert output.count(_WARNING) == 1, output


_ONE_HOST_ORDERS = {"first-clean": ("host-a", "host-b"), "first-has-it": ("host-b", "host-a")}


@pytest.fixture(scope="module")
def one_host_cases(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """One ansible-playbook start for the 56 role x host-order cases."""

    def build(work: Path) -> dict:
        cases = {
            f"one-{role}-{order}": {
                "role": role,
                "hosts": hosts,
                # Only host-b has the old name, whichever host comes first.
                "host_vars": {"host-b": {_first_old_name(role): "example"}},
                "loop": True,
            }
            for role in ALL_RENAMED_ROLES
            for order, hosts in _ONE_HOST_ORDERS.items()
        }
        return _run_cases(work, cases)

    return _batched(tmp_path_factory, "one-host", build)


@pytest.mark.parametrize("role", ALL_RENAMED_ROLES)
@pytest.mark.parametrize("hosts", [("host-a", "host-b"), ("host-b", "host-a")], ids=["first-clean", "first-has-it"])
def test_an_old_name_set_for_one_host_only_is_reported_once(
    one_host_cases: dict, role: str, hosts: tuple[str, ...]
) -> None:
    """run_once alone looks at the first host. The old name may be on any host of the play."""
    order = next(name for name, value in _ONE_HOST_ORDERS.items() if value == hosts)
    case = one_host_cases[f"one-{role}-{order}"]
    assert case["ok"], case["run"]
    output = case["output"]
    assert output.count(_WARNING) == 1, output
    assert _first_old_name(role) in output


def test_no_warning_when_no_host_has_an_old_name(tmp_path: Path) -> None:
    tasks = [
        {
            "ansible.builtin.include_role": {"name": role, "tasks_from": "deprecated-names.yaml", "public": True},
        }
        for role in ALL_RENAMED_ROLES
    ]
    result = _run(tmp_path, tasks, None, hosts=("host-a", "host-b"), host_vars={})
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert _WARNING not in output


@pytest.mark.parametrize("fact", ["_ocp_deprecations_warned", "_ocp_deprecated_names_found"])
def test_the_shared_facts_are_the_only_names_without_a_role_prefix(fact: str) -> None:
    """The two shared facts must stay in the deprecation tasks and nowhere else."""
    users = [
        str(path.relative_to(ROOT))
        for path in (ROOT / "collections").rglob("*")
        if path.is_file()
        and path.suffix in {".yaml", ".yml", ".j2"}
        and fact in path.read_text(encoding="utf-8")
    ]
    expected = sorted(f"collections/edge_host/roles/{role}/tasks/deprecated-names.yaml" for role in ALL_RENAMED_ROLES)
    assert sorted(users) == expected, users


def _tasks_in(node, parent_when=None):
    """Yield (task, inherited block when) walking Ansible `block` lists."""
    if isinstance(node, list):
        for item in node:
            yield from _tasks_in(item, parent_when)
        return
    if not isinstance(node, dict):
        return
    if "block" in node:
        block_when = node.get("when", parent_when)
        for item in node["block"]:
            yield from _tasks_in(item, block_when)
        return
    yield node, parent_when


def _role_task(role: str, filename: str, name: str) -> dict:
    """Return one task from a role file, copying a parent block `when` onto it."""
    path = EDGE_ROLES / role / "tasks" / filename
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    for task, block_when in _tasks_in(loaded):
        if task.get("name") != name:
            continue
        found = dict(task)
        if block_when is not None and "when" not in found:
            found["when"] = block_when
        return found
    raise KeyError(f"{role}/tasks/{filename}: task {name!r} not found")


def _set_fact_value(tmp: Path, role: str, task: dict, new: str, extra: dict):
    """Load role defaults, run one set_fact task, and return the new name as JSON."""
    out = tmp / "value.txt"
    tasks = [
        {
            "name": "Load the role defaults and run only the warning task",
            "ansible.builtin.include_role": {
                "name": role,
                "tasks_from": "deprecated-names.yaml",
                "public": True,
            },
        },
        task,
        {
            "ansible.builtin.copy": {
                "dest": str(out),
                "content": "{{ " + new + " | to_json }}",
                "mode": "0644",
            }
        },
    ]
    result = _run(tmp, tasks, extra)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    return json.loads(out.read_text(encoding="utf-8")), output


_PRE_INSTALL_NODES = [
    {"role": "master"},
    {"role": "master"},
    {"role": "master"},
    {"role": "worker"},
    {"role": "worker"},
]

_PRE_INSTALL_CONTEXT = {
    "ocp_cluster_pre_install_ocp_nodes": _PRE_INSTALL_NODES,
    # A path that does not exist, so a missing CA/SSH guard fails the lookup.
    "ocp_cluster_pre_install_ocp_config_staging_root_dir": "/no-such-ocp-config-staging",
}

_HUMMINGBIRD_CONTEXT = {
    "ocp_imageset_quay_db_container_image": "example.invalid/hi/postgresql:1",
    "ocp_imageset_quay_db_username": "quay",
    "ocp_imageset_quay_db_password": "dummy-password",
    "ocp_imageset_quay_db": "quay",
}

_VALKEY_CONTEXT = {
    "ocp_imageset_quay_redis_container_image": "example.invalid/valkey:1",
    "ocp_imageset_quay_redis_password": "dummy-password",
}

_LINGER_CONTEXT = {
    "ocp_imageset_quay_runtime_user": "linger",
    # Sibling keys in the same set_fact still take the else branch.
    "_quay_subuid_start": "100000",
}


# Each role-internal set_fact of a renamed (new) name from groups 1-2.
# Two names are set twice (Hummingbird/Valkey, then the linger ACL task).
_SET_FACT_OLD_NAME_PATHS = [
    (
        "pre-install-worker-replica",
        "ocp_cluster_pre_install",
        "ocp-install-config.yaml",
        "Count the number of replicas for cluster worker nodes",
        "ocp_pre_install_ocp_worker_replica_count",
        "ocp_cluster_pre_install_ocp_worker_replica_count",
        _PRE_INSTALL_CONTEXT,
    ),
    (
        "pre-install-master-replica",
        "ocp_cluster_pre_install",
        "ocp-install-config.yaml",
        "Count the number of replicas for cluster master nodes",
        "ocp_pre_install_ocp_master_replica_count",
        "ocp_cluster_pre_install_ocp_master_replica_count",
        _PRE_INSTALL_CONTEXT,
    ),
    (
        "pre-install-ca-cert",
        "ocp_cluster_pre_install",
        "ocp-install-config.yaml",
        "Fetch CA Certificate from Configuration Staging Directory",
        "ocp_pre_install_ca_cert_contents",
        "ocp_cluster_pre_install_ca_cert_contents",
        _PRE_INSTALL_CONTEXT,
    ),
    (
        "pre-install-ssh-key",
        "ocp_cluster_pre_install",
        "ocp-install-config.yaml",
        "Fetch SSH Key from Configuration Staging Directory",
        "ocp_pre_install_ssh_key_contents",
        "ocp_cluster_pre_install_ssh_key_contents",
        _PRE_INSTALL_CONTEXT,
    ),
    (
        "hummingbird-quay_db_env",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_env",
        "ocp_imageset_quay_db_env",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "hummingbird-quay_db_volume_path",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_volume_path",
        "ocp_imageset_quay_db_volume_path",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "hummingbird-quay_db_acl_user",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_acl_user",
        "ocp_imageset_quay_db_acl_user",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "hummingbird-quay_db_acl_permissions",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_acl_permissions",
        "ocp_imageset_quay_db_acl_permissions",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "hummingbird-quay_db_dir_owner",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_dir_owner",
        "ocp_imageset_quay_db_dir_owner",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "hummingbird-quay_db_dir_group",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_dir_group",
        "ocp_imageset_quay_db_dir_group",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "hummingbird-quay_db_dir_mode",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_dir_mode",
        "ocp_imageset_quay_db_dir_mode",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "hummingbird-quay_db_psql_user",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
        "quay_db_psql_user",
        "ocp_imageset_quay_db_psql_user",
        _HUMMINGBIRD_CONTEXT,
    ),
    (
        "valkey-quay_redis_volume_path",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Valkey contract",
        "quay_redis_volume_path",
        "ocp_imageset_quay_redis_volume_path",
        _VALKEY_CONTEXT,
    ),
    (
        "valkey-quay_redis_acl_user",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Valkey contract",
        "quay_redis_acl_user",
        "ocp_imageset_quay_redis_acl_user",
        _VALKEY_CONTEXT,
    ),
    (
        "linger-quay_db_acl_user",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Use host uids for the linger account ACLs",
        "quay_db_acl_user",
        "ocp_imageset_quay_db_acl_user",
        _LINGER_CONTEXT,
    ),
    (
        "linger-quay_redis_acl_user",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Use host uids for the linger account ACLs",
        "quay_redis_acl_user",
        "ocp_imageset_quay_redis_acl_user",
        _LINGER_CONTEXT,
    ),
    (
        "linger-quay_app_acl_user",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Use host uids for the linger account ACLs",
        "quay_app_acl_user",
        "ocp_imageset_quay_app_acl_user",
        _LINGER_CONTEXT,
    ),
    (
        "linger-quay_podman_executable",
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Use host uids for the linger account ACLs",
        "quay_podman_executable",
        "ocp_imageset_quay_podman_executable",
        _LINGER_CONTEXT,
    ),
]
assert len(_SET_FACT_OLD_NAME_PATHS) == 18
assert len({p[0] for p in _SET_FACT_OLD_NAME_PATHS}) == 18


@pytest.mark.parametrize(
    "role, filename, task_name, old, new, context",
    [path[1:] for path in _SET_FACT_OLD_NAME_PATHS],
    ids=[path[0] for path in _SET_FACT_OLD_NAME_PATHS],
)
def test_set_fact_of_a_renamed_name_keeps_an_extra_var_old_name(
    tmp_path: Path,
    role: str,
    filename: str,
    task_name: str,
    old: str,
    new: str,
    context: dict,
) -> None:
    """A set_fact of the new name must not override `-e old` (base behavior)."""
    task = _role_task(role, filename, task_name)
    extra = {**context, old: f"OLD<{old}>"}
    value, _ = _set_fact_value(tmp_path, role, task, new, extra)
    assert value == f"OLD<{old}>"


def test_set_fact_else_branches_still_run_when_the_old_name_is_unset(tmp_path: Path) -> None:
    """Guards must not skip the computed value when `-e old` is absent."""
    worker_task = _role_task(
        "ocp_cluster_pre_install",
        "ocp-install-config.yaml",
        "Count the number of replicas for cluster worker nodes",
    )
    worker_dir = tmp_path / "worker"
    worker_dir.mkdir()
    value, _ = _set_fact_value(
        worker_dir,
        "ocp_cluster_pre_install",
        worker_task,
        "ocp_cluster_pre_install_ocp_worker_replica_count",
        _PRE_INSTALL_CONTEXT,
    )
    assert str(value) == "2"

    volume_task = _role_task(
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Select the Hummingbird PostgreSQL contract",
    )
    volume_dir = tmp_path / "volume"
    volume_dir.mkdir()
    value, _ = _set_fact_value(
        volume_dir,
        "ocp_imageset_quay",
        volume_task,
        "ocp_imageset_quay_db_volume_path",
        _HUMMINGBIRD_CONTEXT,
    )
    assert value == "/var/lib/postgresql/data"

    linger_task = _role_task(
        "ocp_imageset_quay",
        "install-quay.yaml",
        "Use host uids for the linger account ACLs",
    )
    linger_dir = tmp_path / "linger"
    linger_dir.mkdir()
    value, _ = _set_fact_value(
        linger_dir,
        "ocp_imageset_quay",
        linger_task,
        "ocp_imageset_quay_podman_executable",
        _LINGER_CONTEXT,
    )
    assert value == "/usr/bin/podman"
    linger_acl_dir = tmp_path / "linger-acl"
    linger_acl_dir.mkdir()
    value, _ = _set_fact_value(
        linger_acl_dir,
        "ocp_imageset_quay",
        linger_task,
        "ocp_imageset_quay_db_acl_user",
        _LINGER_CONTEXT,
    )
    # default quay_db_acl_user is "26"; host uid = 100000 + 26 - 1
    assert str(value) == "100025"


def test_removing_one_set_fact_old_name_guard_lets_the_computed_value_win(tmp_path: Path) -> None:
    """Mutation: without the guard, `-e old` is overwritten by the set_fact."""
    task = _role_task(
        "ocp_cluster_pre_install",
        "ocp-install-config.yaml",
        "Count the number of replicas for cluster worker nodes",
    )
    task["ansible.builtin.set_fact"] = dict(task["ansible.builtin.set_fact"])
    task["ansible.builtin.set_fact"]["ocp_cluster_pre_install_ocp_worker_replica_count"] = (
        "{{ ocp_cluster_pre_install_ocp_nodes | selectattr('role', 'equalto', 'worker') | list | length }}"
    )
    old = "ocp_pre_install_ocp_worker_replica_count"
    value, _ = _set_fact_value(
        tmp_path,
        "ocp_cluster_pre_install",
        task,
        "ocp_cluster_pre_install_ocp_worker_replica_count",
        {**_PRE_INSTALL_CONTEXT, old: f"OLD<{old}>"},
    )
    assert value != f"OLD<{old}>"
    assert str(value) == "2"
