"""pull_secret: hand-placed file, mock online fetch, and the drive vault."""
from __future__ import annotations

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
ROLE = "pull_secret"
PASSWORD = "example-password"

REGISTRIES = (
    "cloud.openshift.com",
    "quay.io",
    "registry.redhat.io",
    "registry.connect.redhat.com",
)


def document(registries=REGISTRIES) -> dict:
    return {"auths": {name: {"auth": "YQ=="} for name in registries}}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.server.hits.append(self.path)
        if self.path == "/token":
            status = self.server.token_status
            payload = b'{"access_token":"test-token"}'
        elif self.path == "/access":
            status = self.server.access_status
            payload = self.server.access_body
        else:
            status = 404
            payload = b"{}"
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
        del body

    def log_message(self, fmt, *args):
        return


def serve(token_status=200, access_status=200, access_body=None):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.token_status = token_status
    httpd.access_status = access_status
    httpd.access_body = access_body or json.dumps(document()).encode()
    httpd.hits = []
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd


def playbook(tmp: Path) -> Path:
    path = tmp / "play.yml"
    path.write_text(
        """
- name: Exercise pull_secret
  hosts: localhost
  gather_facts: false
  tasks:
    - name: Apply the role and remove a temporary file
      block:
        - name: Apply pull_secret
          ansible.builtin.include_role:
            name: pull_secret
      always:
        - name: Remove a temporary auth file
          ansible.builtin.file:
            path: "{{ _pull_secret_runtime_path }}"
            state: absent
          when:
            - _pull_secret_ephemeral | default(false) | bool
            - (_pull_secret_runtime_path | default('')) != _pull_secret_manual_path
          changed_when: false
          no_log: true
""",
        encoding="utf-8",
    )
    inventory = tmp / "hosts"
    inventory.write_text("localhost ansible_connection=local\n", encoding="utf-8")
    return path


def run(tmp: Path, extra: dict, token: str = "", password: str = PASSWORD) -> subprocess.CompletedProcess[str]:
    extra_file = tmp / "extra.json"
    extra_file.write_text(json.dumps(extra), encoding="utf-8")
    pass_file = tmp / "vault.pass"
    pass_file.write_text(password + "\n", encoding="utf-8")
    pass_file.chmod(0o600)
    env = os.environ.copy()
    env.pop("SITE_VAULT_PASSWORD", None)
    env["SITE_VAULT_PASS_FILE"] = str(pass_file)
    env["RH_OFFLINE_TOKEN"] = token
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    env["ANSIBLE_ROLES_PATH"] = str(ROOT / "collections" / "drive_builder" / "roles")
    return subprocess.run(
        [
            "ansible-playbook",
            "-i",
            str(tmp / "hosts"),
            str(playbook(tmp)),
            "-e",
            f"@{extra_file}",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def paths(tmp: Path, httpd=None) -> dict:
    stage = tmp / "stage"
    manual = tmp / "hand.json"
    extra = {
        "_pull_secret_manual_path": str(manual),
        "_pull_secret_vault_dest": str(stage / "secrets" / "pull-secret.json"),
        "_pull_secret_vault_id_client": str(ROOT / "scripts" / "site-vault-id.sh"),
        "_pull_secret_work_dir": str(tmp / "work"),
        "_pull_secret_online_fetch_enabled": False,
    }
    if httpd is not None:
        port = httpd.server_address[1]
        extra["_pull_secret_sso_url"] = f"http://127.0.0.1:{port}/token"
        extra["_pull_secret_access_token_url"] = f"http://127.0.0.1:{port}/access"
    return extra


def stage_secrets(extra: dict) -> Path:
    return Path(extra["_pull_secret_vault_dest"]).parent


def test_manual_file_wins_without_contacting_the_network(tmp_path: Path):
    httpd = serve()
    extra = paths(tmp_path, httpd)
    extra["_pull_secret_online_fetch_enabled"] = True
    manual = Path(extra["_pull_secret_manual_path"])
    manual.write_text(json.dumps(document()), encoding="utf-8")
    before = manual.read_bytes()
    result = run(tmp_path, extra, token="test-token")
    httpd.shutdown()
    assert result.returncode == 0, result.stdout + result.stderr
    assert httpd.hits == []
    assert manual.read_bytes() == before
    vault = Path(extra["_pull_secret_vault_dest"])
    assert vault.read_text(encoding="utf-8").startswith("$ANSIBLE_VAULT;")
    assert oct(vault.stat().st_mode & 0o777) == "0o600"
    assert not (stage_secrets(extra) / ".auth-document").exists()


def test_online_fetch_and_a_second_run_keep_the_vault(tmp_path: Path):
    httpd = serve()
    extra = paths(tmp_path, httpd)
    extra["_pull_secret_online_fetch_enabled"] = True
    first = run(tmp_path, extra, token="test-token")
    assert first.returncode == 0, first.stdout + first.stderr
    vault = Path(extra["_pull_secret_vault_dest"])
    body = vault.read_bytes()
    assert body.startswith(b"$ANSIBLE_VAULT;")
    assert (Path(extra["_pull_secret_work_dir"]) / "document.sha256").is_file()
    assert not (stage_secrets(extra) / ".auth-document").exists()
    assert not list(stage_secrets(extra).glob("*.sha256"))
    second = run(tmp_path, extra, token="test-token")
    httpd.shutdown()
    assert second.returncode == 0, second.stdout + second.stderr
    assert vault.read_bytes() == body
    assert httpd.hits == ["/token", "/access"]
    assert not (Path(extra["_pull_secret_work_dir"]) / "document.json").exists()
    assert "changed=0" in second.stdout


def test_token_exchange_failure_leaves_no_file(tmp_path: Path):
    httpd = serve(token_status=401)
    extra = paths(tmp_path, httpd)
    extra["_pull_secret_online_fetch_enabled"] = True
    result = run(tmp_path, extra, token="test-token")
    httpd.shutdown()
    assert result.returncode != 0
    assert not Path(extra["_pull_secret_vault_dest"]).exists()
    assert not (stage_secrets(extra) / ".auth-document").exists()


def test_access_token_non_200_leaves_no_file(tmp_path: Path):
    httpd = serve(access_status=503)
    extra = paths(tmp_path, httpd)
    extra["_pull_secret_online_fetch_enabled"] = True
    result = run(tmp_path, extra, token="test-token")
    httpd.shutdown()
    assert result.returncode != 0
    assert not Path(extra["_pull_secret_vault_dest"]).exists()
    assert not (stage_secrets(extra) / ".auth-document").exists()


def test_missing_registries_are_named(tmp_path: Path):
    body = json.dumps(document(("cloud.openshift.com", "registry.redhat.io"))).encode()
    httpd = serve(access_body=body)
    extra = paths(tmp_path, httpd)
    extra["_pull_secret_online_fetch_enabled"] = True
    result = run(tmp_path, extra, token="test-token")
    httpd.shutdown()
    assert result.returncode != 0
    assert "quay.io" in result.stdout
    assert "registry.connect.redhat.com" in result.stdout
    assert not (stage_secrets(extra) / ".auth-document").exists()


def test_skip_registries_drops_a_registry_for_one_run(tmp_path: Path):
    without = tuple(name for name in REGISTRIES if name != "registry.redhat.io")
    extra = paths(tmp_path)
    manual = Path(extra["_pull_secret_manual_path"])
    manual.write_text(json.dumps(document(without)), encoding="utf-8")
    before = manual.read_bytes()
    refused = run(tmp_path, extra)
    assert refused.returncode != 0
    assert "registry.redhat.io" in refused.stdout
    extra["_pull_secret_skip_registries"] = ["registry.redhat.io"]
    accepted = run(tmp_path, extra)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert manual.read_bytes() == before
    manual.write_text(json.dumps(document(("quay.io",))), encoding="utf-8")
    still = run(tmp_path, extra)
    assert still.returncode != 0
    assert "cloud.openshift.com" in still.stdout
    assert "registry.redhat.io" not in still.stdout.split("Absent registries:")[-1]


def test_fail_closed_names_both_options(tmp_path: Path):
    extra = paths(tmp_path)
    result = run(tmp_path, extra)
    assert result.returncode != 0
    assert extra["_pull_secret_manual_path"] in result.stdout
    assert "Online fetch is off" in result.stdout
    assert "RH_OFFLINE_TOKEN" in result.stdout
    assert not Path(extra["_pull_secret_vault_dest"]).exists()


def test_manual_run_is_idempotent(tmp_path: Path):
    extra = paths(tmp_path)
    manual = Path(extra["_pull_secret_manual_path"])
    manual.write_text(json.dumps(document()), encoding="utf-8")
    first = run(tmp_path, extra)
    assert first.returncode == 0, first.stdout + first.stderr
    vault = Path(extra["_pull_secret_vault_dest"])
    body = vault.read_bytes()
    second = run(tmp_path, extra)
    assert second.returncode == 0, second.stdout + second.stderr
    assert vault.read_bytes() == body
    assert manual.is_file()
    assert "changed=0" in second.stdout


def test_password_change_reencrypts(tmp_path: Path):
    extra = paths(tmp_path)
    manual = Path(extra["_pull_secret_manual_path"])
    manual.write_text(json.dumps(document()), encoding="utf-8")
    first = run(tmp_path, extra)
    assert first.returncode == 0, first.stdout + first.stderr
    vault = Path(extra["_pull_secret_vault_dest"])
    original = vault.read_bytes()
    second = run(tmp_path, extra, password="another-password")
    assert second.returncode == 0, second.stdout + second.stderr
    assert vault.read_bytes() != original


def test_invalid_json_and_empty_auth_are_named(tmp_path: Path):
    extra = paths(tmp_path)
    manual = Path(extra["_pull_secret_manual_path"])
    manual.write_text("{", encoding="utf-8")
    invalid = run(tmp_path, extra)
    assert invalid.returncode != 0
    assert "not valid JSON" in invalid.stdout
    assert "{" not in invalid.stdout.split("not valid JSON", 1)[-1]
    bad = document()
    bad["auths"]["quay.io"] = {}
    manual.write_text(json.dumps(bad), encoding="utf-8")
    empty = run(tmp_path, extra)
    assert empty.returncode != 0
    assert "quay.io" in empty.stdout
    assert "no auth value" in empty.stdout


def test_check_mode_does_not_contact_the_network(tmp_path: Path):
    httpd = serve()
    extra = paths(tmp_path, httpd)
    extra["_pull_secret_online_fetch_enabled"] = True
    extra_file = tmp_path / "extra.json"
    extra_file.write_text(json.dumps(extra), encoding="utf-8")
    env = os.environ.copy()
    env["RH_OFFLINE_TOKEN"] = "test-token"
    env["ANSIBLE_ROLES_PATH"] = str(ROOT / "collections" / "drive_builder" / "roles")
    env["ANSIBLE_CONFIG"] = str(ROOT / "ansible.cfg")
    result = subprocess.run(
        ["ansible-playbook", "--check", "-i", str(tmp_path / "hosts"), str(playbook(tmp_path)), "-e", f"@{extra_file}"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    httpd.shutdown()
    assert result.returncode == 0, result.stdout + result.stderr
    assert httpd.hits == []


def test_refreshed_file_is_the_runtime_path(tmp_path: Path):
    refreshed = tmp_path / "refreshed.json"
    refreshed.write_text(json.dumps(document()), encoding="utf-8")
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps(document(("cloud.openshift.com",))), encoding="utf-8")
    extra = paths(tmp_path)
    extra["pull_secret_file"] = str(refreshed)
    extra["_pull_secret_manual_path"] = str(refreshed)
    result = run(tmp_path, extra)
    assert result.returncode == 0, result.stdout + result.stderr
    marker = tmp_path / "runtime"
    # The role fact is not on disk. The vault must open to the refreshed document.
    env = os.environ.copy()
    env["SITE_VAULT_PASS_FILE"] = str(tmp_path / "vault.pass")
    opened = subprocess.run(
        [
            "ansible-vault",
            "view",
            "--vault-id",
            f"edge@{ROOT / 'scripts' / 'site-vault-id.sh'}",
            extra["_pull_secret_vault_dest"],
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert opened.returncode == 0, opened.stderr
    assert json.loads(opened.stdout) == document()
    assert "stale" not in opened.stdout
    marker.write_text(extra["_pull_secret_manual_path"], encoding="utf-8")


def test_role_defaults_do_not_name_the_builder(tmp_path: Path):
    text = (ROOT / "collections" / "drive_builder" / "roles" / "pull_secret" / "defaults" / "main.yml").read_text(encoding="utf-8")
    assert "btb_root" not in text
    assert "drive_stage" not in text
    assert "site-vault-id.sh" not in text
    del tmp_path
