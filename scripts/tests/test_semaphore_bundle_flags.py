"""The Semaphore bundle reads pins and component flags.

The kickstart script is extracted from payload/ks.cfg and run in a
root mount namespace. ansible-playbook, ansible-galaxy, and systemctl
are stubs. The assemble skip is the call site in assemble-drive.sh.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
KS = ROOT / "payload" / "ks.cfg"
ASSEMBLE = ROOT / "scripts" / "assemble-drive.sh"
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
PINS = "/var/lib/edge-ansible/group_vars/all/versions.yml"
COMPONENTS = "/var/lib/edge-ansible/group_vars/all/components.yml"
SKIP_NOTE = "semaphore_enabled is false. Skipping the Semaphore OS user hash."
YAML_MISSING = (
    "ERROR: python3 yaml is not installed, so MariaDB and Semaphore were not installed.\n"
)


def _bundle_script() -> str:
    text = KS.read_text(encoding="utf-8")
    marker = "cat << 'BUNDLE_EOF' > /usr/local/sbin/install-semaphore-mariadb.sh\n"
    start = text.index(marker) + len(marker)
    end = text.index("\nBUNDLE_EOF\n", start)
    script = text[start:end] + "\n"
    if not script.startswith("#!/bin/bash\n"):
        raise AssertionError("bundle heredoc did not start with the script")
    if "BUNDLE_EOF" in script:
        raise AssertionError("bundle heredoc did not end at BUNDLE_EOF")
    return script


def _between(text: str, start: str, end: str) -> str:
    return text[text.index(start) : text.index(end)]


def _python_heredoc(text: str) -> str:
    start = text.index("<< 'PY'\n") + len("<< 'PY'\n")
    end = text.index("\nPY\n", start)
    return text[start:end] + "\n"


def _ks_parser() -> str:
    return _python_heredoc(_bundle_script())


def _assemble_parser() -> str:
    text = ASSEMBLE.read_text(encoding="utf-8")
    body = _between(
        text,
        "# semaphore_component_enabled: begin\n",
        "# semaphore_component_enabled: end\n",
    )
    return _python_heredoc(body)


def _command_stub(path: Path, capture: Path, *, status: int = 0) -> None:
    path.write_text(
        "#!/bin/bash\n"
        "python3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' \"$@\" >> "
        + shlex.quote(str(capture))
        + "\n"
        + f"exit {status}\n",
        encoding="utf-8",
    )
    path.chmod(0o755)


def _python_shim(path: Path) -> None:
    path.write_text(
        "#!/bin/bash\n"
        f"exec {shlex.quote(sys.executable)} \"$@\"\n",
        encoding="utf-8",
    )
    path.chmod(0o755)


def _sandbox_path(bindir: Path) -> str:
    base = os.environ.get("PATH", "/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin")
    return f"{bindir}{os.pathsep}{base}"


def _invocations(capture: Path) -> list[list[str]]:
    if not capture.exists() or capture.stat().st_size == 0:
        return []
    return [json.loads(line) for line in capture.read_text(encoding="utf-8").splitlines() if line]


def _extra_vars(args: list[str]) -> list[str]:
    return [args[index + 1] for index, arg in enumerate(args) if arg == "-e"]


def _mount_namespace_problem() -> str | None:
    """Return why a root mount namespace cannot be started, or None."""
    if os.geteuid() != 0:
        sudo = subprocess.run(
            ["sudo", "-n", "true"],
            text=True,
            capture_output=True,
            check=False,
        )
        if sudo.returncode != 0:
            detail = (sudo.stderr or sudo.stdout).strip()
            reason = "sudo -n true failed"
            return f"{reason}: {detail}" if detail else reason
        probe = subprocess.run(
            ["sudo", "-n", "unshare", "--mount", "true"],
            text=True,
            capture_output=True,
            check=False,
        )
    else:
        probe = subprocess.run(
            ["unshare", "--mount", "true"],
            text=True,
            capture_output=True,
            check=False,
        )
    if probe.returncode != 0:
        detail = (probe.stderr or probe.stdout).strip()
        reason = "unshare --mount is not available"
        return f"{reason}: {detail}" if detail else reason
    return None


@pytest.fixture(scope="session")
def mount_namespace() -> None:
    """Require sudo -n and a mount namespace.

    Local runs skip when either is missing. CI sets the CI environment
    variable, and then a missing namespace fails the test instead of
    skipping it.
    """
    reason = _mount_namespace_problem()
    if reason is None:
        return
    if "CI" in os.environ:
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture(scope="session")
def staged_group_vars(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("staged-drive")
    result = subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    group = dest / "ansible" / "group_vars"
    versions = group / "all" / "versions.yml"
    components = group / "all" / "components.yml"
    assert versions.is_file()
    assert not versions.is_symlink()
    assert b"semaphore_rpm_sha256" in versions.read_bytes()
    assert components.is_file()
    loaded = yaml.safe_load(components.read_text(encoding="utf-8"))
    assert loaded["semaphore_enabled"] is False
    return group


def _prepare_var(
    var: Path,
    staged_group_vars: Path,
    *,
    pins: bool,
    components: str | None,
    ready: bool,
) -> None:
    (var / "lock").mkdir(parents=True)
    (var / "tmp").mkdir(parents=True)
    dest = var / "lib" / "edge-ansible" / "group_vars"
    shutil.copytree(staged_group_vars, dest)
    all_dir = dest / "all"
    if not pins:
        (all_dir / "versions.yml").unlink()
    if components is None:
        (all_dir / "components.yml").unlink()
    else:
        (all_dir / "components.yml").write_text(components, encoding="utf-8")
    if not ready:
        return
    bundle = var / "lib" / "semaphore-mariadb"
    (bundle / "roles" / "ocp_infra_mariadb").mkdir(parents=True)
    (bundle / "roles" / "ocp_infra_semaphore").mkdir(parents=True)
    (bundle / "install.yaml").write_text("---\n", encoding="utf-8")
    collections = var / "www" / "html" / "pub" / "ansible" / "collections"
    collections.mkdir(parents=True)
    (collections / "ansible-mysql-4.2.1.tar.gz").write_text("tar\n", encoding="utf-8")
    (collections / "ansible-posix-1.5.4.tar.gz").write_text("tar\n", encoding="utf-8")
    backup = (
        var
        / "lib"
        / "edge-ansible"
        / "roles"
        / "ocp_infra_edge_mirror_registry"
        / "files"
    )
    backup.mkdir(parents=True)
    (backup / "semaphore-backup-edge.json").write_text("{}\n", encoding="utf-8")


def _run_bundle(
    tmp_path: Path,
    staged_group_vars: Path,
    *,
    pins: bool,
    components: str | None,
    ready: bool,
) -> tuple[subprocess.CompletedProcess[str], Path, Path, Path]:
    sandbox = tmp_path / "sandbox"
    var = sandbox / "var"
    sbin = sandbox / "sbin"
    bindir = sandbox / "bin"
    captures = sandbox / "capture"
    empty_genesis = sandbox / "empty-genesis"
    empty_root = sandbox / "empty-root"
    for path in (var, sbin, bindir, captures, empty_genesis, empty_root):
        path.mkdir(parents=True)
    _prepare_var(var, staged_group_vars, pins=pins, components=components, ready=ready)
    vault = sbin / "site-vault-id"
    vault.write_text("#!/bin/bash\nprintf '%s\\n' dummy\n", encoding="utf-8")
    vault.chmod(0o755)
    _python_shim(bindir / "python3")
    _command_stub(bindir / "ansible-playbook", captures / "ansible-playbook")
    _command_stub(bindir / "ansible-galaxy", captures / "ansible-galaxy")
    _command_stub(bindir / "systemctl", captures / "systemctl", status=99)
    script = sandbox / "install-semaphore-mariadb.sh"
    script.write_text(_bundle_script(), encoding="utf-8")
    script.chmod(0o755)
    path = _sandbox_path(bindir)
    created = sandbox / "genesis-created"
    runner = sandbox / "run.sh"
    runner.write_text(
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        "if [ ! -e /etc/genesis ]; then\n"
        "  mkdir -p /etc/genesis\n"
        f"  touch {shlex.quote(str(created))}\n"
        "fi\n"
        f"mount --bind {shlex.quote(str(empty_genesis))} /etc/genesis\n"
        f"mount --bind {shlex.quote(str(empty_root))} /root\n"
        f"mount --bind {shlex.quote(str(var))} /var\n"
        f"mount --bind {shlex.quote(str(sbin))} /usr/local/sbin\n"
        f"export PATH={shlex.quote(path)}\n"
        f"exec bash {shlex.quote(str(script))}\n",
        encoding="utf-8",
    )
    runner.chmod(0o755)
    result = _unshare(runner, sandbox, path)
    return result, captures, var, runner


def _genesis_lock() -> Path:
    """One lock file per user, shared by every xdist worker."""
    return Path(tempfile.gettempdir()) / f"btb-semaphore-genesis-{os.getuid()}.lock"


def _unshare(runner: Path, sandbox: Path, path: str) -> subprocess.CompletedProcess[str]:
    """Run the script in a root mount namespace.

    GitHub-hosted runners reject unprivileged user namespaces.
    sudo -n env keeps the sandbox PATH, so python3 is the PyYAML shim.
    The wrapper gives the sandbox back to the test user so pytest can
    remove it, and removes /etc/genesis when this run had to create the
    mount point.
    """
    created = sandbox / "genesis-created"
    wrap = sandbox / "wrap.sh"
    wrap.write_text(
        "#!/bin/bash\n"
        f"bash {shlex.quote(str(runner))}\n"
        "status=$?\n"
        f"if [ -f {shlex.quote(str(created))} ]; then\n"
        "  umount /etc/genesis 2>/dev/null || true\n"
        "  rmdir /etc/genesis 2>/dev/null || true\n"
        "fi\n"
        f"chown -R {os.getuid()}:{os.getgid()} {shlex.quote(str(sandbox))}\n"
        "exit $status\n",
        encoding="utf-8",
    )
    wrap.chmod(0o755)
    # /etc/genesis is on the host filesystem: a mount namespace hides mounts,
    # not mkdir or rmdir. Two xdist workers can race, one removing the mount
    # point the other is about to bind ("mount point does not exist").
    # flock serializes the sandboxed runs across workers.
    locked = sandbox / "locked.sh"
    locked.write_text(
        "#!/bin/bash\nexec flock " + shlex.quote(str(_genesis_lock())) + " bash " + shlex.quote(str(wrap)) + "\n",
        encoding="utf-8",
    )
    locked.chmod(0o755)
    command = ["unshare", "--mount", "bash", str(locked)]
    if os.geteuid() != 0:
        command = ["sudo", "-n", "env", f"PATH={path}", *command]
    else:
        env = os.environ.copy()
        env["PATH"] = path
        return subprocess.run(
            command,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
    return subprocess.run(
        command,
        text=True,
        capture_output=True,
        check=False,
    )


def _run_stage(tmp_path: Path, components: str | None) -> subprocess.CompletedProcess[str]:
    root = tmp_path / "repo"
    (root / "secrets").mkdir(parents=True)
    if components is not None:
        dest = root / "collections" / "edge_host" / "group_vars" / "all"
        dest.mkdir(parents=True)
        (dest / "components.yml").write_text(components, encoding="utf-8")
    vault = tmp_path / "vault"
    (vault / "secrets").mkdir(parents=True)
    mnt = tmp_path / "mnt"
    (mnt / "secrets").mkdir(parents=True)
    text = ASSEMBLE.read_text(encoding="utf-8")
    stage = _between(
        text,
        "# stage_semaphore_os_user_hash: begin\n",
        "# stage_semaphore_os_user_hash: end\n",
    )
    flag = _between(
        text,
        "# semaphore_component_enabled: begin\n",
        "# semaphore_component_enabled: end\n",
    )
    call = _between(text, "# stage_semaphore_call: begin\n", "# stage_semaphore_call: end\n")
    script = tmp_path / "run.sh"
    script.write_text(
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        f"root={shlex.quote(str(root))}\n"
        f"vault_stage={shlex.quote(str(vault))}\n"
        f"mnt={shlex.quote(str(mnt))}\n"
        "edge_password_file=/nonexistent\n"
        'shred_file() { rm -f "$1"; }\n'
        + stage
        + flag
        + call,
        encoding="utf-8",
    )
    return subprocess.run(["bash", str(script)], text=True, capture_output=True, check=False)


def _run_parser(source: str, components: Path) -> subprocess.CompletedProcess[str]:
    script = components.parent / "parse.py"
    script.write_text(source, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(script), str(components)],
        text=True,
        capture_output=True,
        check=False,
    )


def test_extracted_bundle_script_passes_bash_n(tmp_path: Path) -> None:
    script = tmp_path / "install-semaphore-mariadb.sh"
    script.write_text(_bundle_script(), encoding="utf-8")
    result = subprocess.run(["bash", "-n", str(script)], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    body = script.read_text(encoding="utf-8")
    assert "systemctl" not in body
    assert YAML_MISSING.strip() in body
    unit = KS.read_text(encoding="utf-8").split(
        "cat > /etc/systemd/system/semaphore-mariadb.service << 'EOF'\n",
        1,
    )[1].split("\nEOF\n", 1)[0]
    assert "ExecStart=/usr/local/sbin/install-semaphore-mariadb.sh" in unit
    assert "ConditionPathExists=!/var/lib/semaphore-mariadb.done" in unit


def test_missing_versions_file_is_an_error(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    result, captures, var, _runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=False,
        components=None,
        ready=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"ERROR: {PINS} is missing" in result.stderr
    assert "Semaphore is disabled." not in result.stdout
    assert not (var / "lib" / "semaphore-mariadb.done").exists()
    assert _invocations(captures / "ansible-playbook") == []
    assert _invocations(captures / "ansible-galaxy") == []
    assert _invocations(captures / "systemctl") == []


def test_missing_versions_file_still_errors_when_semaphore_is_enabled(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    result, captures, var, _runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=False,
        components="semaphore_enabled: true\n",
        ready=True,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"ERROR: {PINS} is missing, so MariaDB and Semaphore were not installed." in result.stderr
    assert not (var / "lib" / "semaphore-mariadb.done").exists()
    assert _invocations(captures / "ansible-playbook") == []


def test_disabled_flag_installs_nothing_and_marks_done(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    components = "semaphore_enabled: false\nhw_collector_enabled: true\n"
    result, captures, var, runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=True,
        components=components,
        ready=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "Semaphore is disabled."
    done = var / "lib" / "semaphore-mariadb.done"
    assert done.is_file()
    assert stat.S_IMODE(done.stat().st_mode) == 0o644
    assert _invocations(captures / "ansible-playbook") == []
    assert _invocations(captures / "ansible-galaxy") == []
    assert _invocations(captures / "systemctl") == []
    assert not (var / "apps" / "semaphore").exists()
    assert not (var / "lib" / "semaphore-mariadb" / "collections").exists()
    pinned = var / "lib" / "edge-ansible" / "group_vars" / "all" / "versions.yml"
    assert pinned.is_file()
    assert not pinned.is_symlink()
    assert pinned.read_bytes() == (staged_group_vars / "all" / "versions.yml").read_bytes()
    runner_text = runner.read_text(encoding="utf-8")
    assert "mount --bind" in runner_text
    assert "/etc/genesis" in runner_text
    assert "/root" in runner_text
    again = _unshare(runner, tmp_path / "sandbox", _sandbox_path(tmp_path / "sandbox" / "bin"))
    assert again.returncode == 0, again.stdout + again.stderr
    assert again.stdout == ""
    assert _invocations(captures / "ansible-playbook") == []


def test_quoted_false_disables_semaphore(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    result, captures, _var, _runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=False,
        components='semaphore_enabled: "false"\n',
        ready=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "Semaphore is disabled."
    assert _invocations(captures / "ansible-playbook") == []


def test_invalid_components_yaml_does_not_install(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    result, captures, var, _runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=True,
        components="semaphore_enabled: [\n",
        ready=True,
    )
    assert result.returncode != 0, result.stdout + result.stderr
    assert "not valid YAML" in result.stderr
    assert not (var / "lib" / "semaphore-mariadb.done").exists()
    assert _invocations(captures / "ansible-playbook") == []


def test_playbook_receives_pin_and_component_files(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    components = "semaphore_enabled: true\nhw_collector_enabled: false\n"
    result, captures, var, _runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=True,
        components=components,
        ready=True,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    playbook = _invocations(captures / "ansible-playbook")
    assert len(playbook) == 1, playbook
    args = playbook[0]
    extras = _extra_vars(args)
    assert f"@{PINS}" in extras
    assert f"@{COMPONENTS}" in extras
    assert extras.index(f"@{PINS}") < extras.index(f"@{COMPONENTS}")
    assert "global_vars_file=/var/lib/semaphore-mariadb/group_vars/all.yaml" in extras
    assert "edge_vars_file=/var/lib/edge-ansible/group_vars/all/edge_vars.yaml" in extras
    assert "/var/lib/semaphore-mariadb/install.yaml" in args
    assert "edge@/usr/local/sbin/site-vault-id" in args
    assert len(_invocations(captures / "ansible-galaxy")) == 2
    assert _invocations(captures / "systemctl") == []
    done = var / "lib" / "semaphore-mariadb.done"
    assert done.is_file()
    assert stat.S_IMODE(done.stat().st_mode) == 0o644
    assert (var / "apps" / "semaphore" / "backup" / "semaphore-backup-edge.json").is_file()
    pinned = var / "lib" / "edge-ansible" / "group_vars" / "all" / "versions.yml"
    assert not pinned.is_symlink()
    assert pinned.read_bytes() == (staged_group_vars / "all" / "versions.yml").read_bytes()


def test_playbook_receives_pins_when_components_file_is_absent(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    result, captures, _var, _runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=True,
        components=None,
        ready=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    extras = _extra_vars(_invocations(captures / "ansible-playbook")[0])
    assert extras[0] == f"@{PINS}"
    assert f"@{COMPONENTS}" not in extras
    assert len(_invocations(captures / "ansible-galaxy")) == 2


def test_other_flags_do_not_disable_semaphore(
    tmp_path: Path,
    mount_namespace: None,
    staged_group_vars: Path,
) -> None:
    del mount_namespace
    components = "hw_collector_enabled: false\nocp_metal_ui_enabled: true\n"
    result, captures, _var, _runner = _run_bundle(
        tmp_path,
        staged_group_vars,
        pins=True,
        components=components,
        ready=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Semaphore is disabled." not in result.stdout
    extras = _extra_vars(_invocations(captures / "ansible-playbook")[0])
    assert f"@{PINS}" in extras
    assert f"@{COMPONENTS}" in extras


def test_missing_pyyaml_fails_closed(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    package = blocked / "yaml"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("raise ImportError('yaml blocked')\n", encoding="utf-8")
    script = tmp_path / "parse.py"
    script.write_text(_ks_parser(), encoding="utf-8")
    components = tmp_path / "components.yml"
    components.write_text("semaphore_enabled: true\n", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(blocked)
    result = subprocess.run(
        [sys.executable, str(script), str(components)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0, result.stdout + result.stderr
    assert result.stderr == YAML_MISSING
    assert result.stdout == ""


@pytest.mark.parametrize(
    ("text", "stdout", "stderr_part", "code"),
    [
        ("semaphore_enabled: true\n", "true\n", "", 0),
        ("semaphore_enabled: false\n", "false\n", "", 0),
        ('semaphore_enabled: "false"\n', "false\n", "", 0),
        ("semaphore_enabled: yes\n", "true\n", "", 0),
        ("semaphore_enabled: no\n", "false\n", "", 0),
        ("hw_collector_enabled: false\n", "true\n", "", 0),
        ("semaphore_enable: false\n", "true\n", "", 0),
        ("{}\n", "true\n", "", 0),
        ("", "true\n", "", 0),
        ("semaphore_enabled: maybe\n", "", "must be true or false", 1),
        ("semaphore_enabled: [\n", "", "not valid YAML", 1),
    ],
)
def test_flag_parsers_agree(
    tmp_path: Path,
    text: str,
    stdout: str,
    stderr_part: str,
    code: int,
) -> None:
    components = tmp_path / "components.yml"
    components.write_text(text, encoding="utf-8")
    ks = _run_parser(_ks_parser(), components)
    assemble = _run_parser(_assemble_parser(), components)
    assert ks.returncode == assemble.returncode == code
    assert ks.stdout == assemble.stdout == stdout
    assert ks.stderr == assemble.stderr
    if stderr_part:
        assert stderr_part in ks.stderr
    else:
        assert ks.stderr == ""


def test_assemble_skips_the_hash_when_semaphore_is_disabled(tmp_path: Path) -> None:
    result = _run_stage(
        tmp_path,
        "semaphore_enabled: false\nhw_collector_enabled: true\n",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == SKIP_NOTE
    assert result.stderr == ""
    assert not (tmp_path / "vault" / "vault_semaphore.yml").exists()
    assert not (tmp_path / "vault" / "secrets" / "vault_semaphore.yml").exists()
    assert not (tmp_path / "mnt" / "secrets" / "vault_semaphore.yml").exists()


def test_assemble_still_requires_the_hash_when_semaphore_is_enabled(tmp_path: Path) -> None:
    result = _run_stage(tmp_path, "semaphore_enabled: true\n")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "secrets/semaphore-os-user.hash is missing." in result.stderr
    assert "mkpasswd --method=sha-512" in result.stderr
    assert SKIP_NOTE not in result.stdout


def test_assemble_still_requires_the_hash_when_components_file_is_absent(tmp_path: Path) -> None:
    result = _run_stage(tmp_path, None)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "secrets/semaphore-os-user.hash is missing." in result.stderr
    assert SKIP_NOTE not in result.stdout


def test_assemble_parses_yaml_instead_of_grepping(tmp_path: Path) -> None:
    components = (
        "# semaphore_enabled: false\n"
        "note: 'semaphore_enabled: false'\n"
        "semaphore_enabled: true\n"
    )
    result = _run_stage(tmp_path, components)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "secrets/semaphore-os-user.hash is missing." in result.stderr
    assert SKIP_NOTE not in result.stdout + result.stderr


def test_assemble_rejects_components_yaml_that_is_not_a_mapping(tmp_path: Path) -> None:
    result = _run_stage(tmp_path, "semaphore_enabled: [\n")
    assert result.returncode != 0
    assert "not valid YAML" in result.stderr
    assert not (tmp_path / "mnt" / "secrets" / "vault_semaphore.yml").exists()


def test_repo_components_file_disables_semaphore_by_default() -> None:
    data = yaml.safe_load(
        (ROOT / "collections" / "edge_host" / "group_vars" / "all" / "components.yml").read_text(
            encoding="utf-8"
        )
    )
    assert data["semaphore_enabled"] is False
