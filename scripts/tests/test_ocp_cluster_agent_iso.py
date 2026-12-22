"""ocp_cluster_agent_iso: build, skip, refuse, verify and publish the agent ISO.

A fake openshift-install-fips (fake_openshift_install.py) stands in for
the real binary. It consumes its inputs and writes the ISO and auth/ the
way the real one does.
"""

from __future__ import annotations

import grp
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ROLES = ROOT / "collections" / "edge_host" / "roles"
ROLE = ROLES / "ocp_cluster_agent_iso"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_openshift_install as fake  # noqa: E402

INSTALL_CONFIG = textwrap.dedent(
    """
    apiVersion: v1
    baseDomain: example.test
    metadata:
      name: ocp
    pullSecret: '{"auths":{"registry.example.test":{"auth":"fake-pull-secret-not-real"}}}'
    imageDigestSources:
      - mirrors:
          - registry.example.test:8443/ocp/openshift/release
        source: quay.io/openshift-release-dev/ocp-v4.0-art-dev
    additionalTrustBundle: |
      -----BEGIN CERTIFICATE-----
      bm90LWEtcmVhbC1jZXJ0aWZpY2F0ZQ==
      -----END CERTIFICATE-----
    """
).lstrip()
AGENT_CONFIG = "apiVersion: v1alpha1\nkind: AgentConfig\nrendezvousIP: 192.0.2.21\n"
# Tests run unprivileged: publish with the test user's own group.
GROUP = grp.getgrgid(os.getgid()).gr_name


def _playbook_bin():
    found = shutil.which("ansible-playbook")
    return found or str(Path.home() / ".local" / "bin" / "ansible-playbook")


def _setup(tmp_path, control=None):
    base = tmp_path / "baremetal"
    install = base / "install"
    install.mkdir(parents=True)
    fake.install(base, control=control)
    (install / "install-config.yaml").write_text(INSTALL_CONFIG, encoding="utf-8")
    (install / "agent-config.yaml").write_text(AGENT_CONFIG, encoding="utf-8")
    nmstatectl = tmp_path / "nmstatectl"
    nmstatectl.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    nmstatectl.chmod(0o755)
    return base, install


def _run(tmp_path, install, extra=None, check=False, roles_path=None, cwd=None, config=None):
    play = tmp_path / "play.yml"
    play.write_text(
        textwrap.dedent(
            """
            - name: Agent ISO under test
              hosts: all
              gather_facts: false
              roles:
                - ocp_cluster_agent_iso
              post_tasks:
                - name: Show facts
                  ansible.builtin.debug:
                    msg: "FACTS {{ {'built': ocp_cluster_agent_iso_built | default(None),
                      'published': ocp_cluster_agent_iso_published_path | default(None)} | to_json }}"
            """
        ).lstrip(),
        encoding="utf-8",
    )
    values = {
        "ocp_cluster_agent_iso_install_dir": str(install),
        "ocp_cluster_agent_iso_nmstatectl_path": str(tmp_path / "nmstatectl"),
        "ocp_cluster_agent_iso_publish_group": GROUP,
        "ocp_cluster_agent_iso_publish_httpd_conf": str(tmp_path / "httpd" / "btb-ocp-agent-iso.conf"),
        "ocp_cluster_agent_iso_publish_httpd_reload": False,
    }
    values.update(extra or {})
    extra_file = tmp_path / "extra.yml"
    extra_file.write_text(yaml.safe_dump(values), encoding="utf-8")
    inventory = tmp_path / "hosts.yml"
    inventory.write_text("all:\n  hosts:\n    edge-example:\n      ansible_connection: local\n", encoding="utf-8")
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


def _facts(output):
    found = re.findall(r'"msg": "FACTS (.*)"', output)
    assert found, output
    return json.loads(found[-1].replace('\\"', '"'))


def _image_calls(base):
    return [c for c in fake.calls(base) if c.startswith("agent create image")]


def _assert_secret_not_logged(output):
    assert "fake-pull-secret-not-real" not in output
    assert "not-a-real-kubeadmin-password" not in output


def test_first_run_builds_keeps_inputs_and_locks_auth(tmp_path):
    base, install = _setup(tmp_path)
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    _assert_secret_not_logged(result.output)
    assert len(_image_calls(base)) == 1
    assert (install / "agent.x86_64.iso").is_file()
    assert (install / ".btb-src" / "install-config.yaml").read_text() == INSTALL_CONFIG
    assert stat.S_IMODE((install / ".btb-src").stat().st_mode) == 0o700
    assert stat.S_IMODE((install / ".btb-src" / "install-config.yaml").stat().st_mode) == 0o600
    auth = install / "auth"
    assert stat.S_IMODE(auth.stat().st_mode) == 0o700
    for name in ("kubeconfig", "kubeadmin-password"):
        assert stat.S_IMODE((auth / name).stat().st_mode) == 0o600
        assert (auth / name).stat().st_uid == os.getuid()
    stamp = json.loads((install / ".btb-agent-iso.json").read_text())
    assert set(stamp["inputs"]) == {"install-config.yaml", "agent-config.yaml", "installer"}
    assert stat.S_IMODE((install / ".btb-agent-iso.json").stat().st_mode) == 0o600
    assert stamp["iso"] == "agent.x86_64.iso"
    assert _facts(result.output)["built"] in (True, "True")


def test_auth_has_no_owner_override(tmp_path):
    # Auth files stay root-owned on the edge (the maintainer, Dec 9 2026 design
    # change): the role sets modes only, never an owner.
    tasks = (ROLE / "tasks" / "build.yml").read_text()
    assert "owner:" not in tasks
    assert "group:" not in tasks
    defaults = yaml.safe_load((ROLE / "defaults" / "main.yml").read_text())
    # The publish group is for the httpd copy of the ISO, not auth/.
    assert not [k for k in defaults if ("owner" in k or "group" in k) and "_publish_" not in k]


def test_rerun_with_same_inputs_does_nothing(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    iso_before = (install / "agent.x86_64.iso").stat().st_mtime_ns
    stamp_before = (install / ".btb-agent-iso.json").read_bytes()
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    assert _changed(result.output) == 0, result.output
    assert len(_image_calls(base)) == 1
    assert (install / "agent.x86_64.iso").stat().st_mtime_ns == iso_before
    assert (install / ".btb-agent-iso.json").read_bytes() == stamp_before


def test_changed_input_rebuilds(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    (install / "install-config.yaml").write_text(INSTALL_CONFIG.replace("name: ocp", "name: ocp2"))
    (install / "agent-config.yaml").write_text(AGENT_CONFIG)
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    assert len(_image_calls(base)) == 2
    assert "name: ocp2" in (install / ".btb-src" / "install-config.yaml").read_text()


def test_missing_iso_rebuilds_from_the_kept_copy(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    (install / "agent.x86_64.iso").unlink()
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    assert len(_image_calls(base)) == 2
    assert (install / "agent.x86_64.iso").is_file()


def test_refuses_to_rebuild_over_a_finished_install(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    (install / ".btb-install-complete.json").write_text("{}\n")
    (install / "install-config.yaml").write_text(INSTALL_CONFIG.replace("name: ocp", "name: other"))
    (install / "agent-config.yaml").write_text(AGENT_CONFIG)
    result = _run(tmp_path, install)
    assert result.returncode != 0, result.output
    assert ".btb-install-complete.json" in result.output
    assert "lock you out" in result.output
    assert len(_image_calls(base)) == 1
    forced = _run(tmp_path, install, extra={"ocp_cluster_install_force": True})
    assert forced.returncode == 0, forced.output
    assert len(_image_calls(base)) == 2


def test_finished_install_with_same_inputs_is_a_no_op(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    (install / ".btb-install-complete.json").write_text("{}\n")
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    assert _changed(result.output) == 0
    assert len(_image_calls(base)) == 1


def test_check_mode_first_run_changes_nothing(tmp_path):
    base, install = _setup(tmp_path)
    result = _run(tmp_path, install, check=True, extra={"ocp_cluster_agent_iso_publish_enabled": True,
                                                         "ocp_cluster_agent_iso_publish_dir": str(tmp_path / "pub")})
    assert result.returncode == 0, result.output
    assert fake.calls(base) == []
    assert not (install / "agent.x86_64.iso").exists()
    assert not (install / ".btb-src").exists()
    assert (install / "install-config.yaml").is_file()
    assert not (tmp_path / "pub").exists()


def test_verify_only_validates_without_touching_the_install_dir(tmp_path):
    base, install = _setup(tmp_path)
    before = sorted(p.name for p in install.iterdir())
    result = _run(tmp_path, install, extra={"ocp_cluster_agent_iso_verify_only": True}, check=True)
    assert result.returncode == 0, result.output
    assert "accepted" in result.output
    assert sorted(p.name for p in install.iterdir()) == before
    assert [c.split(" --dir")[0] for c in fake.calls(base)] == ["agent create cluster-manifests"]
    _assert_secret_not_logged(result.output)


def test_verify_only_reports_a_rejected_config(tmp_path):
    base, install = _setup(tmp_path, control={"reject": "INVALID"})
    (install / "install-config.yaml").write_text(INSTALL_CONFIG + "# INVALID\n")
    result = _run(tmp_path, install, extra={"ocp_cluster_agent_iso_verify_only": True})
    assert result.returncode != 0, result.output
    assert "rejected" in result.output
    assert "invalid install-config" in result.output
    assert (install / "install-config.yaml").is_file()


def test_missing_installer_fails_clearly(tmp_path):
    base, install = _setup(tmp_path)
    (base / "openshift-install-fips").unlink()
    result = _run(tmp_path, install)
    assert result.returncode != 0
    assert "ocp_cluster_installer" in result.output


def test_missing_nmstatectl_fails_unless_not_required(tmp_path):
    base, install = _setup(tmp_path)
    (tmp_path / "nmstatectl").unlink()
    result = _run(tmp_path, install)
    assert result.returncode != 0
    assert "nmstate" in result.output
    relaxed = _run(tmp_path, install, extra={"ocp_cluster_agent_iso_nmstatectl_required": False})
    assert relaxed.returncode == 0, relaxed.output


def test_missing_config_pair_fails_clearly(tmp_path):
    base, install = _setup(tmp_path)
    (install / "agent-config.yaml").unlink()
    result = _run(tmp_path, install)
    assert result.returncode != 0
    assert "Render them first" in result.output


def test_publish_copies_the_iso_once(tmp_path):
    base, install = _setup(tmp_path)
    pub = tmp_path / "pub" / "ocp-agent"
    extra = {"ocp_cluster_agent_iso_publish_enabled": True, "ocp_cluster_agent_iso_publish_dir": str(pub)}
    result = _run(tmp_path, install, extra=extra)
    assert result.returncode == 0, result.output
    published = pub / "agent.x86_64.iso"
    assert published.read_bytes() == (install / "agent.x86_64.iso").read_bytes()
    assert stat.S_IMODE(published.stat().st_mode) == 0o640
    assert stat.S_IMODE(pub.stat().st_mode) == 0o750
    assert published.stat().st_gid == os.getgid()
    assert "WARNING" in result.output and "any host" in result.output
    assert not (tmp_path / "httpd" / "btb-ocp-agent-iso.conf").exists()
    assert _facts(result.output)["published"] == str(published)
    again = _run(tmp_path, install, extra=extra)
    assert again.returncode == 0, again.output
    assert _changed(again.output) == 0, again.output


def test_staged_layout_runs_the_role(tmp_path):
    dest = tmp_path / "oem"
    dest.mkdir()
    staged = subprocess.run(
        ["bash", str(ROOT / "scripts" / "stage-drive-payload.sh"), str(ROOT), str(dest)],
        check=False, text=True, capture_output=True,
    )
    assert staged.returncode == 0, staged.stdout + staged.stderr
    staged_role = dest / "ansible" / "roles" / "ocp_cluster_agent_iso"
    for rel in ("tasks/main.yml", "tasks/build.yml", "tasks/verify.yml", "tasks/publish.yml",
                "meta/argument_specs.yml", "defaults/main.yml", "README.md"):
        assert (staged_role / rel).is_file(), rel
    assert "192.0.2." in (staged_role / "examples" / "hosts.yml").read_text()
    base, install = _setup(tmp_path)
    result = _run(tmp_path, install, roles_path="", cwd=dest / "ansible", config=dest / "ansible" / "ansible.cfg")
    assert result.returncode == 0, result.output
    assert (install / "agent.x86_64.iso").is_file()


def _change_inputs(install, name="other"):
    (install / "install-config.yaml").write_text(INSTALL_CONFIG.replace("name: ocp", "name: " + name))
    (install / "agent-config.yaml").write_text(AGENT_CONFIG)


def test_refuses_to_rebuild_after_the_install_started_or_nodes_booted(tmp_path):
    # #44 B1: a rebuild between node boot and install-complete would replace
    # auth/ and lose the running install's credentials.
    for marker in (".btb-install-started.json", ".btb-nodes-booted.json"):
        case = tmp_path / marker.strip(".")
        case.mkdir()
        base, install = _setup(case)
        assert _run(case, install).returncode == 0
        auth_before = (install / "auth" / "kubeadmin-password").read_bytes()
        (install / marker).write_text("{}\n")
        _change_inputs(install)
        result = _run(case, install)
        assert result.returncode != 0, result.output
        assert marker in result.output
        assert "lock you out" in result.output
        assert len(_image_calls(base)) == 1
        assert (install / "auth" / "kubeadmin-password").read_bytes() == auth_before
        _assert_secret_not_logged(result.output)


def test_missing_iso_after_the_install_started_is_refused(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    (install / ".btb-install-started.json").write_text("{}\n")
    (install / "agent.x86_64.iso").unlink()
    result = _run(tmp_path, install)
    assert result.returncode != 0, result.output
    assert ".btb-install-started.json" in result.output
    assert len(_image_calls(base)) == 1


def test_started_install_with_same_inputs_is_a_no_op(tmp_path):
    # Re-running step 02 or 03 to keep waiting must not trip the guard.
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    for marker in (".btb-install-started.json", ".btb-nodes-booted.json"):
        (install / marker).write_text("{}\n")
    result = _run(tmp_path, install)
    assert result.returncode == 0, result.output
    assert _changed(result.output) == 0, result.output
    assert len(_image_calls(base)) == 1


def test_forced_rebuild_removes_the_old_install_markers(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    markers = (".btb-install-started.json", ".btb-nodes-booted.json", ".btb-install-complete.json")
    for marker in markers:
        (install / marker).write_text("{}\n")
    _change_inputs(install)
    forced = _run(tmp_path, install, extra={"ocp_cluster_install_force": True})
    assert forced.returncode == 0, forced.output
    assert len(_image_calls(base)) == 2
    for marker in markers:
        assert not (install / marker).exists(), marker


def test_refuses_to_adopt_a_hand_built_install_dir(tmp_path):
    base, install = _setup(tmp_path)
    (install / ".openshift_install_state.json").write_text("{}")
    result = _run(tmp_path, install)
    assert result.returncode != 0, result.output
    assert "built by hand" in result.output
    assert _image_calls(base) == []
    forced = _run(tmp_path, install, extra={"ocp_cluster_agent_iso_force": True})
    assert forced.returncode == 0, forced.output
    assert len(_image_calls(base)) == 1


def test_interrupted_build_leaves_no_stamp(tmp_path):
    base, install = _setup(tmp_path)
    assert _run(tmp_path, install).returncode == 0
    _change_inputs(install)
    (base / "control.json").write_text(json.dumps({"image_fail": True}))
    failed = _run(tmp_path, install)
    assert failed.returncode != 0, failed.output
    assert not (install / ".btb-agent-iso.json").exists()
    (base / "control.json").write_text("{}")
    again = _run(tmp_path, install)
    assert again.returncode == 0, again.output
    assert len(_image_calls(base)) == 3
    assert (install / ".btb-agent-iso.json").is_file()


def test_airgap_preflight_refuses_a_pair_without_mirror_or_ca(tmp_path):
    no_mirror = INSTALL_CONFIG.split("imageDigestSources:")[0] + "additionalTrustBundle: |\n" + \
        INSTALL_CONFIG.split("additionalTrustBundle: |\n")[1]
    no_ca = INSTALL_CONFIG.split("additionalTrustBundle:")[0]
    for name, text, missing in (("no-mirror", no_mirror, "imageDigestSources"),
                                ("no-ca", no_ca, "additionalTrustBundle")):
        case = tmp_path / name
        case.mkdir()
        base, install = _setup(case)
        (install / "install-config.yaml").write_text(text)
        result = _run(case, install)
        assert result.returncode != 0, result.output
        assert "not ready for an air-gapped install" in result.output
        assert missing in result.output
        assert _image_calls(base) == []
        _assert_secret_not_logged(result.output)
        relaxed = _run(case, install, extra={"ocp_cluster_agent_iso_airgapped": False})
        assert relaxed.returncode == 0, relaxed.output


def test_airgap_preflight_accepts_image_content_sources(tmp_path):
    base, install = _setup(tmp_path)
    (install / "install-config.yaml").write_text(INSTALL_CONFIG.replace("imageDigestSources:", "imageContentSources:"))
    result = _run(tmp_path, install, extra={"ocp_cluster_agent_iso_verify_only": True})
    assert result.returncode == 0, result.output


def test_publish_limits_networks_with_an_httpd_drop_in(tmp_path):
    base, install = _setup(tmp_path)
    pub = tmp_path / "pub" / "ocp-agent"
    conf = tmp_path / "httpd" / "btb-ocp-agent-iso.conf"
    conf.parent.mkdir()
    extra = {"ocp_cluster_agent_iso_publish_enabled": True, "ocp_cluster_agent_iso_publish_dir": str(pub),
             "ocp_cluster_agent_iso_publish_allowed_networks": ["192.0.2.0/24", "198.51.100.7"]}
    result = _run(tmp_path, install, extra=extra)
    assert result.returncode == 0, result.output
    text = conf.read_text()
    assert f'<Directory "{pub}">' in text
    assert "Require ip 192.0.2.0/24 198.51.100.7" in text
    assert "WARNING" not in result.output
    again = _run(tmp_path, install, extra=extra)
    assert _changed(again.output) == 0, again.output
    cleared = _run(tmp_path, install, extra={**extra, "ocp_cluster_agent_iso_publish_allowed_networks": []})
    assert cleared.returncode == 0, cleared.output
    assert not conf.exists()
    bad = _run(tmp_path, install, extra={**extra, "ocp_cluster_agent_iso_publish_allowed_networks": ["all granted"]})
    assert bad.returncode != 0
    assert "addresses or CIDRs only" in bad.output


def test_unpublish_removes_the_published_iso(tmp_path):
    base, install = _setup(tmp_path)
    pub = tmp_path / "pub" / "ocp-agent"
    extra = {"ocp_cluster_agent_iso_publish_enabled": True, "ocp_cluster_agent_iso_publish_dir": str(pub)}
    assert _run(tmp_path, install, extra=extra).returncode == 0
    assert (pub / "agent.x86_64.iso").is_file()
    play = tmp_path / "unpublish.yml"
    play.write_text(textwrap.dedent(
        """
        - name: Unpublish under test
          hosts: all
          gather_facts: false
          tasks:
            - name: Remove the ISO
              ansible.builtin.include_role:
                name: ocp_cluster_agent_iso
                tasks_from: unpublish
        """
    ).lstrip())
    env = os.environ.copy()
    env.update({"ANSIBLE_ROLES_PATH": str(ROLES), "ANSIBLE_CONFIG": str(ROOT / "ansible.cfg"),
                "ANSIBLE_PYTHON_INTERPRETER": sys.executable})
    done = subprocess.run([_playbook_bin(), "-i", str(tmp_path / "hosts.yml"), str(play),
                           "-e", f"ocp_cluster_agent_iso_publish_dir={pub}"],
                          cwd=str(ROOT), env=env, text=True, capture_output=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (pub / "agent.x86_64.iso").exists()
    assert (install / "agent.x86_64.iso").is_file()


def test_shared_install_dir_moves_the_role(tmp_path):
    base, install = _setup(tmp_path)
    values = {"ocp_cluster_install_dir": str(install)}
    result = _run(tmp_path, install, extra=values)
    assert result.returncode == 0, result.output
    defaults = (ROLE / "defaults" / "main.yml").read_text()
    assert "ocp_cluster_install_dir | default(" in defaults
