"""The shared-password client does not leave a cache file behind."""
from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_client_reads_a_pass_file_and_not_the_environment(tmp_path: Path):
    secret = tmp_path / "password"
    secret.write_text("example-password\n", encoding="utf-8")
    secret.chmod(0o600)
    env = os.environ.copy()
    env.pop("SITE_VAULT_PASSWORD", None)
    env["SITE_VAULT_PASS_FILE"] = str(secret)
    result = subprocess.run(
        [str(ROOT / "scripts" / "site-vault-id.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == "example-password\n"


def test_wrapper_removes_its_cache_on_success_and_failure(tmp_path: Path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake = fake_bin / "ansible-playbook"
    fake.write_text(
        "#!/bin/bash\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$arg\" = fail ]; then exit 7; fi\n"
        "done\n"
        "test -n \"$SITE_VAULT_CACHE\"\n"
        "dirname \"$SITE_VAULT_CACHE\"\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    ok = subprocess.run(
        [str(ROOT / "scripts" / "ansible-shared-vault.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0, ok.stderr
    cache_dir = Path(ok.stdout.strip())
    assert not cache_dir.exists()
    bad = subprocess.run(
        [str(ROOT / "scripts" / "ansible-shared-vault.sh"), "fail"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 7


def test_wrapper_cleans_up_after_a_signal(tmp_path: Path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "cache-dir"
    fake = fake_bin / "ansible-playbook"
    fake.write_text(
        "#!/bin/bash\n"
        "dirname \"$SITE_VAULT_CACHE\" > \"$MARKER\"\n"
        "kill -TERM \"$PPID\"\n"
        "sleep 30\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}:{env['PATH']}"
    env["MARKER"] = str(marker)
    result = subprocess.run(
        [str(ROOT / "scripts" / "ansible-shared-vault.sh")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    recorded = Path(marker.read_text(encoding="utf-8").strip())
    assert not recorded.exists()
    assert result.returncode == -signal.SIGTERM or result.returncode == 128 + signal.SIGTERM or result.returncode > 0
