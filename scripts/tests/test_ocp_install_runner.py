"""payload/edge/ocp-install-runner: the root-side runner for the Airgap
UI Install button.

The tests run the real script as the current user with --allow-non-root.
"root" is then the test user, and the UI uid is the test user too unless
a test sets another one. A fake ansible-playbook and a fake vault-id
helper stand in for the real ones. The fake helper's secret must never
show up in the log, the status, argv, or the environment.
"""

from __future__ import annotations

import ast
import errno
import fcntl
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import pty
import select
import shutil
import signal
import stat
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "payload" / "edge" / "ocp-install-runner"
PATH_UNIT = ROOT / "payload" / "edge" / "ocp-install-runner.path"
SERVICE_UNIT = ROOT / "payload" / "edge" / "ocp-install-runner.service"
SYSCONFIG = ROOT / "payload" / "edge" / "ocp-install-runner.sysconfig"
SECRET = "fake-edge-secret-7f3a9c"
REQUEST_ID = "a1b2c3d4-0000-4000-8000-000000000001"

FAKE_VAULT = f"""#!/bin/sh
# Fake vault-id helper. Exit 3 when the test asks it to be locked.
if [ -f "$(dirname "$0")/vault-locked" ]; then
    echo "No shared password." >&2
    exit 3
fi
printf '%s\\n' '{SECRET}'
"""

FAKE_SYSTEMD = """#!/bin/sh
# Fake systemctl / systemd-run: record the call. argv never holds a secret.
here=$(dirname "$0")
echo "$(basename "$0") $*" >> "$here/systemd-calls.log"
[ "$(basename "$0")" = systemd-run ] && [ -f "$here/systemd-run-fail" ] && exit 1
exit 0
"""

FAKE_PLAYBOOK = """#!{python}
# Fake ansible-playbook. It calls the vault-id client the way ansible does,
# uses the answer without printing it, and records argv and env.
import json, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
secret = ""
if "--vault-id" in args:
    vault = args[args.index("--vault-id") + 1].split("@", 1)[1]
    secret = subprocess.run([vault, "--vault-id", "edge"], capture_output=True, text=True).stdout.strip()
staged, modes, src_mode, install_cfg = [], {{}}, "", ""
if "-e" in args:
    extra = args[args.index("-e") + 1][1:]
    with open(extra) as fh:
        extra_vars = json.load(fh)
    src = extra_vars["ocp_cluster_install_source_dir"]
    staged = sorted(os.listdir(src))
    modes = {{name: oct(os.stat(os.path.join(src, name)).st_mode & 0o777) for name in staged}}
    src_mode = oct(os.stat(src).st_mode & 0o777)
    install_cfg = open(os.path.join(src, "install-config.yaml")).read()
pass_path = open(os.path.join(here, "passpath")).read()
with open(os.path.join(here, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({{"argv": sys.argv, "env": dict(os.environ), "staged": staged,
                          "pass_file_exists": os.path.exists(pass_path),
                          "modes": modes, "src_mode": src_mode,
                          "have_secret": bool(secret),
                          "install_config": install_cfg}}) + "\\n")
print("PLAY [Install the OpenShift cluster] ****")
print("ok: [edge] => (item=(censored due to no_log))")
rc = int(open(os.path.join(here, "rc")).read()) if os.path.exists(os.path.join(here, "rc")) else 0
print("PLAY RECAP edge : ok=3 failed=%d" % (1 if rc else 0))
sys.exit(rc)
"""


def iso(delta_seconds: int = 0) -> str:
    when = datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Env:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.ws = tmp / "workspace"
        self.state = tmp / "state"
        self.bin = tmp / "bin"
        for path in (self.ws, self.bin):
            path.mkdir()
        os.chmod(self.ws, 0o750)
        self.vault = self.bin / "site-vault-id"
        self.vault.write_text(FAKE_VAULT)
        self.vault.chmod(0o755)
        self.playbook_bin = self.bin / "ansible-playbook"
        self.playbook_bin.write_text(FAKE_PLAYBOOK.format(python=sys.executable))
        self.playbook_bin.chmod(0o755)
        for name in ("systemctl", "systemd-run"):
            (self.bin / name).write_text(FAKE_SYSTEMD)
            (self.bin / name).chmod(0o755)
        # The unlock file lives in its own directory, like /run does.
        self.rundir = tmp / "run"
        self.rundir.mkdir()
        os.chmod(self.rundir, 0o755)
        self.passfile = self.rundir / "site-vault.pass"
        (self.bin / "passpath").write_text(str(self.passfile))
        self.unlock_file()
        self.play = tmp / "ocp-cluster-install.yaml"
        self.play.write_text("- hosts: all\n  tasks: []\n")
        self.inventory = tmp / "hosts.yml"
        self.inventory.write_text("all: {}\n")
        self.config = tmp / "ocp-install-runner.conf"
        self.files = {
            "install_config": ("cluster-install/install-config.yaml", b"apiVersion: v1\npullSecret: '{\"auths\":{}}'\n"),
            "agent_config": ("cluster-install/agent-config.yaml", b"apiVersion: v1beta1\nkind: AgentConfig\n"),
            "inventory": ("ocp-metal-ui/inventory.yml", b"all:\n  children:\n    ocp: {}\n"),
        }
        for rel, data in self.files.values():
            target = self.ws / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        self.write_config()

    def unlock_file(self, age: int = 0, mode: int = 0o600) -> None:
        """What `unlock` leaves behind, made directly."""
        self.passfile.write_text(SECRET + "\n")
        os.chmod(self.passfile, mode)
        when = time.time() - age
        os.utime(self.passfile, (when, when))

    def systemd_calls(self) -> list:
        path = self.bin / "systemd-calls.log"
        return path.read_text().splitlines() if path.exists() else []

    def write_config(self, enabled: str = "1", **extra: str) -> None:
        values = {
            "OCP_INSTALL_ENABLED": enabled,
            "OCP_INSTALL_WORKSPACE": str(self.ws),
            "OCP_INSTALL_UI_UID": str(os.getuid()),
            "OCP_INSTALL_STATE_DIR": str(self.state),
            "OCP_INSTALL_PLAYBOOK": str(self.play),
            "OCP_INSTALL_INVENTORY": str(self.inventory),
            "OCP_INSTALL_ANSIBLE_PLAYBOOK": str(self.playbook_bin),
            "OCP_INSTALL_VAULT_ID": str(self.vault),
        }
        values.update(extra)
        self.config.write_text("".join(f"{k}={v}\n" for k, v in values.items()))
        os.chmod(self.config, 0o600)

    def request_body(self, request_id: str = REQUEST_ID, **overrides) -> dict:
        body = {
            "request_id": request_id,
            "requested_at": iso(),
            "files": {
                key: {"path": rel, "sha256": sha(data)} for key, (rel, data) in self.files.items()
            },
        }
        body.update(overrides)
        return body

    def drop(self, body, name: str | None = None, raw: bytes | None = None) -> Path:
        requests = self.ws / "ocp-install-requests"
        requests.mkdir(exist_ok=True)
        if name is None:
            name = f"{body['request_id']}.json" if isinstance(body, dict) else f"{REQUEST_ID}.json"
        path = requests / name
        path.write_bytes(raw if raw is not None else json.dumps(body).encode())
        return path

    def run(self, *extra: str, check_rc: int | None = 0) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        # A password in the caller's environment must not reach the play.
        env["SITE_VAULT_PASS_FILE"] = str(self.tmp / "nope")
        env["OCP_INSTALL_ENABLED"] = "1"
        env["PATH"] = f"{self.bin}:{env['PATH']}"
        result = subprocess.run(
            [sys.executable, str(RUNNER), "--allow-non-root", "--config", str(self.config),
             "--pass-file", str(self.passfile), *extra],
            capture_output=True, text=True, env=env, timeout=120, start_new_session=True,
        )
        if check_rc is not None:
            assert result.returncode == check_rc, result.stderr
        return result

    def status(self, request_id: str = REQUEST_ID) -> dict:
        return json.loads((self.ws / "ocp-install-runner" / "status" / f"{request_id}.json").read_text())

    def log(self, request_id: str = REQUEST_ID) -> str:
        return (self.ws / "ocp-install-runner" / "logs" / f"{request_id}.log").read_text()

    def calls(self) -> list:
        path = self.bin / "calls.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def everything_written(self) -> str:
        chunks = []
        for base in (self.ws / "ocp-install-runner", self.state):
            if base.exists():
                for path in base.rglob("*"):
                    if path.is_file() and not path.is_symlink():
                        chunks.append(path.read_text(errors="replace"))
        return "\n".join(chunks)


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def assert_rejected(env: Env, request_id: str, fragment: str) -> None:
    status = env.status(request_id)
    assert status["state"] == "rejected", status
    assert fragment in status["message"], status["message"]
    assert env.calls() == []
    assert not list((env.ws / "ocp-install-requests").glob("*.json"))
    assert list((env.ws / "ocp-install-runner" / "failed").glob("*.json"))


# --- the flag and the config ------------------------------------------

def test_runner_is_python39_stdlib() -> None:
    tree = ast.parse(RUNNER.read_text(), feature_version=(3, 9))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    assert imported <= stdlib, imported - stdlib
    assert RUNNER.read_text().startswith("#!/usr/bin/python3\n")


@pytest.mark.parametrize("setup", ["missing", "zero", "other", "group-writable", "unknown-key", "symlink"])
def test_disabled_or_unsafe_config_does_nothing(env: Env, setup: str) -> None:
    request = env.drop(env.request_body())
    if setup == "missing":
        env.config.unlink()
    elif setup == "zero":
        env.write_config(enabled="0")
    elif setup == "other":
        env.write_config(enabled="yes")
    elif setup == "group-writable":
        os.chmod(env.config, 0o620)
    elif setup == "unknown-key":
        env.write_config(OCP_INSTALL_EXTRA_ARGS="-e x=1")
    elif setup == "symlink":
        real = env.tmp / "real.conf"
        env.config.rename(real)
        env.config.symlink_to(real)
    result = env.run()
    assert result.returncode == 0
    assert request.exists()
    assert not (env.ws / "ocp-install-runner").exists()
    assert not env.state.exists()
    assert env.calls() == []
    # A no-op must not touch an unlock either.
    assert env.passfile.exists()


def test_environment_cannot_enable_it(env: Env) -> None:
    # env.run() sets OCP_INSTALL_ENABLED=1 in the environment. Only the file counts.
    env.write_config(enabled="0")
    env.drop(env.request_body())
    env.run()
    assert env.calls() == []


def test_refuses_to_run_as_non_root_without_test_flag(env: Env) -> None:
    if os.geteuid() == 0:
        pytest.skip("running as root")
    result = subprocess.run([sys.executable, str(RUNNER), "--config", str(env.config)],
                            capture_output=True, text=True)
    assert result.returncode == 1
    assert "must run as root" in result.stderr


def test_no_requests_is_a_quiet_no_op(env: Env) -> None:
    env.run()
    assert env.calls() == []
    assert list((env.ws / "ocp-install-runner" / "status").iterdir()) == []


# --- the happy path and the secret ------------------------------------

def test_valid_request_runs_the_play_and_reports(env: Env) -> None:
    env.drop(env.request_body())
    env.run()
    calls = env.calls()
    assert len(calls) == 1
    call = calls[0]
    argv = call["argv"][1:]
    assert argv[:5] == ["-c", "local", "-i", str(env.inventory), str(env.play)]
    assert argv[5:7] == ["--vault-id", f"edge@{env.vault}"]
    assert argv[7] == "-e" and argv[8].startswith(f"@{env.state}/runs/{REQUEST_ID}/")
    assert call["have_secret"] is True
    # The unlock file is there for the whole play, and gone afterwards.
    assert call["pass_file_exists"] is True
    assert not env.passfile.exists()
    assert not (env.state / "play-started").exists()
    assert call["staged"] == ["agent-config.yaml", "extra-vars.json", "install-config.yaml", "inventory.yml"]
    assert set(call["modes"].values()) == {"0o600"}
    assert call["src_mode"] == "0o700"
    assert call["install_config"] == env.files["install_config"][1].decode()
    # A fixed environment: nothing from the caller, no vault variables.
    assert not any(key.startswith("SITE_VAULT") for key in call["env"])
    assert "OCP_INSTALL_ENABLED" not in call["env"]
    assert call["env"]["HOME"] == str(env.state / "home")
    status = env.status()
    assert status["state"] == "succeeded"
    assert status["exit_code"] == 0
    assert status["log_path"] == f"ocp-install-runner/logs/{REQUEST_ID}.log"
    assert status["files"] == {k: sha(d) for k, (_, d) in env.files.items()}
    for key in ("requested_at", "received_at", "started_at", "finished_at"):
        assert status[key]
    log = env.log()
    assert "PLAY RECAP" in log and "finished with exit code 0" in log
    assert (env.ws / "ocp-install-runner" / "done" / f"{REQUEST_ID}.json").is_file()
    assert not (env.ws / "ocp-install-requests" / f"{REQUEST_ID}.json").exists()
    # Staged copies (install-config holds the pull secret) are removed.
    assert not (env.state / "runs" / REQUEST_ID).exists()
    # Readable by the UI, writable only by root.
    # Status: readable by the UI, writable only by root.
    assert stat.S_IMODE((env.ws / "ocp-install-runner" / "status" / f"{REQUEST_ID}.json").stat().st_mode) == 0o644
    # Run log: root only, the ansible output may hold secrets.
    assert stat.S_IMODE((env.ws / "ocp-install-runner" / "logs" / f"{REQUEST_ID}.log").stat().st_mode) == 0o600
    for sub in ("", "status", "logs", "done", "failed"):
        assert stat.S_IMODE((env.ws / "ocp-install-runner" / sub).stat().st_mode) == 0o755
    assert stat.S_IMODE(env.state.stat().st_mode) == 0o700


def test_secret_never_reaches_log_status_or_argv(env: Env) -> None:
    env.drop(env.request_body())
    result = env.run()
    call = env.calls()[0]
    assert call["have_secret"] is True
    assert SECRET not in env.everything_written()
    assert SECRET not in json.dumps(call["argv"])
    assert SECRET not in json.dumps(call["env"])
    assert SECRET not in result.stdout + result.stderr


def test_failed_play_is_reported_and_moved_to_failed(env: Env) -> None:
    (env.bin / "rc").write_text("3")
    env.drop(env.request_body())
    env.run()
    status = env.status()
    assert status["state"] == "failed"
    assert status["exit_code"] == 3
    assert (env.ws / "ocp-install-runner" / "failed" / f"{REQUEST_ID}.json").is_file()
    assert not (env.state / "runs" / REQUEST_ID).exists()


def test_second_run_is_idempotent(env: Env) -> None:
    env.drop(env.request_body())
    env.run()
    before = env.status()
    env.run()
    assert len(env.calls()) == 1
    assert env.status() == before


# --- rejections -------------------------------------------------------

def _mutations(env: Env):
    good = env.request_body()
    files = good["files"]
    yield "unknown top-level key", dict(good, note="hi"), "unknown keys: note"
    yield "password key", dict(good, password="x"), "password-like"
    yield "vault key", dict(good, vault_pass="x"), "password-like"
    yield "nested secret", dict(good, files=dict(files, inventory=dict(files["inventory"], token="x"))), "password-like"
    yield "unknown file", dict(good, files=dict(files, kubeconfig={"path": "a/kubeconfig", "sha256": "0" * 64})), "unknown keys"
    yield "missing key", {k: v for k, v in good.items() if k != "requested_at"}, "missing keys: requested_at"
    yield "missing file", dict(good, files={k: v for k, v in files.items() if k != "inventory"}), "missing keys: inventory"
    yield "id mismatch", dict(good, request_id="b1b2c3d4-0000-4000-8000-000000000001"), "does not match the file name"
    yield "bad sha", dict(good, files=dict(files, inventory=dict(files["inventory"], sha256="ABC"))), "64 lowercase hex"
    yield "absolute path", dict(good, files=dict(files, inventory={"path": "/etc/shadow", "sha256": "0" * 64})), "relative path"
    yield "dotdot path", dict(good, files=dict(files, inventory={"path": "../x/inventory.yml", "sha256": "0" * 64})), "'..'"
    yield "dot path", dict(good, files=dict(files, inventory={"path": "./inventory.yml", "sha256": "0" * 64})), "'..'"
    yield "wrong name", dict(good, files=dict(files, install_config={"path": "cluster-install/x.yaml", "sha256": "0" * 64})), "install-config.yaml"
    yield "odd chars", dict(good, files=dict(files, inventory={"path": "a b/inventory.yml", "sha256": "0" * 64})), "characters outside"
    yield "path not string", dict(good, files=dict(files, inventory={"path": 7, "sha256": "0" * 64})), "must be a string"
    yield "stale", dict(good, requested_at=iso(-3600)), "older than"
    yield "future", dict(good, requested_at=iso(3600)), "in the future"
    yield "bad stamp", dict(good, requested_at="yesterday"), "UTC timestamp"
    yield "not object", ["x"], "must be a JSON object"


@pytest.mark.parametrize("index", range(19))
def test_request_rejections(env: Env, index: int) -> None:
    label, body, fragment = list(_mutations(env))[index]
    env.drop(body, name=f"{REQUEST_ID}.json")
    env.run()
    assert_rejected(env, REQUEST_ID, fragment)


@pytest.mark.parametrize(
    "raw, fragment",
    [
        (b"{not json", "not valid JSON"),
        (b"\xff\xfe", "not UTF-8"),
        (b'{"request_id": 1, "request_id": 2}', "duplicate key"),
        (b'{"x": NaN}', "invalid JSON constant"),
        (b" " * (17 * 1024), "larger than"),
    ],
)
def test_malformed_request_files(env: Env, raw: bytes, fragment: str) -> None:
    env.drop(None, raw=raw)
    env.run()
    assert_rejected(env, REQUEST_ID, fragment)


def test_bad_file_name_is_rejected(env: Env) -> None:
    env.drop(env.request_body(), name="bad name!.json")
    env.run()
    failed = list((env.ws / "ocp-install-runner" / "failed").glob("invalid-*.json"))
    assert len(failed) == 1
    status_files = list((env.ws / "ocp-install-runner" / "status").glob("invalid-*.json"))
    assert json.loads(status_files[0].read_text())["state"] == "rejected"
    assert env.calls() == []


def test_request_owned_by_another_uid_is_rejected(env: Env) -> None:
    env.write_config(OCP_INSTALL_UI_UID=str(os.getuid() + 1))
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "request file is not owned by the UI uid")


def test_request_symlink_is_rejected(env: Env) -> None:
    real = env.tmp / "elsewhere.json"
    real.write_text(json.dumps(env.request_body()))
    (env.ws / "ocp-install-requests").mkdir()
    (env.ws / "ocp-install-requests" / f"{REQUEST_ID}.json").symlink_to(real)
    env.run()
    assert_rejected(env, REQUEST_ID, "symlink")
    assert real.exists()


def test_request_hardlink_is_rejected(env: Env) -> None:
    path = env.drop(env.request_body())
    os.link(path, env.tmp / "second-link")
    env.run()
    assert_rejected(env, REQUEST_ID, "hard link")


def test_hash_mismatch_is_rejected(env: Env) -> None:
    env.drop(env.request_body())
    (env.ws / "cluster-install" / "agent-config.yaml").write_bytes(b"changed after the UI checked it\n")
    env.run()
    assert_rejected(env, REQUEST_ID, "sha256 does not match")


def test_symlinked_file_escape_is_rejected(env: Env) -> None:
    outside = env.tmp / "outside-install-config.yaml"
    data = env.files["install_config"][1]
    outside.write_bytes(data)
    target = env.ws / "cluster-install" / "install-config.yaml"
    target.unlink()
    target.symlink_to(outside)
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "is a symlink")


def test_symlinked_directory_escape_is_rejected(env: Env) -> None:
    outside = env.tmp / "outside"
    shutil.copytree(env.ws / "cluster-install", outside)
    shutil.rmtree(env.ws / "cluster-install")
    (env.ws / "cluster-install").symlink_to(outside)
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "symlink or not a directory")


def test_hardlinked_input_is_rejected(env: Env) -> None:
    os.link(env.ws / "ocp-metal-ui" / "inventory.yml", env.tmp / "inv-link")
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "hard link")


def test_non_regular_input_is_rejected(env: Env) -> None:
    fifo = env.ws / "ocp-metal-ui" / "inventory.yml"
    fifo.unlink()
    os.mkfifo(fifo)
    body = env.request_body()
    env.drop(body)
    env.run()
    assert_rejected(env, REQUEST_ID, "not a regular file")


def test_missing_input_is_rejected(env: Env) -> None:
    (env.ws / "ocp-metal-ui" / "inventory.yml").unlink()
    body = env.request_body()
    body["files"]["inventory"]["sha256"] = "0" * 64
    env.drop(body)
    env.run()
    assert_rejected(env, REQUEST_ID, "does not exist")


def test_duplicate_request_id_is_rejected_and_keeps_status(env: Env) -> None:
    env.drop(env.request_body())
    env.run()
    first = env.status()
    env.drop(env.request_body())
    env.run()
    assert len(env.calls()) == 1
    assert env.status() == first
    assert (env.ws / "ocp-install-runner" / "done" / f"{REQUEST_ID}.json").is_file()
    assert (env.ws / "ocp-install-runner" / "failed" / f"{REQUEST_ID}.json").is_file()


def test_missing_play_is_rejected(env: Env) -> None:
    env.play.unlink()
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "is not on this host")
    assert not (env.state / "runs" / REQUEST_ID).exists()


def test_locked_vault_is_rejected_without_running(env: Env) -> None:
    (env.bin / "vault-locked").write_text("")
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "could not give the unlocked password")
    assert not (env.state / "runs" / REQUEST_ID).exists()


# --- lock, queue, and recovery ----------------------------------------

def test_lock_held_means_no_op(env: Env) -> None:
    env.state.mkdir(mode=0o700)
    lock = os.open(env.state / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        request = env.drop(env.request_body())
        result = env.run()
        assert "holds the lock" in result.stderr
        assert request.exists()
        assert env.calls() == []
    finally:
        os.close(lock)
    env.run()
    assert len(env.calls()) == 1


def test_one_install_per_run_and_queued_requests_are_busy(env: Env) -> None:
    second_id = "a1b2c3d4-0000-4000-8000-000000000002"
    first = env.drop(env.request_body())
    second = env.drop(env.request_body(request_id=second_id))
    old = time.time() - 5
    os.utime(first, (old, old))
    env.run()
    assert len(env.calls()) == 1
    assert env.status()["state"] == "succeeded"
    assert env.status(second_id)["state"] == "rejected"
    assert "another install was running" in env.status(second_id)["message"]


def test_stale_running_status_is_closed(env: Env) -> None:
    env.run()
    status_dir = env.ws / "ocp-install-runner" / "status"
    (status_dir / "old-run-00000001.json").write_text(json.dumps({
        "schema_version": 1, "request_id": "old-run-00000001", "state": "running",
        "log_path": "ocp-install-runner/logs/old-run-00000001.log",
    }))
    env.run()
    status = json.loads((status_dir / "old-run-00000001.json").read_text())
    assert status["state"] == "failed"
    assert "stopped before the play finished" in status["message"]


STALE_ID = "stale-run-00000001"
QUEUED_ID = "queued-00000002"


def stale_setup(env: Env, with_log: bool) -> Path:
    """A request that was running when the runner was killed, still queued,
    with one good request queued behind it."""
    env.run()  # creates the layout
    stale = env.drop(env.request_body(STALE_ID))
    status_dir = env.ws / "ocp-install-runner" / "status"
    (status_dir / f"{STALE_ID}.json").write_text(json.dumps({
        "schema_version": 1, "request_id": STALE_ID, "state": "running",
        "log_path": f"ocp-install-runner/logs/{STALE_ID}.log",
    }))
    if with_log:
        log_dir = env.ws / "ocp-install-runner" / "logs"
        (log_dir / f"{STALE_ID}.log").write_text("partial output\n")
        os.chmod(log_dir / f"{STALE_ID}.log", 0o600)
    env.drop(env.request_body(QUEUED_ID))
    return stale


@pytest.mark.parametrize("with_log", [True, False], ids=["log-present", "log-absent"])
def test_stale_running_request_is_retired_and_never_rerun(env: Env, with_log: bool) -> None:
    stale = stale_setup(env, with_log)
    result = env.run()
    assert "Traceback" not in result.stderr
    requests = env.ws / "ocp-install-requests"
    assert not stale.exists()
    assert (env.ws / "ocp-install-runner" / "failed" / f"{STALE_ID}.json").is_file()
    stale_status = env.status(STALE_ID)
    assert stale_status["state"] == "failed"
    assert "stopped before the play finished" in stale_status["message"]
    # The stale request was not run again; the queued one was.
    calls = env.calls()
    assert len(calls) == 1
    assert QUEUED_ID in json.dumps(calls)
    assert STALE_ID not in json.dumps(calls)
    assert env.status(QUEUED_ID)["state"] == "succeeded"
    assert not (requests / f"{QUEUED_ID}.json").exists()
    # A later start changes nothing.
    env.run()
    assert len(env.calls()) == 1
    assert env.status(STALE_ID)["state"] == "failed"


def test_log_that_cannot_be_opened_fails_the_request_without_crashing(env: Env) -> None:
    env.run()
    decoy = env.tmp / "decoy.log"
    decoy.write_text("")
    log_dir = env.ws / "ocp-install-runner" / "logs"
    (log_dir / f"{REQUEST_ID}.log").symlink_to(decoy)
    request = env.drop(env.request_body())
    result = env.run()
    assert "Traceback" not in result.stderr
    assert env.calls() == []
    assert env.status()["state"] == "failed"
    assert "could not open the run log" in env.status()["message"]
    assert not request.exists()
    assert (env.ws / "ocp-install-runner" / "failed" / f"{REQUEST_ID}.json").is_file()
    assert decoy.read_text() == ""


def test_leftover_log_is_appended_not_fatal(env: Env) -> None:
    """Defense in depth: even if a log from an earlier attempt is left, the
    request runs and the old content stays."""
    env.run()
    log_dir = env.ws / "ocp-install-runner" / "logs"
    (log_dir / f"{REQUEST_ID}.log").write_text("earlier attempt\n")
    env.drop(env.request_body())
    result = env.run()
    assert "Traceback" not in result.stderr
    assert len(env.calls()) == 1
    assert env.status()["state"] == "succeeded"
    text = env.log()
    assert text.startswith("earlier attempt\n") and "finished with exit code 0" in text
    assert stat.S_IMODE((log_dir / f"{REQUEST_ID}.log").stat().st_mode) == 0o600


@pytest.mark.parametrize("stamp", ["2026-02-30T10:00:00Z", "2026-13-01T00:00:00Z", "2026-12-09T25:00:00Z"])
def test_impossible_requested_at_is_rejected_cleanly(env: Env, stamp: str) -> None:
    request = env.drop(env.request_body(requested_at=stamp))
    result = env.run()
    assert "Traceback" not in result.stderr
    assert_rejected(env, REQUEST_ID, "not a real date")
    assert not request.exists()
    assert env.calls() == []


def test_timeout_is_capped_below_the_service_limit(env: Env) -> None:
    env.write_config(OCP_INSTALL_TIMEOUT="30000")
    env.drop(env.request_body())
    result = env.run()
    assert "using the cap" in result.stderr
    assert env.status()["state"] == "succeeded"


def test_timeout_of_zero_turns_the_runner_off(env: Env) -> None:
    env.write_config(OCP_INSTALL_TIMEOUT="0")
    request = env.drop(env.request_body())
    result = env.run()
    assert "at least 1 second" in result.stderr
    assert request.exists()
    assert env.calls() == []


def test_ui_planted_runner_dir_symlink_is_refused(env: Env) -> None:
    decoy = env.tmp / "decoy"
    decoy.mkdir()
    (env.ws / "ocp-install-runner").symlink_to(decoy)
    env.drop(env.request_body())
    result = env.run(check_rc=2)
    assert "not safe" in result.stderr
    assert list(decoy.iterdir()) == []
    assert env.calls() == []


def test_group_writable_runner_dir_is_refused(env: Env) -> None:
    (env.ws / "ocp-install-runner").mkdir(mode=0o775)
    os.chmod(env.ws / "ocp-install-runner", 0o775)
    env.drop(env.request_body())
    env.run(check_rc=2)
    assert env.calls() == []


def test_play_timeout_is_failed(env: Env) -> None:
    slow = env.bin / "ansible-playbook"
    slow.write_text("#!/bin/sh\nsleep 30\n")
    env.write_config(OCP_INSTALL_TIMEOUT="1")
    env.drop(env.request_body())
    env.run()
    status = env.status()
    assert status["state"] == "failed"
    assert status["exit_code"] == 124


# --- units and the sysconfig default ----------------------------------

def _unit(path: Path) -> dict:
    values: dict = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.startswith(("#", "[")):
            key, value = line.split("=", 1)
            values.setdefault(key, []).append(value)
    return values


def test_service_unit_is_hardened_oneshot_without_install() -> None:
    unit = _unit(SERVICE_UNIT)
    assert unit["ExecStopPost"] == ["/usr/local/sbin/ocp-install-runner scrub"]
    text = SERVICE_UNIT.read_text()
    assert unit["Type"] == ["oneshot"]
    assert unit["User"] == ["root"]
    for key in ("NoNewPrivileges", "PrivateTmp", "ProtectHome"):
        assert unit[key] == ["yes"], key
    assert unit["ExecStart"] == ["/usr/local/sbin/ocp-install-runner"]
    assert "[Install]" not in text
    assert "--allow-non-root" not in text
    assert "EnvironmentFile" not in unit


def test_path_unit_watches_the_runner_default_requests_dir() -> None:
    unit = _unit(PATH_UNIT)
    source = RUNNER.read_text()
    workspace = "/var/lib/ocp-metal-ui/ansible-workspace"
    assert f'"OCP_INSTALL_WORKSPACE": "{workspace}"' in source
    assert 'REQUESTS_DIR = "ocp-install-requests"' in source
    assert unit["PathChanged"] == [f"{workspace}/ocp-install-requests"]
    assert unit["Unit"] == ["ocp-install-runner.service"]


def test_shipped_sysconfig_is_off() -> None:
    lines = [l for l in SYSCONFIG.read_text().splitlines() if l and not l.startswith("#")]
    assert lines == ["OCP_INSTALL_ENABLED=0"]


@pytest.mark.skipif(shutil.which("systemd-analyze") is None, reason="systemd-analyze not installed")
def test_units_verify(tmp_path: Path) -> None:
    sbin = tmp_path / "ocp-install-runner"
    shutil.copy(RUNNER, sbin)
    for unit in (PATH_UNIT, SERVICE_UNIT):
        text = unit.read_text().replace("/usr/local/sbin/ocp-install-runner", str(sbin))
        (tmp_path / unit.name).write_text(text)
    result = subprocess.run(
        ["systemd-analyze", "verify", "--man=no", str(tmp_path / PATH_UNIT.name), str(tmp_path / SERVICE_UNIT.name)],
        capture_output=True, text=True,
    )
    if result.returncode != 0 and "Permission denied" in result.stderr and "/run/systemd" in result.stderr:
        pytest.skip("systemd-analyze cannot run in this sandbox")
    assert result.returncode == 0, result.stderr


# --- unlock (the maintainer's option a) ----------------------------------------

def load_module():
    loader = importlib.machinery.SourceFileLoader("ocp_install_runner_mod", str(RUNNER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def run_unlock(env: Env, answers: list, extra_args: tuple = ()) -> tuple:
    """Run `unlock` on a real pty, typing the answers at the prompts.
    Returns (exit code, everything the terminal showed)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["PATH"] = f"{env.bin}:{os.environ['PATH']}"
        os.execv(sys.executable, [sys.executable, str(RUNNER), "--allow-non-root", "--config", str(env.config),
                                  "--pass-file", str(env.passfile), *extra_args, "unlock"])
    shown = b""

    def read_some(timeout: float = 5.0) -> bool:
        ready, _, _ = select.select([fd], [], [], timeout)
        if not ready:
            return False
        try:
            data = os.read(fd, 4096)
        except OSError:
            return False
        nonlocal shown
        shown += data
        return bool(data)

    for answer in answers:
        mark = len(shown)
        while shown[mark:].count(b": ") < 1:
            if not read_some():
                break
        time.sleep(0.3)  # let the child finish turning echo off
        os.write(fd, answer.encode() + b"\n")
    while read_some(10):
        pass
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    return os.waitstatus_to_exitcode(status), shown.decode(errors="replace")


def test_unlock_writes_the_file_atomically_with_mode_and_owner(env: Env) -> None:
    env.passfile.unlink()
    env.write_config(enabled="0")  # unlock does not depend on the install flag
    rc, shown = run_unlock(env, [SECRET, SECRET])
    assert rc == 0, shown
    assert env.passfile.read_text() == SECRET + "\n"
    st = env.passfile.stat()
    assert stat.S_IMODE(st.st_mode) == 0o600
    assert st.st_uid == os.getuid() and st.st_gid == os.getgid()
    assert [p.name for p in env.rundir.iterdir()] == [env.passfile.name]
    # The terminal never showed the password, and the timer call has none.
    assert SECRET not in shown
    calls = env.systemd_calls()
    assert calls[0].startswith("systemctl stop ocp-install-runner-expire.timer")
    assert "--on-active=15m" in calls[1] and "--unit=ocp-install-runner-expire" in calls[1]
    assert calls[1].split()[-2:] == [str(RUNNER), "expire"] or calls[1].endswith("expire --allow-non-root")
    assert SECRET not in "\n".join(calls)


def test_unlock_replaces_an_old_file_through_a_rename(env: Env) -> None:
    old = env.passfile.stat().st_ino
    rc, shown = run_unlock(env, [SECRET, SECRET])
    assert rc == 0, shown
    # A direct overwrite would keep the inode. A temp file and rename does not.
    assert env.passfile.stat().st_ino != old


def test_write_atomic_leaves_the_old_file_and_no_temp_when_the_rename_fails(env: Env, monkeypatch) -> None:
    mod = load_module()
    env.passfile.write_text("old\n")
    dir_fd = os.open(env.rundir, os.O_RDONLY | os.O_DIRECTORY)

    def boom(*args, **kwargs):
        raise OSError("rename failed")

    monkeypatch.setattr(mod.os, "rename", boom)
    with pytest.raises(OSError):
        mod.write_atomic(dir_fd, env.passfile.name, b"new\n", 0o600)
    os.close(dir_fd)
    assert env.passfile.read_text() == "old\n"
    assert [p.name for p in env.rundir.iterdir()] == [env.passfile.name]


def test_unlock_refuses_when_the_entries_differ(env: Env) -> None:
    env.passfile.unlink()
    rc, shown = run_unlock(env, [SECRET, SECRET + "x"])
    assert rc == 1
    assert not env.passfile.exists()
    assert SECRET not in shown


def test_unlock_refuses_an_empty_password(env: Env) -> None:
    env.passfile.unlink()
    rc, _ = run_unlock(env, ["", ""])
    assert rc == 1 and not env.passfile.exists()


def test_unlock_without_a_terminal_is_refused(env: Env) -> None:
    env.passfile.unlink()
    result = subprocess.run(
        [sys.executable, str(RUNNER), "--allow-non-root", "--pass-file", str(env.passfile), "unlock"],
        input=f"{SECRET}\n{SECRET}\n", capture_output=True, text=True, start_new_session=True, timeout=30,
    )
    assert result.returncode == 1
    assert "needs a terminal" in result.stderr
    assert not env.passfile.exists()
    assert SECRET not in result.stdout + result.stderr


@pytest.mark.skipif(os.geteuid() == 0, reason="running as root")
def test_unlock_without_root_is_refused(env: Env) -> None:
    before = os.path.exists("/run/site-vault.pass")
    result = subprocess.run([sys.executable, str(RUNNER), "unlock"], capture_output=True, text=True,
                            start_new_session=True, timeout=30)
    assert result.returncode == 1
    assert "must run as root" in result.stderr
    assert os.path.exists("/run/site-vault.pass") == before
    # The test-only pass file option is not honoured without the test flag.
    refused = subprocess.run([sys.executable, str(RUNNER), "--pass-file", str(env.tmp / "x"), "unlock"],
                             capture_output=True, text=True, timeout=30)
    assert refused.returncode == 1 and "test option" in refused.stderr


def test_unlock_refuses_when_run_is_not_tmpfs(env: Env, monkeypatch) -> None:
    mod = load_module()
    monkeypatch.setattr(mod, "is_tmpfs", lambda directory, mountinfo=None: False)
    args = type("Args", (), {"allow_non_root": False, "pass_file": None})()
    real_open = mod.os.open

    def no_tty_or_run(path, *a, **k):
        assert str(path) not in ("/dev/tty", "/run"), path
        return real_open(path, *a, **k)

    monkeypatch.setattr(mod.os, "open", no_tty_or_run)
    # owner 0 stands in for root; the check fires before the terminal or any file is touched.
    assert mod.cmd_unlock(args, 0) == 1


def test_tmpfs_detection_uses_the_longest_mount() -> None:
    mod = load_module()
    info = "\n".join([
        "20 1 8:1 / / rw - ext4 /dev/sda1 rw",
        "21 20 0:21 / /run rw - tmpfs tmpfs rw",
        "22 21 8:2 / /run/data rw - ext4 /dev/sdb rw",
        "23 20 0:22 / /run\\040odd rw - tmpfs tmpfs rw",
    ])
    assert mod.fs_type_of("/run", info) == "tmpfs"
    assert mod.is_tmpfs("/run", info)
    assert mod.fs_type_of("/run/data", info) == "ext4"
    assert mod.fs_type_of("/var/lib", info) == "ext4"
    assert not mod.is_tmpfs("/var/lib", info)
    assert mod.fs_type_of("/run odd/x", info) == "tmpfs"


def test_unlock_fails_closed_when_the_expiry_timer_cannot_start(env: Env) -> None:
    env.passfile.unlink()
    (env.bin / "systemd-run-fail").write_text("")
    rc, shown = run_unlock(env, [SECRET, SECRET])
    assert rc == 1
    assert not env.passfile.exists()
    assert "expiry timer" in shown


# --- the runner refuses while locked or expired -------------------------

def test_missing_unlock_file_refuses_with_the_unlock_instruction(env: Env) -> None:
    env.passfile.unlink()
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "ocp-install-runner unlock")
    status = env.status()
    assert status["code"] == "locked"
    assert "Run 'sudo /usr/local/sbin/ocp-install-runner unlock'" in status["message"]
    assert not (env.state / "runs" / REQUEST_ID).exists()


def test_expired_unlock_is_refused_and_shredded(env: Env) -> None:
    env.unlock_file(age=901)
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "unlock expired")
    assert env.status()["code"] == "unlock-expired"
    assert not env.passfile.exists()


def test_unlock_just_inside_the_idle_limit_is_accepted(env: Env) -> None:
    env.unlock_file(age=800)
    env.drop(env.request_body())
    env.run()
    assert env.status()["state"] == "succeeded"


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604])
def test_unlock_file_with_loose_mode_is_refused(env: Env, mode: int) -> None:
    env.unlock_file(mode=mode)
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "0600 regular file")
    assert env.status()["code"] == "unlock-unsafe"
    assert env.passfile.exists()  # not ours to remove blindly


def test_unlock_file_that_is_a_symlink_is_refused(env: Env) -> None:
    real = env.tmp / "real.pass"
    real.write_text(SECRET + "\n")
    real.chmod(0o600)
    env.passfile.unlink()
    env.passfile.symlink_to(real)
    env.drop(env.request_body())
    env.run()
    assert env.status()["code"] == "unlock-unsafe"
    assert env.calls() == []


def test_rejected_request_and_empty_queue_keep_the_unlock(env: Env) -> None:
    env.run()  # nothing queued, e.g. the path unit fired for a withdrawn request
    assert env.passfile.exists()
    env.drop(dict(env.request_body(), note="x"))
    env.run()
    assert env.status()["state"] == "rejected"
    assert env.passfile.exists()


# --- the password file is removed after every play -----------------------

def test_password_file_is_shredded_after_a_failed_play(env: Env) -> None:
    (env.bin / "rc").write_text("3")
    env.drop(env.request_body())
    env.run()
    assert env.status()["state"] == "failed"
    assert env.calls()[0]["pass_file_exists"] is True
    assert not env.passfile.exists()
    assert not (env.state / "play-started").exists()


def test_password_file_is_shredded_after_a_timeout(env: Env) -> None:
    slow = env.bin / "ansible-playbook"
    slow.write_text("#!/bin/sh\nsleep 30\n")
    env.write_config(OCP_INSTALL_TIMEOUT="1")
    env.drop(env.request_body())
    env.run()
    assert env.status()["exit_code"] == 124
    assert not env.passfile.exists()


def test_password_file_is_overwritten_before_removal(env: Env, monkeypatch) -> None:
    mod = load_module()
    seen = {}
    real_unlink = os.unlink

    def spy(path, *args, **kwargs):
        if str(path) == str(env.passfile):
            seen["content"] = env.passfile.read_bytes()
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(mod.os, "unlink", spy)
    assert mod.shred_file(str(env.passfile)) is True
    assert seen["content"] != (SECRET + "\n").encode()
    assert len(seen["content"]) == len(SECRET) + 1
    assert not env.passfile.exists()
    assert mod.shred_file(str(env.passfile)) is False


def test_sigterm_stops_the_play_and_removes_the_password_file(env: Env) -> None:
    started = env.tmp / "play-running"
    slow = env.bin / "ansible-playbook"
    slow.write_text(f"#!/bin/sh\necho $$ > {started}\nsleep 60\n")
    env.drop(env.request_body())
    runner_env = dict(os.environ, PATH=f"{env.bin}:{os.environ['PATH']}")
    process = subprocess.Popen(
        [sys.executable, str(RUNNER), "--allow-non-root", "--config", str(env.config),
         "--pass-file", str(env.passfile)],
        env=runner_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(100):
        if started.exists() and started.read_text().strip():
            break
        time.sleep(0.1)
    assert started.exists()
    play_pid = int(started.read_text())
    assert env.passfile.exists()
    process.send_signal(signal.SIGTERM)
    process.wait(timeout=30)
    assert not env.passfile.exists()
    time.sleep(0.3)
    with pytest.raises(ProcessLookupError):
        os.kill(play_pid, 0)


# --- scrub and expire ---------------------------------------------------

def test_scrub_removes_the_file_only_after_an_unfinished_play(env: Env) -> None:
    env.state.mkdir(mode=0o700)
    env.run("scrub")
    assert env.passfile.exists()  # a service start that did nothing keeps the unlock
    (env.state / "play-started").write_text("")
    env.run("scrub")
    assert not env.passfile.exists()
    assert not (env.state / "play-started").exists()


def test_scrub_works_with_a_damaged_config(env: Env) -> None:
    # A bad config must not stop the backstop. It falls back to the default
    # state dir (not the test one), finds no marker there, and exits 0.
    os.chmod(env.config, 0o666)
    result = env.run("scrub")
    assert result.returncode == 0
    assert env.passfile.exists()


def test_expire_removes_an_idle_unlock(env: Env) -> None:
    env.unlock_file(age=901)
    env.run("expire")
    assert not env.passfile.exists()


def test_expire_leaves_a_newer_unlock(env: Env) -> None:
    env.unlock_file(age=60)  # unlocked again after the timer was set
    env.run("expire")
    assert env.passfile.exists()


def test_expire_leaves_the_file_for_a_running_play_and_takes_it_otherwise(env: Env) -> None:
    env.unlock_file(age=901)
    env.state.mkdir(mode=0o700)
    (env.state / "play-started").write_text("")
    lock = os.open(env.state / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        env.run("expire")
        assert env.passfile.exists()
    finally:
        os.close(lock)
    # The marker is stale (no runner holds the lock): expire takes the file.
    env.run("expire")
    assert not env.passfile.exists()


def test_expire_without_a_marker_does_not_wait_for_a_runner_lock(env: Env) -> None:
    env.unlock_file(age=901)
    env.state.mkdir(mode=0o700)
    lock = os.open(env.state / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        env.run("expire")
    finally:
        os.close(lock)
    assert not env.passfile.exists()


def test_scrub_keeps_the_file_while_another_runner_holds_the_lock(env: Env) -> None:
    env.state.mkdir(mode=0o700)
    (env.state / "play-started").write_text("")
    lock = os.open(env.state / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        result = env.run("scrub")
        assert result.returncode == 0
        assert env.passfile.exists()
        assert (env.state / "play-started").exists()
    finally:
        os.close(lock)
    # Lock released and the marker is there: the play did not finish cleanly.
    env.run("scrub")
    assert not env.passfile.exists()


def test_marker_is_written_before_the_unlock_check(env: Env, monkeypatch) -> None:
    env.drop(env.request_body())
    env.run()  # layout
    env.drop(env.request_body("marker-00000002"))
    mod = load_module()
    seen = []
    real = mod.Runner.check_unlocked

    def spy(self):
        seen.append(os.path.exists(env.state / "play-started"))
        return real(self)

    monkeypatch.setattr(mod.Runner, "check_unlocked", spy)
    assert mod.main(["run", "--allow-non-root", "--config", str(env.config), "--pass-file", str(env.passfile)]) == 0
    assert seen and all(seen)


def test_rejected_request_leaves_no_marker(env: Env) -> None:
    (env.bin / "vault-locked").write_text("")
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "could not give the unlocked password")
    assert not (env.state / "play-started").exists()
    assert env.passfile.exists()


def test_log_open_failure_leaves_no_marker(env: Env) -> None:
    env.run()
    decoy = env.tmp / "decoy.log"
    decoy.write_text("")
    (env.ws / "ocp-install-runner" / "logs" / f"{REQUEST_ID}.log").symlink_to(decoy)
    env.drop(env.request_body())
    env.run()
    assert env.status()["state"] == "failed"
    assert not (env.state / "play-started").exists()


def test_write_atomic_removes_its_temp_file_when_the_write_fails(tmp_path, monkeypatch) -> None:
    mod = load_module()
    dir_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    real_write = os.write

    def failing_write(fd, data):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(mod.os, "write", failing_write)
    try:
        with pytest.raises(OSError):
            mod.write_atomic(dir_fd, "site-vault.pass", b"secret\n", 0o600)
    finally:
        os.close(dir_fd)
    assert list(tmp_path.iterdir()) == []


def test_write_atomic_removes_its_temp_file_when_the_rename_fails(tmp_path, monkeypatch) -> None:
    mod = load_module()
    dir_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)

    def failing_rename(*args, **kwargs):
        raise OSError(errno.EIO, "rename failed")

    monkeypatch.setattr(mod.os, "rename", failing_rename)
    try:
        with pytest.raises(OSError):
            mod.write_atomic(dir_fd, "site-vault.pass", b"secret\n", 0o600)
    finally:
        os.close(dir_fd)
    assert list(tmp_path.iterdir()) == []


def test_rejected_request_keeps_a_marker_left_by_a_killed_run(env: Env) -> None:
    env.state.mkdir(mode=0o700)
    (env.state / "play-started").write_text("")  # a killed run's marker
    (env.bin / "vault-locked").write_text("")
    env.drop(env.request_body())
    env.run()
    assert_rejected(env, REQUEST_ID, "could not give the unlocked password")
    assert (env.state / "play-started").exists()


# --- the secret never leaks -------------------------------------------

def test_secret_stays_out_of_everything_the_runner_writes(env: Env) -> None:
    env.drop(env.request_body())
    result = env.run()
    assert env.calls()[0]["have_secret"] is True
    assert SECRET not in env.everything_written()
    assert SECRET not in result.stdout + result.stderr
    assert SECRET not in "\n".join(env.systemd_calls())
    call = env.calls()[0]
    assert SECRET not in json.dumps(call["argv"]) + json.dumps(call["env"])
    for name in ("done", "failed", "status", "logs"):
        for path in (env.ws / "ocp-install-runner" / name).glob("*"):
            assert SECRET not in path.read_text()


def test_ocpadmin_style_unattended_use_of_the_same_file(env: Env) -> None:
    # site-vault-id reads exactly this path; the runner's constant matches it.
    mod = load_module()
    assert mod.VAULT_PASS_FILE == "/run/site-vault.pass"
    client = (ROOT / "scripts" / "site-vault-id.sh").read_text()
    assert "/run/site-vault.pass" in client


# --- v2 allowlisted multi-job runner & redacted log tests -------------


def _setup_allowlist_playbooks(env: Env) -> Path:
    pb_root = env.tmp / "edge-ansible"
    pb_dir = pb_root / "playbooks"
    pb_dir.mkdir(parents=True, exist_ok=True)
    for rel in (
        "mirror-imageset-to-edge.yaml",
        "ocp-preinstall-config.yaml",
        "ocp-cluster-install.yaml",
        "ocp-postinstall-config.yaml",
        "ocp-operators.yaml",
    ):
        p = pb_dir / rel
        p.write_text("---\n- hosts: localhost\n  tasks: []\n", encoding="utf-8")
        p.chmod(0o644)
    return pb_root


def test_v2_install_cluster_runs_and_writes_redacted_log_0644(env: Env) -> None:
    req_id = "v2-install-0001"
    body = env.request_body(req_id, schema_version=2, job_id="install-cluster", params={})
    env.drop(body)
    env.run()
    st = env.status(req_id)
    assert st["state"] == "succeeded"
    assert st["job_id"] == "install-cluster"
    assert st["step_id"] == "03"
    assert st["heartbeat_at"]
    assert st["redacted_log_path"] == f"ocp-install-runner/logs/{req_id}.redacted.log"
    raw_log = env.ws / st["log_path"]
    red_log = env.ws / st["redacted_log_path"]
    assert stat.S_IMODE(raw_log.stat().st_mode) == 0o600
    assert stat.S_IMODE(red_log.stat().st_mode) == 0o644
    assert "finished with exit code 0" in red_log.read_text(encoding="utf-8")


def test_v2_non_install_jobs_disabled_by_default(env: Env) -> None:
    pb_root = _setup_allowlist_playbooks(env)
    env.write_config(OCP_INSTALL_PLAYBOOK_DIR=str(pb_root))
    for idx, job_id in enumerate(
        ("mirror-images-from-disk", "preconfigure-cluster", "postconfigure-cluster", "install-operators"),
        1,
    ):
        req_id = f"v2-disabled-000{idx}"
        env.drop(
            {
                "schema_version": 2,
                "request_id": req_id,
                "requested_at": iso(),
                "job_id": job_id,
                "params": {},
            }
        )
        env.run()
        st = env.status(req_id)
        assert st["state"] == "rejected"
        assert "is disabled" in st["message"]


def test_v2_step02_runs_without_unlock_or_files_when_enabled(env: Env) -> None:
    pb_root = _setup_allowlist_playbooks(env)
    env.passfile.unlink()
    env.write_config(
        OCP_INSTALL_PLAYBOOK_DIR=str(pb_root),
        OCP_JOB_02_ENABLED="1",
    )
    req_id = "v2-step02-0001"
    env.drop(
        {
            "schema_version": 2,
            "request_id": req_id,
            "requested_at": iso(),
            "job_id": "preconfigure-cluster",
            "params": {},
        }
    )
    env.run()
    st = env.status(req_id)
    assert st["state"] == "succeeded"
    assert st["job_id"] == "preconfigure-cluster"
    assert st["step_id"] == "02"
    call = env.calls()[-1]
    assert "--vault-id" not in call["argv"]
    assert "-e" not in call["argv"]
    assert call["argv"][-1].endswith("playbooks/ocp-preinstall-config.yaml")


@pytest.mark.parametrize(
    "bad_job",
    [
        "evil-job",
        "../playbooks/ocp-cluster-install.yaml",
        "/etc/passwd",
        "playbooks/ocp-cluster-install.yaml",
        "",
        123,
    ],
)
def test_v2_rejects_unallowlisted_job_id(env: Env, bad_job) -> None:
    req_id = "v2-badjob-0001"
    env.drop(
        {
            "schema_version": 2,
            "request_id": req_id,
            "requested_at": iso(),
            "job_id": bad_job,
            "params": {},
        }
    )
    env.run()
    assert_rejected(env, req_id, "allowlist")


@pytest.mark.parametrize(
    "bad_payload,expected",
    [
        ({"extra_vars": {"a": 1}}, "unexpected keys"),
        ({"playbook": "/tmp/evil.yaml"}, "unexpected keys"),
        ({"tags": "all"}, "unexpected keys"),
        ({"params": {"evil": "1"}}, "params has unexpected keys"),
        ({"files": {"install_config": {"path": "x", "sha256": "0" * 64}}}, "does not accept input files"),
    ],
)
def test_v2_rejects_extra_keys_params_and_unexpected_files(env: Env, bad_payload: dict, expected: str) -> None:
    pb_root = _setup_allowlist_playbooks(env)
    env.write_config(OCP_INSTALL_PLAYBOOK_DIR=str(pb_root), OCP_JOB_02_ENABLED="1")
    req_id = "v2-badpay-0001"
    body = {
        "schema_version": 2,
        "request_id": req_id,
        "requested_at": iso(),
        "job_id": "preconfigure-cluster",
    }
    body.update(bad_payload)
    env.drop(body)
    env.run()
    assert_rejected(env, req_id, expected)


def test_v2_order_enforcement_blocks_04_and_05_until_prereq_succeeds(env: Env) -> None:
    pb_root = _setup_allowlist_playbooks(env)
    env.write_config(
        OCP_INSTALL_PLAYBOOK_DIR=str(pb_root),
        OCP_JOB_04_ENABLED="1",
        OCP_JOB_05_ENABLED="1",
        OCP_JOB_ENFORCE_ORDER="1",
    )
    # Step 04 before any 03 succeeds -> rejected
    env.drop(
        {
            "schema_version": 2,
            "request_id": "v2-order04-blocked",
            "requested_at": iso(),
            "job_id": "postconfigure-cluster",
        }
    )
    env.run()
    assert_rejected(env, "v2-order04-blocked", "requires a succeeded step 03")

    # Run step 03 -> succeeds
    env.drop(env.request_body("v2-order03-ok", schema_version=2, job_id="install-cluster"))
    env.run()
    assert env.status("v2-order03-ok")["state"] == "succeeded"

    # Step 05 before 04 succeeds -> rejected
    env.unlock_file()
    env.drop(
        {
            "schema_version": 2,
            "request_id": "v2-order05-blocked",
            "requested_at": iso(),
            "job_id": "install-operators",
        }
    )
    env.run()
    st5 = env.status("v2-order05-blocked")
    assert st5["state"] == "rejected"
    assert "requires a succeeded step 04" in st5["message"]

    # Step 04 succeeds, then step 05 succeeds
    env.drop(
        {
            "schema_version": 2,
            "request_id": "v2-order04-ok",
            "requested_at": iso(),
            "job_id": "postconfigure-cluster",
        }
    )
    env.run()
    assert env.status("v2-order04-ok")["state"] == "succeeded"

    env.unlock_file()
    env.drop(
        {
            "schema_version": 2,
            "request_id": "v2-order05-ok",
            "requested_at": iso(),
            "job_id": "install-operators",
        }
    )
    env.run()
    assert env.status("v2-order05-ok")["state"] == "succeeded"


def test_log_redactor_masks_all_secret_patterns_and_keeps_normal_output() -> None:
    loader = importlib.machinery.SourceFileLoader("ocp_install_runner_v2", str(RUNNER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    sample = (
        "TASK [Gathering Facts] *********************************************************\n"
        "ok: [192.0.2.10]\n"
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.supersecretpayload\n"
        "Authorization: Basic dXNlcjpzZWNyZXRwYXNz\n"
        "Bearer tok_1234567890abcdef\n"
        "url=https://mirror_pull:p@ss!word@192.0.2.10:8443/ocp4\n"
        '{"auth": "' + "ZXhhbXBsZV91c2V" + 'yOmV4YW1wbGUtbm90LWEtcmVhbC10b2tlbg==", "pull_secret": "esc\\"quote-secret", "host": "192.0.2.10"}\n'
        "db_password=super-secret-value\n"
        "api_token: my-token-value\n"
        "cmd --password=cli-secret --token another-secret\n"
        "mysql -pAttachedSecret ocp_db\n"
        "vault_secret: |\n"
        "  line-one-secret\n"
        "  line-two-secret\n"
        "normal_host: 192.0.2.10\n"
        "-----" + "BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEAsecretkeymaterial\n"
        "moresecretkeymaterial\n"
        "-----" + "END RSA PRIVATE KEY-----\n"
        "censored_password: 'the output has been hidden due to the fact that no_log: true was specified'\n"
        "PLAY RECAP *********************************************************************\n"
    )
    redacted = mod.redact_text(sample)
    for leaked in (
        "eyJhbGciOiJIUzI1NiJ9",
        "supersecretpayload",
        "dXNlcjpzZWNyZXRwYXNz",
        "tok_1234567890abcdef",
        "p@ss!word",
        "ZXhhbXBsZV91c2V" + "yOmV4YW1wbGUtbm90LWEtcmVhbC10b2tlbg==",
        "quote-secret",
        "super-secret-value",
        "my-token-value",
        "cli-secret",
        "another-secret",
        "AttachedSecret",
        "line-one-secret",
        "line-two-secret",
        "MIIEowIBAAKCAQEAsecretkeymaterial",
        "moresecretkeymaterial",
    ):
        assert leaked not in redacted, f"Secret leaked in redacted log: {leaked}\n{redacted}"
    assert "TASK [Gathering Facts]" in redacted
    assert "ok: [192.0.2.10]" in redacted
    assert '"host": "192.0.2.10"' in redacted
    assert "normal_host: 192.0.2.10" in redacted
    assert "[REDACTED PEM PRIVATE KEY]" in redacted
    assert "PLAY RECAP" in redacted
