"""ocp_cluster_admin_user against a fake oc and a fake htpasswd.

Nothing here reaches a cluster. Names and addresses are examples.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
EDGE = ROOT / "collections" / "edge_host"
ROLE = EDGE / "roles" / "ocp_cluster_admin_user"
PLAYBOOK = EDGE / "playbooks" / "ocp-cluster-admin-user.yaml"
STEP04 = EDGE / "playbooks" / "ocp-postinstall-config.yaml"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ocp_bcrypt_compat  # noqa: E402

pytestmark = pytest.mark.skipif(
    not ocp_bcrypt_compat.AVAILABLE,
    reason="the test stubs need the bcrypt package or the crypt module (removed in Python 3.13)",
)
PASSWORD = "example-shared-password"
OTHER_PASSWORD = "example-rotated-password"
INGRESS_CA = "-----BEGIN CERTIFICATE-----\nINGRESS-EXAMPLE\n-----END CERTIFICATE-----"
API_CA = "-----BEGIN CERTIFICATE-----\nAPI-EXAMPLE\n-----END CERTIFICATE-----"
LDAP_IDP = {
    "name": "example-ldap",
    "mappingMethod": "claim",
    "type": "LDAP",
    "ldap": {"url": "ldaps://ldap.example.internal/ou=people?uid"},
}


def _load_filter():
    path = ROLE / "filter_plugins" / "ocp_cluster_admin_user.py"
    spec = importlib.util.spec_from_file_location("ocp_cluster_admin_user_filters", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FILTER = _load_filter()
IDP = {
    "name": "ocpadmin-htpasswd",
    "mappingMethod": "claim",
    "type": "HTPasswd",
    "htpasswd": {"fileData": {"name": "htpass-secret-ocpadmin"}},
}


def _walk_tasks(node):
    if isinstance(node, list):
        for item in node:
            yield from _walk_tasks(item)
    elif isinstance(node, dict):
        if "name" in node and not {"block", "rescue", "always"} & node.keys():
            yield node
        for key in ("block", "rescue", "always"):
            if key in node:
                yield from _walk_tasks(node[key])


def _role_tasks():
    found = []
    for path in sorted((ROLE / "tasks").glob("*.yaml")):
        for task in _walk_tasks(yaml.safe_load(path.read_text(encoding="utf-8"))):
            found.append((path.name, task))
    return found


def _apply(doc, ops):
    """Apply the JSON-patch subset the role emits, as the API server would."""
    for op in ops:
        parts = [p for p in op["path"].split("/") if p]
        node = doc
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        last = parts[-1]
        if op["op"] == "test":
            actual = node[int(last)] if isinstance(node, list) else node[last]
            assert actual == op["value"]
        elif isinstance(node, list):
            if op["op"] == "add":
                node.append(op["value"]) if last == "-" else node.insert(int(last), op["value"])
            else:
                node[int(last)] = op["value"]
        else:
            node[last] = op["value"]
    return doc


# ---------------------------------------------------------------- defaults


def test_flag_and_defaults():
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yaml").read_text(encoding="utf-8"))
    assert defaults["ocp_cluster_admin_user_enabled"] is True
    assert defaults["ocp_cluster_admin_user_name"] == "ocpadmin"
    assert defaults["ocp_cluster_admin_user_secret_name"] == "htpass-secret-ocpadmin"
    assert defaults["ocp_cluster_admin_user_clusterrolebinding_name"] == "ocpadmin-cluster-admin"
    assert defaults["ocp_cluster_admin_user_password"] == ""
    assert defaults["ocp_cluster_admin_user_password_command"] == "/usr/local/sbin/site-vault-id"
    assert defaults["ocp_cluster_admin_user_login_verify_tls"] is True
    # No site value is a default. The install dir is an input.
    assert defaults["ocp_cluster_admin_user_ocp_install_dir"] == ""


def test_every_default_is_prefixed_and_documented():
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yaml").read_text(encoding="utf-8"))
    spec = yaml.safe_load((ROLE / "meta" / "argument_specs.yaml").read_text(encoding="utf-8"))
    options = spec["argument_specs"]["main"]["options"]
    assert set(defaults) == set(options)
    for name, option in options.items():
        assert name.startswith("ocp_cluster_admin_user_")
        assert option["description"]
        if "default" in option:
            assert option["default"] == defaults[name], name
    assert options["ocp_cluster_admin_user_password"]["no_log"] is True
    readme = (ROLE / "README.md").read_text(encoding="utf-8")
    for name in defaults:
        assert f"`{name}`" in readme, name


def test_the_password_comes_from_the_vault_id_client_not_the_shredded_secret():
    for path in ROLE.rglob("*"):
        if path.is_file() and path.suffix in {".yaml", ".yml"}:
            text = path.read_text(encoding="utf-8")
            # Comments and messages may say the file is shredded. No task reads it.
            for task_text in re.findall(r"^\s+(?:path|src|dest|cmd|argv|content):.*$", text, re.M):
                assert "/root/.edge-secret" not in task_text, path


def test_hard_dependency_is_in_the_kickstart_package_list():
    """htpasswd ships in httpd-tools, which the kickstart's httpd package requires."""
    ks = (ROOT / "payload" / "ks.cfg").read_text(encoding="utf-8")
    packages = ks.split("%packages", 1)[1].split("%end", 1)[0].split()
    assert "httpd" in packages


# ------------------------------------------------------------------ filter


def test_filter_adds_to_an_absent_list():
    assert FILTER.ocp_cluster_admin_user_idp_patch(None, IDP) == [
        {"op": "add", "path": "/spec/identityProviders", "value": [IDP]}
    ]


def test_filter_appends_and_keeps_other_providers():
    existing = [LDAP_IDP]
    ops = FILTER.ocp_cluster_admin_user_idp_patch(existing, IDP)
    result = _apply({"spec": {"identityProviders": json.loads(json.dumps(existing))}}, ops)
    assert result["spec"]["identityProviders"] == [LDAP_IDP, IDP]
    assert all(op["path"] != "/spec/identityProviders" for op in ops)


def test_filter_appends_to_an_empty_list():
    ops = FILTER.ocp_cluster_admin_user_idp_patch([], IDP)
    assert _apply({"spec": {"identityProviders": []}}, ops)["spec"]["identityProviders"] == [IDP]


def test_filter_replaces_only_its_own_entry_in_place():
    stale = dict(IDP, mappingMethod="add")
    other = dict(LDAP_IDP, name="example-other")
    existing = [LDAP_IDP, stale, other]
    ops = FILTER.ocp_cluster_admin_user_idp_patch(existing, IDP)
    assert ops[0] == {"op": "test", "path": "/spec/identityProviders/1/name", "value": IDP["name"]}
    result = _apply({"spec": {"identityProviders": json.loads(json.dumps(existing))}}, ops)
    assert result["spec"]["identityProviders"] == [LDAP_IDP, IDP, other]


def test_filter_reports_no_change_when_identical():
    assert FILTER.ocp_cluster_admin_user_idp_patch([LDAP_IDP, dict(IDP)], IDP) == []


def test_filter_refuses_bad_input():
    with pytest.raises(Exception, match="must be a list"):
        FILTER.ocp_cluster_admin_user_idp_patch({"name": "x"}, IDP)
    with pytest.raises(Exception, match="non-empty name"):
        FILTER.ocp_cluster_admin_user_idp_patch([], {"type": "HTPasswd"})


# ----------------------------------------------------------------- no_log

SECRET_TOKENS = (
    "ocp_cluster_admin_user_password",
    "_ocp_cluster_admin_user_pw_read",
    "_ocp_cluster_admin_user_secret_",
    "_ocp_cluster_admin_user_verify_file",
)
NON_SECRET_TEXT = ("ocp_cluster_admin_user_password_command",)


def _secret_tasks_without_no_log(tasks):
    missing = []
    for filename, task in tasks:
        text = yaml.safe_dump(task)
        for name in NON_SECRET_TEXT:
            text = text.replace(name, "allowed")
        if any(token in text for token in SECRET_TOKENS) and task.get("no_log") is not True:
            # The temp file path alone is not secret. Only a task that also names
            # the hash or the password must hide it.
            if "_verify_file" in text and not any(
                t in text for t in SECRET_TOKENS if t != "_ocp_cluster_admin_user_verify_file"
            ):
                continue
            missing.append(f"{filename}: {task['name']}")
    return missing


def test_every_task_that_touches_the_password_or_hash_sets_no_log():
    tasks = _role_tasks()
    assert len(tasks) > 20
    assert _secret_tasks_without_no_log(tasks) == []
    # The password must be read, hashed, checked, written and used to log in
    # by tasks that are all hidden.
    hidden = {task["name"] for _, task in tasks if task.get("no_log") is True}
    for expected in (
        "Read the shared password with the vault-id client",
        "Keep the password for the rest of the run",
        "Hash the password with bcrypt",
        "Verify the password against the stored hash",
        "Create the htpasswd secret",
        "Replace the htpasswd secret",
        "Sign in as the new user",
    ):
        assert expected in hidden


def test_the_no_log_check_fails_when_no_log_is_dropped():
    tasks = _role_tasks()
    mutated = []
    for filename, task in tasks:
        task = dict(task)
        if task["name"] == "Hash the password with bcrypt":
            task.pop("no_log")
        mutated.append((filename, task))
    assert _secret_tasks_without_no_log(mutated) == ["state.yaml: Hash the password with bcrypt"]


def test_repo_secret_checker_covers_the_new_role():
    path = ROOT / "scripts" / "check-secret-no-log.py"
    spec = importlib.util.spec_from_file_location("check_secret_no_log", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for needle in ("ocp_cluster_admin_user_password", "_ocp_cluster_admin_user_secret_"):
        assert needle in module.NEEDLES
    failures: list[str] = []
    module.consider(
        {"name": "Show it", "ansible.builtin.debug": {"var": "_ocp_cluster_admin_user_password"}},
        "role.yml",
        failures,
    )
    assert failures
    failures = []
    module.consider(
        {
            "name": "Read the client",
            "ansible.builtin.command": {"cmd": "{{ ocp_cluster_admin_user_password_command }}"},
        },
        "role.yml",
        failures,
    )
    assert failures == []


# ---------------------------------------------------------------- harness


def _tool(path: Path, body: str) -> Path:
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


class Lab:
    """One fake cluster, one fake oc, and the inventory that points at them."""

    def __init__(self, tmp_path: Path, seed: dict | None = None, password_cmd: str | None = None):
        self.tmp = tmp_path
        self.install = tmp_path / "install"
        (self.install / "auth").mkdir(parents=True)
        (self.install / "auth" / "kubeconfig").write_text("example\n", encoding="utf-8")
        (self.install / "auth" / "kubeadmin-password").write_text("example\n", encoding="utf-8")
        self.state_file = tmp_path / "cluster.json"
        self.log_file = tmp_path / "oc.log"
        self.log_file.write_text("", encoding="utf-8")
        state = {
            "server": "https://api.example.internal:6443",
            "console": "https://console-openshift-console.apps.example.internal",
            "ingress_ca": INGRESS_CA,
            "api_ca_text": API_CA,
            "api_ca_b64": base64.b64encode(API_CA.encode()).decode(),
            "operator": {},
            "oauth": {"spec": {}},
            "secrets": {},
            "crbs": {},
            "mutations": 0,
        }
        if seed:
            state.update(seed)
        self.state_file.write_text(json.dumps(state), encoding="utf-8")
        python = sys.executable
        self.oc = _tool(tmp_path / "oc", f'exec {python} {HERE / "ocp_oc_stub.py"} "$@"')
        self.htpasswd = _tool(tmp_path / "htpasswd", f'exec {python} {HERE / "ocp_htpasswd_stub.py"} "$@"')
        self.vault_id = _tool(tmp_path / "vault-id", password_cmd or f"echo {PASSWORD}")
        self.inventory = tmp_path / "hosts.yml"
        self.inventory.write_text(
            yaml.safe_dump(
                {
                    "all": {
                        "children": {
                            "edge_mirror_registry": {
                                "hosts": {
                                    "edge.example.internal": {
                                        "ansible_connection": "local",
                                        "ansible_become": False,
                                        "ansible_python_interpreter": sys.executable,
                                    }
                                }
                            }
                        }
                    }
                }
            ),
            encoding="utf-8",
        )

    def values(self, **extra):
        values = {
            "ocp_cluster_admin_user_ocp_install_dir": str(self.install),
            "ocp_cluster_admin_user_oc_path": str(self.oc),
            "ocp_cluster_admin_user_htpasswd_path": str(self.htpasswd),
            "ocp_cluster_admin_user_password_command": str(self.vault_id),
            "ocp_cluster_admin_user_bcrypt_cost": 4,
            "ocp_cluster_admin_user_wait_retries": 5,
            "ocp_cluster_admin_user_wait_delay": 0,
            "ocp_cluster_admin_user_login_retries": 3,
            "ocp_cluster_admin_user_login_delay": 0,
        }
        values.update(extra)
        return {k: v for k, v in values.items() if v is not None}

    def run(self, playbook=PLAYBOOK, check=False, verbose=False, cwd=None, config=None, roles_path=None, **extra):
        extra_file = self.tmp / f"extra-{len(list(self.tmp.glob('extra-*.yml')))}.yml"
        extra_file.write_text(yaml.safe_dump(self.values(**extra)), encoding="utf-8")
        command = [
            _playbook_bin(),
            "-i",
            str(self.inventory),
            str(playbook),
            "-e",
            f"@{extra_file}",
        ]
        if check:
            command.append("--check")
        if verbose:
            command.append("-vvv")
        env = os.environ.copy()
        env["OC_STUB_STATE"] = str(self.state_file)
        env["OC_STUB_LOG"] = str(self.log_file)
        env["ANSIBLE_CONFIG"] = str(config or ROOT / "ansible.cfg")
        if roles_path is None:
            env["ANSIBLE_ROLES_PATH"] = str(EDGE / "roles")
        elif roles_path:
            env["ANSIBLE_ROLES_PATH"] = roles_path
        else:
            env.pop("ANSIBLE_ROLES_PATH", None)
        env["ANSIBLE_FORCE_COLOR"] = "0"
        env["ANSIBLE_DEPRECATION_WARNINGS"] = "False"
        env["ANSIBLE_LOCAL_TEMP"] = str(self.tmp / "ansible-tmp")
        env["ANSIBLE_REMOTE_TEMP"] = str(self.tmp / "ansible-tmp")
        env["TMPDIR"] = str(self.tmp / "scratch")
        (self.tmp / "scratch").mkdir(exist_ok=True)
        result = subprocess.run(
            command, cwd=str(cwd or ROOT), env=env, text=True, capture_output=True, check=False
        )
        result.output = result.stdout + result.stderr
        return result

    @property
    def state(self):
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    @property
    def calls(self):
        return [json.loads(line) for line in self.log_file.read_text(encoding="utf-8").splitlines()]

    def leftovers(self):
        scratch = self.tmp / "scratch"
        return sorted(p.name for p in scratch.iterdir() if p.name.startswith("ocpadmin-"))


def _playbook_bin():
    found = shutil.which("ansible-playbook")
    return found or str(Path(sys.executable).with_name("ansible-playbook"))


def _recap(output):
    matches = re.findall(r"ok=(\d+)\s+changed=(\d+)\s+unreachable=(\d+)\s+failed=(\d+)", output)
    assert matches, output
    ok, changed, unreachable, failed = (int(x) for x in matches[-1])
    return {"changed": changed, "failed": failed, "unreachable": unreachable}


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path)


# ------------------------------------------------------------------- runs


def test_first_run_creates_everything_and_second_run_changes_nothing(lab):
    lab.state_file.write_text(
        json.dumps(
            {**lab.state, "oauth": {"spec": {"identityProviders": [LDAP_IDP]}}, "operator": {"rollout_polls": 2}}
        ),
        encoding="utf-8",
    )
    first = lab.run(verbose=True)
    assert first.returncode == 0, first.output
    assert _recap(first.output)["changed"] == 3, first.output
    state = lab.state
    # The other identity provider stayed, and ours was appended.
    providers = state["oauth"]["spec"]["identityProviders"]
    assert providers == [LDAP_IDP, IDP]
    assert state["crbs"]["ocpadmin-cluster-admin"]["roleRef"]["name"] == "cluster-admin"
    assert state["crbs"]["ocpadmin-cluster-admin"]["subjects"][0]["name"] == "ocpadmin"
    line = base64.b64decode(state["secrets"]["htpass-secret-ocpadmin"]["data"]["htpasswd"]).decode()
    assert line.startswith("ocpadmin:$2")
    assert PASSWORD not in line
    assert state["secrets"]["htpass-secret-ocpadmin"]["metadata"]["namespace"] == "openshift-config"
    # The secret went in before the provider that names it.
    verbs = [c for c in lab.calls if c[0] in ("create", "replace", "patch")]
    assert [c[0] for c in verbs] == ["create", "patch", "create"]
    # The role waited for the rollout to settle after the change, then signed in once.
    assert any(c[0] == "login" for c in lab.calls)
    assert any(c[:2] == ["auth", "can-i"] for c in lab.calls)
    # The password never appears in output, even at -vvv, nor on any oc command line.
    assert PASSWORD not in first.output
    assert not any(PASSWORD in " ".join(c) for c in lab.calls)
    assert lab.leftovers() == []
    # End-of-run message.
    assert "https://console-openshift-console.apps.example.internal" in first.output
    assert "Username: ocpadmin (cluster-admin)" in first.output
    assert "shared edge password" in first.output
    assert str(lab.install / "auth" / "kubeadmin-password") in first.output
    assert str(lab.install / "auth" / "kubeconfig") in first.output

    mutations = state["mutations"]
    second = lab.run(verbose=True)
    assert second.returncode == 0, second.output
    assert _recap(second.output)["changed"] == 0, second.output
    assert lab.state["mutations"] == mutations
    assert PASSWORD not in second.output
    # Verification still signs in on the second run.
    assert sum(1 for c in lab.calls if c[0] == "login") == 2
    assert lab.leftovers() == []


def test_the_flag_false_skips_every_task(lab):
    result = lab.run(ocp_cluster_admin_user_enabled=False)
    assert result.returncode == 0, result.output
    assert "ocp_cluster_admin_user_enabled is false" in result.output
    assert lab.calls == []
    assert _recap(result.output)["changed"] == 0


def test_a_changed_password_rotates_the_hash_once(lab):
    assert lab.run().returncode == 0
    _tool(lab.vault_id, f"echo {OTHER_PASSWORD}")
    rotated = lab.run()
    assert rotated.returncode == 0, rotated.output
    assert _recap(rotated.output)["changed"] == 1
    assert [c[0] for c in lab.calls].count("replace") == 1
    assert [c[0] for c in lab.calls].count("patch") == 1
    again = lab.run()
    assert _recap(again.output)["changed"] == 0


def test_check_mode_reports_and_writes_nothing(lab):
    result = lab.run(check=True)
    assert result.returncode == 0, result.output
    assert "Would change: the htpasswd secret htpass-secret-ocpadmin; the OAuth identity provider ocpadmin-htpasswd" in (
        result.output.replace("\n", " ")
    )
    assert lab.state["mutations"] == 0
    assert not any(c[0] in ("create", "replace", "patch", "login") for c in lab.calls)
    assert lab.leftovers() == []


def test_check_mode_after_a_real_run_reports_no_change(lab):
    assert lab.run().returncode == 0
    checked = lab.run(check=True)
    assert checked.returncode == 0, checked.output
    assert _recap(checked.output)["changed"] == 0
    assert "Would change" not in checked.output


def test_an_existing_role_binding_missing_the_user_gets_a_patch(lab):
    lab.state_file.write_text(
        json.dumps(
            {
                **lab.state,
                "crbs": {
                    "ocpadmin-cluster-admin": {
                        "metadata": {"name": "ocpadmin-cluster-admin"},
                        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "cluster-admin"},
                        "subjects": [{"apiGroup": "rbac.authorization.k8s.io", "kind": "User", "name": "someone-else"}],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    result = lab.run()
    assert result.returncode == 0, result.output
    names = [s["name"] for s in lab.state["crbs"]["ocpadmin-cluster-admin"]["subjects"]]
    assert names == ["someone-else", "ocpadmin"]


def test_a_role_binding_for_another_role_stops_before_any_change(lab):
    lab.state_file.write_text(
        json.dumps(
            {
                **lab.state,
                "crbs": {
                    "ocpadmin-cluster-admin": {
                        "metadata": {"name": "ocpadmin-cluster-admin"},
                        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "view"},
                        "subjects": [],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    result = lab.run()
    assert result.returncode != 0
    assert "grants a role other than cluster-admin" in result.output
    assert lab.state["mutations"] == 0


def test_the_operator_wait_is_bounded_and_fails_clearly(lab):
    lab.state_file.write_text(
        json.dumps({**lab.state, "operator": {"unavailable_polls": 99}}), encoding="utf-8"
    )
    result = lab.run()
    assert result.returncode != 0
    assert "authentication cluster operator was not ready after" in result.output
    assert lab.state["mutations"] == 0
    # wait_retries 5 means the first try plus five retries.
    assert sum(1 for c in lab.calls if c[:2] == ["get", "clusteroperator"]) == 6


def test_the_operator_wait_succeeds_after_a_few_polls(lab):
    lab.state_file.write_text(
        json.dumps({**lab.state, "operator": {"unavailable_polls": 3}}), encoding="utf-8"
    )
    result = lab.run()
    assert result.returncode == 0, result.output


def test_login_retries_then_succeeds(lab):
    lab.state_file.write_text(json.dumps({**lab.state, "login_failures": 2}), encoding="utf-8")
    result = lab.run()
    assert result.returncode == 0, result.output
    assert sum(1 for c in lab.calls if c[0] == "login") == 3


def test_a_login_that_never_works_fails_with_a_readable_message(lab):
    lab.state_file.write_text(json.dumps({**lab.state, "login_failures": 99}), encoding="utf-8")
    result = lab.run()
    assert result.returncode != 0
    assert "oc login as ocpadmin failed after 4 tries" in result.output
    assert PASSWORD not in result.output
    assert lab.leftovers() == []


def test_the_login_uses_the_ca_bundle_unless_tls_verification_is_off(lab):
    result = lab.run()
    assert result.returncode == 0, result.output
    login = next(c for c in lab.calls if c[0] == "login")
    assert "--certificate-authority" in login
    assert "--insecure-skip-tls-verify=true" not in login
    other = Lab(lab.tmp / "second")  # fresh cluster
    off = other.run(ocp_cluster_admin_user_login_verify_tls=False)
    assert off.returncode == 0, off.output
    login = next(c for c in other.calls if c[0] == "login")
    assert "--insecure-skip-tls-verify=true" in login
    assert "--certificate-authority" not in login


def test_an_unreadable_password_fails_before_any_cluster_call(tmp_path):
    lab = Lab(tmp_path, password_cmd="echo 'No shared password. Re-run on a terminal.' >&2; exit 1")
    result = lab.run()
    assert result.returncode != 0
    assert "The shared edge password could not be read" in result.output
    assert "exited 1" in result.output
    assert "first-boot password file is shredded" in result.output
    assert lab.calls == []


def test_a_password_variable_skips_the_client(lab):
    lab.vault_id.unlink()
    result = lab.run(ocp_cluster_admin_user_password=PASSWORD)
    assert result.returncode == 0, result.output
    assert PASSWORD not in result.output


def test_missing_kubeconfig_tools_and_dir_fail_with_a_plain_message(lab):
    (lab.install / "auth" / "kubeconfig").unlink()
    result = lab.run()
    assert result.returncode != 0
    assert "Missing prerequisite" in result.output
    assert "httpd-tools" in result.output
    assert lab.calls == []
    nothing = lab.run(ocp_cluster_admin_user_ocp_install_dir="")
    assert nothing.returncode != 0
    assert "Set ocp_cluster_admin_user_ocp_install_dir" in nothing.output


def test_a_kubeconfig_the_user_cannot_read_stops_with_the_root_only_hint(lab):
    kubeconfig = lab.install / "auth" / "kubeconfig"
    kubeconfig.chmod(0o000)
    try:
        if os.access(kubeconfig, os.R_OK):
            pytest.skip("running as root, so a 0000 file is still readable")
        result = lab.run()
    finally:
        kubeconfig.chmod(0o600)
    assert result.returncode != 0
    assert "readable by the user running" in result.output
    assert "directory 0700, files 0600" in result.output
    assert lab.calls == []


def test_the_kubeconfig_path_is_a_variable_and_no_uid_is_assumed(lab):
    other = lab.tmp / "elsewhere" / "kubeconfig"
    other.parent.mkdir()
    other.write_text("example\n", encoding="utf-8")
    (lab.install / "auth" / "kubeconfig").unlink()
    result = lab.run(ocp_cluster_admin_user_kubeconfig=str(other))
    assert result.returncode == 0, result.output
    for path in ROLE.rglob("*"):
        if path.is_file() and path.suffix in {".yaml", ".yml", ".md", ".py"}:
            text = path.read_text(encoding="utf-8")
            assert "10001" not in text, path
            if path.suffix in {".yaml", ".yml"}:
                assert not re.search(r"^\s*(?:owner|group):|chown", text, re.M), path


def test_a_missing_htpasswd_stops_before_any_cluster_call(lab):
    result = lab.run(ocp_cluster_admin_user_htpasswd_path=str(lab.tmp / "no-such-htpasswd"))
    assert result.returncode != 0
    assert "htpasswd must be executable" in result.output
    assert lab.calls == []


# --------------------------------------------------------------- playbooks


def test_playbooks_pass_a_syntax_check():
    env = os.environ.copy()
    env["ANSIBLE_ROLES_PATH"] = str(EDGE / "roles")
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    for play in (PLAYBOOK, STEP04):
        result = subprocess.run(
            [_playbook_bin(), "--syntax-check", "-i", "localhost,", str(play)],
            cwd=str(ROOT),
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr


def test_step_04_calls_the_role_after_post_install_behind_the_flag():
    play = yaml.safe_load(STEP04.read_text(encoding="utf-8"))[0]
    key = "ansible.builtin.include_role"
    roles = [t[key]["name"] for t in play["tasks"] if key in t]
    assert roles == ["ocp_cluster_post_install", "ocp_cluster_admin_user"]
    call = play["tasks"][-1]
    assert call["when"] == "ocp_cluster_admin_user_enabled | default(true) | bool"
    # The call passes no role param, so inventory can set the install directory.
    assert "vars" not in call



def test_the_install_complete_hook_needs_only_three_inputs():
    """A future install play can include the role with the install dir alone."""
    spec = yaml.safe_load((ROLE / "meta" / "argument_specs.yaml").read_text(encoding="utf-8"))
    options = spec["argument_specs"]["main"]["options"]
    required = [name for name, option in options.items() if option.get("required")]
    assert required == []
    readme = (ROLE / "README.md").read_text(encoding="utf-8")
    assert "openshift-install agent wait-for install-complete" in readme


def test_no_site_values_or_boot_files_are_touched():
    for path in ROLE.rglob("*"):
        if path.is_file() and path.suffix in {".yaml", ".yml", ".md", ".py"}:
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"\b(?:10|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d+\.\d+\b", text), path


def test_staged_layout_runs_the_role(lab, tmp_path):
    dest = tmp_path / "oem"
    dest.mkdir()
    staged = subprocess.run(
        ["bash", str(ROOT / "scripts" / "stage-drive-payload.sh"), str(ROOT), str(dest)],
        check=False,
        text=True,
        capture_output=True,
    )
    assert staged.returncode == 0, staged.stdout + staged.stderr
    role = dest / "ansible" / "roles" / "ocp_cluster_admin_user"
    for relative in (
        "tasks/main.yaml",
        "defaults/main.yaml",
        "meta/argument_specs.yaml",
        "filter_plugins/ocp_cluster_admin_user.py",
        "README.md",
    ):
        assert (role / relative).is_file(), relative
    play = dest / "ansible" / "playbooks" / "ocp-cluster-admin-user.yaml"
    assert play.is_file()
    result = lab.run(
        playbook=play,
        cwd=dest / "ansible",
        config=dest / "ansible" / "ansible.cfg",
        roles_path="",
    )
    assert result.returncode == 0, result.output
    assert _recap(result.output)["changed"] == 3
    assert lab.state["crbs"]["ocpadmin-cluster-admin"]


@pytest.mark.skipif(shutil.which("htpasswd") is None, reason="needs the real htpasswd (httpd-tools or apache2-utils)")
def test_the_real_htpasswd_accepts_the_role_arguments(tmp_path):
    hashed = subprocess.run(
        ["htpasswd", "-n", "-i", "-B", "-C", "4", "ocpadmin"],
        input=f"{PASSWORD}\n",
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()
    assert re.match(r"^ocpadmin:\$2[aby]\$04\$", hashed)
    path = tmp_path / "htpasswd"
    path.write_text(hashed + "\n", encoding="utf-8")
    path.chmod(0o600)
    right = subprocess.run(
        ["htpasswd", "-v", "-i", str(path), "ocpadmin"], input=f"{PASSWORD}\n", text=True, capture_output=True
    )
    wrong = subprocess.run(
        ["htpasswd", "-v", "-i", str(path), "ocpadmin"], input="not-it\n", text=True, capture_output=True
    )
    assert right.returncode == 0
    assert wrong.returncode != 0


@pytest.mark.skipif(shutil.which("htpasswd") is None, reason="needs the real htpasswd (httpd-tools or apache2-utils)")
def test_a_full_run_and_a_rerun_with_the_real_htpasswd(lab):
    real = shutil.which("htpasswd")
    first = lab.run(ocp_cluster_admin_user_htpasswd_path=real)
    assert first.returncode == 0, first.output
    assert _recap(first.output)["changed"] == 3
    second = lab.run(ocp_cluster_admin_user_htpasswd_path=real)
    assert second.returncode == 0, second.output
    assert _recap(second.output)["changed"] == 0


# ------------------------------------------------------- B1: resourceVersion


def test_rotation_sends_the_resource_version_that_was_read(lab):
    assert lab.run().returncode == 0
    stored_rv = lab.state["secrets"]["htpass-secret-ocpadmin"]["metadata"]["resourceVersion"]
    _tool(lab.vault_id, f"echo {OTHER_PASSWORD}")
    rotated = lab.run()
    assert rotated.returncode == 0, rotated.output
    assert _recap(rotated.output)["changed"] == 1
    # The stub refuses a replace without resourceVersion, so success proves it was sent.
    assert lab.state["secrets"]["htpass-secret-ocpadmin"]["metadata"]["resourceVersion"] != stored_rv
    again = lab.run()
    assert _recap(again.output)["changed"] == 0, again.output


def _stub_env(lab):
    env = os.environ.copy()
    env["OC_STUB_STATE"] = str(lab.state_file)
    env["OC_STUB_LOG"] = str(lab.log_file)
    return env


def _stub(lab, args, stdin=""):
    return subprocess.run(
        [str(lab.oc), *args], input=stdin, env=_stub_env(lab), text=True, capture_output=True, check=False
    )


def test_the_stub_rejects_a_replace_without_resource_version(lab):
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "htpass-secret-ocpadmin", "namespace": "openshift-config"},
        "type": "Opaque",
        "data": {"htpasswd": ""},
    }
    assert _stub(lab, ["create", "-f", "-"], json.dumps(secret)).returncode == 0
    missing = _stub(lab, ["replace", "-f", "-"], json.dumps(secret))
    assert missing.returncode != 0
    assert "must be specified for an update" in missing.stderr
    stale = json.loads(json.dumps(secret))
    stale["metadata"]["resourceVersion"] = "1"
    conflict = _stub(lab, ["replace", "-f", "-"], json.dumps(stale))
    assert conflict.returncode != 0
    assert "has been modified" in conflict.stderr
    current = json.loads(_stub(lab, ["get", "secret", "htpass-secret-ocpadmin", "-o", "json"]).stdout)
    ok = json.loads(json.dumps(secret))
    ok["metadata"]["resourceVersion"] = current["metadata"]["resourceVersion"]
    assert _stub(lab, ["replace", "-f", "-"], json.dumps(ok)).returncode == 0


def test_the_stub_evaluates_json_patch_test_ops(lab):
    lab.state_file.write_text(
        json.dumps({**lab.state, "oauth": {"spec": {"identityProviders": [LDAP_IDP, IDP]}}}), encoding="utf-8"
    )
    before = lab.state["mutations"]
    # Slot 0 does not hold the role's provider name: the test must fail and nothing changes.
    moved = [
        {"op": "test", "path": "/spec/identityProviders/0/name", "value": IDP["name"]},
        {"op": "replace", "path": "/spec/identityProviders/0", "value": IDP},
    ]
    result = _stub(lab, ["patch", "oauth", "cluster", "--type=json", "-p", json.dumps(moved)])
    assert result.returncode != 0
    assert "test failed" in result.stderr
    assert lab.state["oauth"]["spec"]["identityProviders"] == [LDAP_IDP, IDP]
    assert lab.state["mutations"] == before
    good = [dict(moved[0], path="/spec/identityProviders/1/name"), dict(moved[1], path="/spec/identityProviders/1")]
    assert _stub(lab, ["patch", "oauth", "cluster", "--type=json", "-p", json.dumps(good)]).returncode == 0


# --------------------------------------------- S1: same-named foreign provider

FOREIGN_LDAP_SAME_NAME = dict(LDAP_IDP, name="ocpadmin-htpasswd")
FOREIGN_HTPASSWD_OTHER_SECRET = {
    "name": "ocpadmin-htpasswd",
    "mappingMethod": "claim",
    "type": "HTPasswd",
    "htpasswd": {"fileData": {"name": "someone-elses-htpasswd"}},
}
OWN_HTPASSWD_OLD_MAPPING = dict(IDP, mappingMethod="add")


def test_filter_refuses_a_foreign_same_named_provider():
    for foreign in (FOREIGN_LDAP_SAME_NAME, FOREIGN_HTPASSWD_OTHER_SECRET):
        with pytest.raises(Exception, match="already has an identity provider named"):
            FILTER.ocp_cluster_admin_user_idp_patch([LDAP_IDP, foreign], IDP)


def test_filter_replaces_a_foreign_same_named_provider_only_with_the_opt_in():
    ops = FILTER.ocp_cluster_admin_user_idp_patch([LDAP_IDP, FOREIGN_LDAP_SAME_NAME], IDP, True)
    result = _apply({"spec": {"identityProviders": [LDAP_IDP, dict(FOREIGN_LDAP_SAME_NAME)]}}, ops)
    assert result["spec"]["identityProviders"] == [LDAP_IDP, IDP]


def test_filter_updates_the_roles_own_provider_without_the_flag():
    ops = FILTER.ocp_cluster_admin_user_idp_patch([LDAP_IDP, OWN_HTPASSWD_OLD_MAPPING], IDP)
    result = _apply({"spec": {"identityProviders": [LDAP_IDP, dict(OWN_HTPASSWD_OLD_MAPPING)]}}, ops)
    assert result["spec"]["identityProviders"] == [LDAP_IDP, IDP]


def test_a_foreign_same_named_provider_stops_the_run_before_any_write(lab):
    lab.state_file.write_text(
        json.dumps({**lab.state, "oauth": {"spec": {"identityProviders": [LDAP_IDP, FOREIGN_LDAP_SAME_NAME]}}}),
        encoding="utf-8",
    )
    result = lab.run()
    assert result.returncode != 0
    assert "already has an identity provider named 'ocpadmin-htpasswd'" in result.output
    assert "ocp_cluster_admin_user_idp_replace_existing: true" in result.output
    assert lab.state["oauth"]["spec"]["identityProviders"] == [LDAP_IDP, FOREIGN_LDAP_SAME_NAME]
    assert lab.state["mutations"] == 0
    allowed = lab.run(ocp_cluster_admin_user_idp_replace_existing=True)
    assert allowed.returncode == 0, allowed.output
    assert lab.state["oauth"]["spec"]["identityProviders"] == [LDAP_IDP, IDP]


# ------------------------------------------------- N4: install dir precedence


def _record_install_dir_probe(lab):
    """Put a tiny probe in front of the oc stub that records KUBECONFIG."""
    real = lab.tmp / "oc-real"
    lab.oc.rename(real)
    seen = lab.tmp / "kubeconfig-seen.txt"
    _tool(lab.oc, f'echo "$KUBECONFIG" >> {seen}\nexec {real} "$@"')
    return seen


def _step_04_tail(tmp_path):
    """Step 04's pre_tasks plus only its call of the ocpadmin role.

    The post_install role is left out so the test needs no cluster tools.
    """
    play = yaml.safe_load(STEP04.read_text(encoding="utf-8"))[0]
    key = "ansible.builtin.include_role"
    tail = [t for t in play["tasks"] if t.get(key, {}).get("name") == "ocp_cluster_admin_user"]
    assert len(tail) == 1
    doc = [
        {
            "name": "Step 04 without the post_install role",
            "hosts": "edge_mirror_registry",
            "gather_facts": False,
            "pre_tasks": play.get("pre_tasks", []),
            "tasks": tail,
        }
    ]
    path = tmp_path / "step04.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return path


def _seen_install_kubeconfig(lab, playbook, inventory_value=None, extra=None):
    other = lab.tmp / "inventory-install"
    (other / "auth").mkdir(parents=True, exist_ok=True)
    (other / "auth" / "kubeconfig").write_text("example\n", encoding="utf-8")
    seen = _record_install_dir_probe(lab)
    inventory = yaml.safe_load(lab.inventory.read_text(encoding="utf-8"))
    host = inventory["all"]["children"]["edge_mirror_registry"]["hosts"]["edge.example.internal"]
    host["ocp_cluster"] = {"install_dir": str(lab.install)}
    if inventory_value:
        host["ocp_cluster_admin_user_ocp_install_dir"] = str(other)
    lab.inventory.write_text(yaml.safe_dump(inventory), encoding="utf-8")
    kwargs = {"ocp_cluster_admin_user_ocp_install_dir": None}
    if extra:
        kwargs.update(extra)
    result = lab.run(playbook=playbook, **kwargs)
    return result, seen, other


def test_step_04_keeps_an_inventory_install_dir(tmp_path):
    lab = Lab(tmp_path)
    result, seen, other = _seen_install_kubeconfig(lab, _step_04_tail(tmp_path), inventory_value=True)
    assert result.returncode == 0, result.output
    lines = [line for line in seen.read_text(encoding="utf-8").split() if "/auth/kubeconfig" in line]
    assert lines and all(line == str(other / "auth" / "kubeconfig") for line in lines), lines


def test_step_04_falls_back_to_the_post_install_directory(tmp_path):
    lab = Lab(tmp_path)
    result, seen, _other = _seen_install_kubeconfig(lab, _step_04_tail(tmp_path))
    assert result.returncode == 0, result.output
    lines = [line for line in seen.read_text(encoding="utf-8").split() if "/auth/kubeconfig" in line]
    assert lines and all(line == str(lab.install / "auth" / "kubeconfig") for line in lines), lines


def test_step_04_no_longer_passes_the_install_dir_as_a_role_param():
    play = yaml.safe_load(STEP04.read_text(encoding="utf-8"))[0]
    call = play["tasks"][-1]
    assert "vars" not in call
    pre = [t for t in play["pre_tasks"] if t["name"] == "Use the step 04 install directory when none was given"]
    assert len(pre) == 1
    assert pre[0]["when"] == "ocp_cluster_admin_user_ocp_install_dir is not defined"
