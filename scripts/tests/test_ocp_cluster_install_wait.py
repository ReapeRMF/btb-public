"""ocp_cluster_install_wait: wait, resume, time out, lock, and stamp.

fake_openshift_install.py pops one exit code per "agent wait-for" call
from control.json, so each test scripts the install's behavior.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ROLES = ROOT / "collections" / "edge_host" / "roles"
ROLE = ROLES / "ocp_cluster_install_wait"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_openshift_install as fake  # noqa: E402

KUBECONFIG = (
    "apiVersion: v1\nclusters:\n- cluster:\n    certificate-authority-data: fake-ca-not-real\n"
    "    server: https://api.ocp.example.test:6443\n  name: ocp\nkind: Config\n"
    "users:\n- name: admin\n  user:\n    client-key-data: fake-client-key-not-real\n"
)
PASSWORD = "not-a-real-kubeadmin-password"


def _playbook_bin():
    return shutil.which("ansible-playbook") or str(Path.home() / ".local" / "bin" / "ansible-playbook")


def _setup(tmp_path, wait_rc=None, wait_sleep=0):
    base = tmp_path / "baremetal"
    install = base / "install"
    (install / "auth").mkdir(parents=True)
    fake.install(base, control={"wait_rc": wait_rc or [], "wait_sleep": wait_sleep})
    (install / "auth" / "kubeconfig").write_text(KUBECONFIG)
    (install / "auth" / "kubeadmin-password").write_text(PASSWORD)
    (install / "auth").chmod(0o755)
    (install / "auth" / "kubeconfig").chmod(0o644)
    (install / "auth" / "kubeadmin-password").chmod(0o644)
    # agent create image writes this; the role asserts it.
    (install / ".openshift_install_state.json").write_text("{}")
    (install / ".btb-agent-iso.json").write_text('{"inputs": {"a": "1"}}\n')
    return base, install


def _run(tmp_path, install, extra=None, check=False, roles_path=None, cwd=None, config=None, path=None):
    play = tmp_path / "play.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: Install wait under test
              hosts: all
              gather_facts: false
              roles:
                - ocp_cluster_install_wait
              post_tasks:
                - name: Show facts
                  ansible.builtin.debug:
                    msg: "FACTS {{ {'api': ocp_cluster_install_wait_api_url | default(None),
                      'console': ocp_cluster_install_wait_console_url | default(None),
                      'kubeconfig': ocp_cluster_install_wait_kubeconfig | default(None)} | to_json }}"
            """
        ).lstrip()
    )
    # Tests that check the pause set their own delay.
    values = {"ocp_cluster_install_wait_install_dir": str(install),
              "ocp_cluster_install_wait_retry_delay_seconds": 0}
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
    if path is not None:
        env["PATH"] = path
    result = subprocess.run(command, cwd=str(cwd or ROOT), env=env, text=True, capture_output=True, check=False)
    result.output = result.stdout + result.stderr
    return result


def _changed(output):
    found = re.findall(r"changed=(\d+)", output)
    assert found, output
    return int(found[-1])


def _facts(output):
    found = re.findall(r'"msg": "FACTS (.*)"', output)
    assert found, output
    return json.loads(found[-1].replace('\\"', '"'))


def _waits(base):
    return [c.split(" --dir")[0] for c in fake.calls(base)]


def _assert_no_secrets(output):
    assert PASSWORD not in output
    assert "fake-client-key-not-real" not in output


def _assert_auth_locked(install):
    assert stat.S_IMODE((install / "auth").stat().st_mode) == 0o700
    for name in ("kubeconfig", "kubeadmin-password"):
        assert stat.S_IMODE((install / "auth" / name).stat().st_mode) == 0o600


def test_success_on_first_attempt(tmp_path):
    base, install = _setup(tmp_path)
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    _assert_no_secrets(result.output)
    assert _waits(base) == ["agent wait-for bootstrap-complete", "agent wait-for install-complete"]
    _assert_auth_locked(install)
    facts = _facts(result.output)
    assert facts["api"] == "https://api.ocp.example.test:6443"
    assert facts["console"] == "https://console-openshift-console.apps.ocp.example.test"
    stamp = json.loads((install / ".btb-install-complete.json").read_text())
    assert stamp == {"api_url": facts["api"], "console_url": facts["console"]}
    assert "--log-level info" in fake.calls(base)[0]


def test_resumes_after_a_failed_attempt(tmp_path):
    base, install = _setup(tmp_path, wait_rc=[0, 1, 0, 0])
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    assert _waits(base) == [
        "agent wait-for bootstrap-complete",
        "agent wait-for install-complete",
        "agent wait-for bootstrap-complete",
        "agent wait-for install-complete",
    ]
    assert (install / ".btb-install-complete.json").is_file()


def test_fails_after_the_resume_is_used(tmp_path):
    base, install = _setup(tmp_path, wait_rc=[1, 1])
    result = _run(tmp_path, install)
    assert result.returncode != 0, result.output
    assert "did not finish after 2 attempt(s)" in result.output
    assert "bootstrap-complete" in result.output
    assert _waits(base) == ["agent wait-for bootstrap-complete"] * 2
    assert not (install / ".btb-install-complete.json").exists()
    _assert_no_secrets(result.output)


def test_resume_count_zero_fails_on_the_first_error(tmp_path):
    base, install = _setup(tmp_path, wait_rc=[1])
    result = _run(tmp_path, install, extra={"ocp_cluster_install_wait_resume_count": 0})
    assert result.returncode != 0
    assert len(_waits(base)) == 1


def test_outer_limit_kills_a_hung_wait(tmp_path):
    base, install = _setup(tmp_path, wait_sleep=30)
    start = time.monotonic()
    result = _run(tmp_path, install, extra={"ocp_cluster_install_wait_timeout_minutes": 0.05})
    assert result.returncode != 0, result.output
    assert time.monotonic() - start < 25
    assert "exit 124" in result.output
    # The second attempt has no time left, so it does not start a wait.
    assert len(_waits(base)) == 1


def test_a_second_run_is_refused_by_the_lock(tmp_path):
    base, install = _setup(tmp_path)
    holder = subprocess.Popen(["flock", str(install / ".btb-install.lock"), "sleep", "30"])
    try:
        time.sleep(0.5)
        result = _run(tmp_path, install)
    finally:
        holder.kill()
        holder.wait()
    assert result.returncode != 0
    assert '"rc": 75' in result.output
    assert fake.calls(base) == []


def test_finished_install_is_not_waited_on_again(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    stamp = (install / ".btb-install-complete.json").read_bytes()
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    assert _changed(result.output) == 0, result.output
    assert len(fake.calls(base)) == 2
    assert (install / ".btb-install-complete.json").read_bytes() == stamp
    assert _facts(result.output)["api"] == "https://api.ocp.example.test:6443"
    forced = _run(tmp_path, install, extra={"ocp_cluster_install_force": True})
    assert forced.returncode == 0, forced.output
    assert len(fake.calls(base)) == 4


def test_missing_auth_fails_after_success(tmp_path):
    base, install = _setup(tmp_path)
    (install / "auth" / "kubeadmin-password").unlink()
    result = _run(tmp_path, install)
    assert result.returncode != 0
    assert "missing" in result.output


def test_missing_installer_fails_clearly(tmp_path):
    base, install = _setup(tmp_path)
    (base / "openshift-install-fips").unlink()
    result = _run(tmp_path, install)
    assert result.returncode != 0
    assert "missing or not executable" in result.output


def test_check_mode_runs_nothing(tmp_path):
    base, install = _setup(tmp_path)
    result = _run(tmp_path, install, check=True)
    assert result.returncode == 0, result.output
    assert fake.calls(base) == []
    assert not (install / ".btb-install-complete.json").exists()


def test_auth_mode_only_never_owner(tmp_path):
    for path in (ROLE / "tasks").glob("*.yml"):
        text = path.read_text()
        assert "owner:" not in text, path
        assert "group:" not in text, path


def test_staged_layout_runs_the_role(tmp_path):
    dest = tmp_path / "oem"
    dest.mkdir()
    staged = subprocess.run(
        ["bash", str(ROOT / "scripts" / "stage-drive-payload.sh"), str(ROOT), str(dest)],
        check=False, text=True, capture_output=True,
    )
    assert staged.returncode == 0, staged.stdout + staged.stderr
    staged_role = dest / "ansible" / "roles" / "ocp_cluster_install_wait"
    for rel in ("tasks/main.yml", "tasks/attempt.yml", "tasks/step.yml", "tasks/finish.yml",
                "tasks/facts.yml", "meta/argument_specs.yml", "defaults/main.yml", "README.md"):
        assert (staged_role / rel).is_file(), rel
    assert "192.0.2." in (staged_role / "examples" / "hosts.yml").read_text()
    base, install = _setup(tmp_path)
    result = _run(tmp_path, install, roles_path="", cwd=dest / "ansible", config=dest / "ansible" / "ansible.cfg")
    assert result.returncode == 0, result.output
    assert (install / ".btb-install-complete.json").is_file()


def test_started_marker_is_written_before_the_wait_and_survives_a_failure(tmp_path):
    base, install = _setup(tmp_path, wait_rc=[1, 1])
    result = _run(tmp_path, install)
    assert result.returncode != 0, result.output
    marker = install / ".btb-install-started.json"
    assert marker.is_file()
    content = json.loads(marker.read_text())
    assert len(content["agent_iso_stamp"]) == 64
    first = marker.read_bytes()
    _run(tmp_path, install)
    assert marker.read_bytes() == first


def test_check_mode_writes_no_started_marker(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install, check=True).returncode == 0
    assert not (install / ".btb-install-started.json").exists()


def test_missing_installer_state_fails_before_any_wait(tmp_path):
    base, install = _setup(tmp_path)
    (install / ".openshift_install_state.json").unlink()
    result = _run(tmp_path, install)
    assert result.returncode != 0
    assert "no install to wait for" in result.output
    assert fake.calls(base) == []
    assert not (install / ".btb-install-started.json").exists()


def test_missing_flock_fails_clearly(tmp_path):
    base, install = _setup(tmp_path)
    tools = tmp_path / "bin"
    tools.mkdir()
    # Everything on PATH except flock.
    for directory in os.environ["PATH"].split(os.pathsep):
        if not os.path.isdir(directory):
            continue
        for entry in os.scandir(directory):
            link = tools / entry.name
            if entry.name != "flock" and not link.exists() and not link.is_symlink():
                link.symlink_to(entry.path)
    result = _run(tmp_path, install, path=str(tools))
    assert result.returncode != 0, result.output
    assert "flock not found on the host" in result.output
    assert "util-linux" in result.output
    assert fake.calls(base) == []


def test_pauses_between_attempts(tmp_path):
    base, install = _setup(tmp_path, wait_rc=[1, 0, 0])
    start = time.monotonic()
    result = _run(tmp_path, install, extra={"ocp_cluster_install_wait_retry_delay_seconds": 3})
    assert result.returncode == 0, result.output
    assert time.monotonic() - start >= 3
    assert "Pause before re-attaching" in result.output
    assert _waits(base) == [
        "agent wait-for bootstrap-complete",
        "agent wait-for bootstrap-complete",
        "agent wait-for install-complete",
    ]


def test_pause_is_clamped_to_the_time_left(tmp_path):
    base, install = _setup(tmp_path, wait_rc=[1, 0, 0])
    start = time.monotonic()
    result = _run(tmp_path, install, extra={"ocp_cluster_install_wait_retry_delay_seconds": 600,
                                            "ocp_cluster_install_wait_timeout_minutes": 0.1})
    assert time.monotonic() - start < 60, result.output


def test_kubeconfig_content_is_dropped_after_use(tmp_path):
    base, install = _setup(tmp_path)
    result = _run(tmp_path, install, extra={"ocp_cluster_install_wait_log_level": "info"})
    assert result.returncode == 0, result.output
    facts = (ROLE / "tasks" / "facts.yml").read_text()
    assert "_ocp_cluster_install_wait_kubeconfig: {}" in facts
    _assert_no_secrets(result.output)
