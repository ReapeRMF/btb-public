"""Hash helpers, password policy, and access-key derivation."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import edge_secret  # noqa: E402


def test_grub_fallback_matches_the_known_vector():
    got = edge_secret.grub_pbkdf2(
        edge_secret.GRUB_VECTOR_PASSWORD,
        edge_secret.GRUB_VECTOR_SALT,
    )
    assert got == edge_secret.GRUB_VECTOR
    assert got.startswith("grub.pbkdf2.sha512.10000.")
    salt_hex, digest_hex = got.split(".")[-2:]
    assert len(salt_hex) == 128
    assert len(digest_hex) == 128


def test_grub_hash_uses_the_python_fallback_when_the_tool_is_absent(monkeypatch):
    monkeypatch.setattr(edge_secret.shutil, "which", lambda name: None)
    got = edge_secret.grub_hash("example-password")
    assert got.startswith("grub.pbkdf2.sha512.10000.")
    parts = got.split(".")
    assert parts[2] == "sha512"
    assert parts[3] == "10000"
    assert len(parts[4]) == 128
    assert len(parts[5]) == 128


def test_policy_length_and_byte_cap():
    assert edge_secret.policy_ok("a" * 12)
    assert edge_secret.policy_ok("a" * 72)
    assert not edge_secret.policy_ok("a" * 11)
    assert not edge_secret.policy_ok("a" * 73)
    assert not edge_secret.policy_ok("é" * 12 * 4)
    message = edge_secret.policy_error("short")
    assert message is not None
    assert "short" not in message
    assert "12 characters" in message
    assert "72 bytes" in message


def test_access_key_is_stable_for_a_fixed_salt(tmp_path: Path):
    salt_path = tmp_path / "access-key.salt"
    salt_path.write_bytes(edge_secret.PBKDF2_VECTOR_SALT)
    first = edge_secret.derive_access_key("example-password", salt_path.read_bytes())
    second = edge_secret.derive_access_key("example-password", salt_path.read_bytes())
    assert first == second == edge_secret.PBKDF2_VECTOR
    loaded = edge_secret.load_or_create_salt(salt_path, check=False)
    assert loaded == edge_secret.PBKDF2_VECTOR_SALT


def test_missing_salt_is_not_written_during_check(tmp_path: Path):
    salt_path = tmp_path / "missing.salt"
    salt = edge_secret.load_or_create_salt(salt_path, check=True)
    assert salt == b"\0" * 16
    assert not salt_path.exists()


def test_sha512_crypt_round_trip():
    hashed = edge_secret.sha512_crypt("example-password", "testsalt0123456")
    assert hashed.startswith("$6$rounds=656000$testsalt0123456$")
    assert edge_secret.sha512_crypt_matches("example-password", hashed)
    assert not edge_secret.sha512_crypt_matches("example-password-other", hashed)


def test_vault_round_trip_does_not_put_the_password_in_argv(tmp_path: Path):
    if not edge_secret.shutil.which("ansible-vault"):
        pytest.skip("ansible-vault is not installed")
    src = tmp_path / "plain.json"
    encrypted = tmp_path / "secret.json"
    dest = tmp_path / "out.json"
    src.write_text('{"auths": {}}\n', encoding="utf-8")
    password = "example-password"
    script = ROOT / "scripts" / "site-vault-id.sh"
    edge_secret.vault_encrypt(script, src, encrypted, password)
    assert encrypted.read_text(encoding="utf-8").startswith("$ANSIBLE_VAULT;")
    edge_secret.vault_decrypt(script, encrypted, dest, password)
    assert dest.read_text(encoding="utf-8") == src.read_text(encoding="utf-8")
    # The client accepts the password from an inherited fd and does not
    # require it on argv.
    read_fd, write_fd = os.pipe()
    os.write(write_fd, password.encode() + b"\n")
    os.close(write_fd)
    completed = subprocess.run(
        [str(script), "--vault-id", "edge"],
        env={**os.environ, "SITE_VAULT_FD": str(read_fd)},
        pass_fds=(read_fd,),
        capture_output=True,
        check=True,
    )
    os.close(read_fd)
    assert completed.stdout.decode() == password + "\n"
    assert all(password not in arg for arg in completed.args)
