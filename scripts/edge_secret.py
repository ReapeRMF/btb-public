#!/usr/bin/env python3
"""Shared-password helpers for assemble and the installed host.

The password is read from a file, from stdin, or from an inherited file
descriptor. It is never taken from argv.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

MIN_CHARS = 12
MAX_BYTES = 72
GRUB_ITERATIONS = 10000
GRUB_SALT_LEN = 64
GRUB_DK_LEN = 64
ACCESS_KEY_ITERATIONS = 600000
ACCESS_KEY_SALT_LEN = 16
ACCESS_KEY_DK_LEN = 32
CRYPT_ALPHABET = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
GRUB_VECTOR_PASSWORD = "example-password"
GRUB_VECTOR_SALT = bytes(range(GRUB_SALT_LEN))
GRUB_VECTOR = (
    "grub.pbkdf2.sha512.10000."
    "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"
    "202122232425262728292a2b2c2d2e2f303132333435363738393a3b3c3d3e3f."
    "37eed7387e97f088a20cf7e0f8e9835d867bd36e1c164fd7344e975f0ebf88e5"
    "3d24555334ede8b08e5fa744020085f2c7b3119229bb37dc31f9c7c6a27537c5"
)
PBKDF2_VECTOR_SALT = b"0123456789abcdef"
PBKDF2_VECTOR = "JB1maZ0q3MpqdR+HejVO9yr5UMq7o11Vvvds+xQBbYg="


def policy_error(password: str) -> str | None:
    if len(password) < MIN_CHARS:
        return (
            "The password must be at least 12 characters and at most 72 bytes. "
            "Try again."
        )
    if len(password.encode("utf-8")) > MAX_BYTES:
        return (
            "The password must be at least 12 characters and at most 72 bytes. "
            "Try again."
        )
    return None


def policy_ok(password: str) -> bool:
    return policy_error(password) is None


def _strip_secret(text: str) -> str:
    if text.endswith("\n"):
        text = text[:-1]
    return text


def read_password_file(path: Path) -> str:
    return _strip_secret(path.read_text(encoding="utf-8"))


def read_fd(number: int) -> str:
    with os.fdopen(number, "r", encoding="utf-8", closefd=False) as handle:
        return _strip_secret(handle.read())


def grub_pbkdf2(password: str, salt: bytes | None = None) -> str:
    if salt is None:
        salt = os.urandom(GRUB_SALT_LEN)
    if len(salt) != GRUB_SALT_LEN:
        raise ValueError(f"GRUB salt must be {GRUB_SALT_LEN} bytes")
    digest = hashlib.pbkdf2_hmac(
        "sha512",
        password.encode("utf-8"),
        salt,
        GRUB_ITERATIONS,
        dklen=GRUB_DK_LEN,
    )
    return f"grub.pbkdf2.sha512.10000.{salt.hex()}.{digest.hex()}"


def grub_hash(password: str) -> str:
    binary = shutil.which("grub2-mkpasswd-pbkdf2")
    if binary:
        try:
            completed = subprocess.run(
                [binary],
                input=f"{password}\n{password}\n".encode(),
                capture_output=True,
                check=False,
            )
        except OSError:
            completed = None
        if completed is not None and completed.returncode == 0:
            for token in completed.stdout.decode("utf-8", "replace").split():
                if token.startswith("grub.pbkdf2.sha512.10000."):
                    return token
    return grub_pbkdf2(password)


def sha512_crypt(password: str, salt: str | None = None, rounds: int | None = 656000) -> str:
    if salt is None:
        salt = "".join(CRYPT_ALPHABET[byte % 64] for byte in os.urandom(16))
    salt_arg = f"rounds={rounds}${salt}" if rounds else salt
    if shutil.which("openssl"):
        completed = subprocess.run(
            ["openssl", "passwd", "-6", "-salt", salt_arg, "-stdin"],
            input=f"{password}\n".encode(),
            capture_output=True,
            check=True,
        )
        return completed.stdout.decode().strip()
    import crypt

    prefix = f"$6$rounds={rounds}${salt}$" if rounds else f"$6${salt}$"
    return crypt.crypt(password, prefix)


def sha512_crypt_matches(password: str, hashed: str) -> bool:
    hashed = hashed.strip()
    parts = hashed.split("$")
    if len(parts) < 4 or parts[1] != "6":
        return False
    if parts[2].startswith("rounds="):
        rounds = int(parts[2].split("=", 1)[1])
        salt = parts[3]
    else:
        rounds = None
        salt = parts[2]
    if not salt or "$" in salt:
        return False
    return sha512_crypt(password, salt, rounds) == hashed


def derive_access_key(password: str, salt: bytes) -> str:
    if len(salt) != ACCESS_KEY_SALT_LEN:
        raise ValueError(f"access-key salt must be {ACCESS_KEY_SALT_LEN} bytes")
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        ACCESS_KEY_ITERATIONS,
        dklen=ACCESS_KEY_DK_LEN,
    )
    return base64.b64encode(digest).decode("ascii")


def load_or_create_salt(path: Path, check: bool) -> bytes:
    if path.exists():
        salt = path.read_bytes()
        if len(salt) != ACCESS_KEY_SALT_LEN:
            raise SystemExit(f"{path} is not a {ACCESS_KEY_SALT_LEN}-byte salt")
        return salt
    if check:
        return b"\0" * ACCESS_KEY_SALT_LEN
    path.parent.mkdir(parents=True, exist_ok=True)
    salt = os.urandom(ACCESS_KEY_SALT_LEN)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, salt)
    finally:
        os.close(fd)
    return salt


def materialize_pass_file(script: Path, dest: Path) -> None:
    """Run the vault-id client and store its stdout. The password is not an argument."""
    completed = subprocess.run(
        [str(script)],
        check=True,
        capture_output=True,
    )
    payload = completed.stdout
    if not payload.endswith(b"\n"):
        payload += b"\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)
    os.chmod(dest, 0o600)


def prepare_tls_vars(src: Path, dest: Path) -> None:
    text = src.read_text(encoding="utf-8")
    if "BEGIN" not in text or "PRIVATE" not in text:
        raise SystemExit(f"{src} is not a plaintext private key")
    body = ["quay_tls_private_key: |"]
    for line in text.splitlines():
        body.append(f"  {line}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(body) + "\n", encoding="utf-8")
    os.chmod(dest, 0o600)


def _vault_command(script: Path, action: str, src: Path, dest: Path | None, password: str) -> None:
    # ansible-vault may execute the client more than once, so the password
    # is a 0600 file in a private directory, not an environment variable.
    import tempfile

    work = Path(tempfile.mkdtemp(prefix="site-vault-"))
    os.chmod(work, 0o700)
    pass_file = work / "password"
    try:
        fd = os.open(pass_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, password.encode("utf-8") + b"\n")
        finally:
            os.close(fd)
        env = os.environ.copy()
        env.pop("SITE_VAULT_PASSWORD", None)
        env["SITE_VAULT_PASS_FILE"] = str(pass_file)
        argv = [
            "ansible-vault",
            action,
            "--vault-id",
            f"edge@{script}",
        ]
        if dest is not None:
            argv.extend(["--output", str(dest)])
        argv.append(str(src))
        subprocess.run(argv, check=True, stdin=subprocess.DEVNULL, env=env)
        if dest is not None and dest.exists():
            os.chmod(dest, 0o600)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def vault_encrypt(script: Path, src: Path, dest: Path, password: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cipher = dest.with_name(dest.name + ".partial")
    try:
        _vault_command(script, "encrypt", src, cipher, password)
        os.chmod(cipher, 0o600)
        os.replace(cipher, dest)
        os.chmod(dest, 0o600)
    finally:
        if cipher.exists():
            cipher.unlink()


def vault_decrypt(script: Path, src: Path, dest: Path, password: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    try:
        _vault_command(script, "decrypt", src, partial, password)
        os.chmod(partial, 0o600)
        os.replace(partial, dest)
        os.chmod(dest, 0o600)
    finally:
        if partial.exists():
            partial.unlink()


def _password_from_args(args: argparse.Namespace) -> str:
    if getattr(args, "password_file", None):
        return read_password_file(Path(args.password_file))
    return _strip_secret(sys.stdin.read())


def _cmd_policy(args: argparse.Namespace) -> int:
    password = _password_from_args(args)
    error = policy_error(password)
    if error:
        print(error, file=sys.stderr)
        return 1
    return 0


def _cmd_confirm(args: argparse.Namespace) -> int:
    first = read_fd(3)
    second = read_fd(4)
    if first != second:
        print("The passwords did not match. Try again.", file=sys.stderr)
        return 1
    error = policy_error(first)
    if error:
        print(error, file=sys.stderr)
        return 1
    if args.hash_file:
        hashed = Path(args.hash_file).read_text(encoding="utf-8")
        if not sha512_crypt_matches(first, hashed):
            print(
                "That password does not match the drive. "
                "The drive vault would not decrypt. Try again.",
                file=sys.stderr,
            )
            return 1
    return 0


def _cmd_write_password(args: argparse.Namespace) -> int:
    password = read_fd(3)
    dest = Path(args.dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, password.encode("utf-8") + b"\n")
    finally:
        os.close(fd)
    os.chmod(dest, 0o600)
    return 0


def _cmd_sha512(args: argparse.Namespace) -> int:
    print(sha512_crypt(_password_from_args(args)))
    return 0


def _cmd_grub(args: argparse.Namespace) -> int:
    print(grub_hash(_password_from_args(args)))
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    password = _password_from_args(args)
    hashed = Path(args.hash_file).read_text(encoding="utf-8")
    return 0 if sha512_crypt_matches(password, hashed) else 1


def _cmd_derive(args: argparse.Namespace) -> int:
    password = _password_from_args(args)
    salt = load_or_create_salt(Path(args.salt_file), args.check)
    print(derive_access_key(password, salt))
    return 0


def _cmd_vault_encrypt(args: argparse.Namespace) -> int:
    vault_encrypt(
        Path(args.script),
        Path(args.src),
        Path(args.dest),
        _password_from_args(args),
    )
    return 0


def _cmd_vault_decrypt(args: argparse.Namespace) -> int:
    vault_decrypt(
        Path(args.script),
        Path(args.src),
        Path(args.dest),
        _password_from_args(args),
    )
    return 0


def _cmd_prepare_tls(args: argparse.Namespace) -> int:
    prepare_tls_vars(Path(args.src), Path(args.dest))
    return 0


def _cmd_materialize(args: argparse.Namespace) -> int:
    materialize_pass_file(Path(args.script), Path(args.dest))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_password(command: argparse.ArgumentParser) -> None:
        command.add_argument("--password-file")

    policy = sub.add_parser("policy")
    add_password(policy)
    policy.set_defaults(func=_cmd_policy)

    confirm = sub.add_parser("confirm")
    confirm.add_argument("--hash-file")
    confirm.set_defaults(func=_cmd_confirm)

    write_password = sub.add_parser("write-password")
    write_password.add_argument("--dest", required=True)
    write_password.set_defaults(func=_cmd_write_password)

    sha = sub.add_parser("sha512-crypt")
    add_password(sha)
    sha.set_defaults(func=_cmd_sha512)

    grub = sub.add_parser("grub-hash")
    add_password(grub)
    grub.set_defaults(func=_cmd_grub)

    verify = sub.add_parser("verify")
    add_password(verify)
    verify.add_argument("--hash-file", required=True)
    verify.set_defaults(func=_cmd_verify)

    derive = sub.add_parser("derive-access-key")
    add_password(derive)
    derive.add_argument("--salt-file", required=True)
    derive.add_argument("--check", action="store_true")
    derive.set_defaults(func=_cmd_derive)

    encrypt = sub.add_parser("vault-encrypt")
    add_password(encrypt)
    encrypt.add_argument("--script", required=True)
    encrypt.add_argument("--src", required=True)
    encrypt.add_argument("--dest", required=True)
    encrypt.set_defaults(func=_cmd_vault_encrypt)

    decrypt = sub.add_parser("vault-decrypt")
    add_password(decrypt)
    decrypt.add_argument("--script", required=True)
    decrypt.add_argument("--src", required=True)
    decrypt.add_argument("--dest", required=True)
    decrypt.set_defaults(func=_cmd_vault_decrypt)

    tls = sub.add_parser("prepare-tls-vars")
    tls.add_argument("--src", required=True)
    tls.add_argument("--dest", required=True)
    tls.set_defaults(func=_cmd_prepare_tls)

    materialize = sub.add_parser("materialize-pass-file")
    materialize.add_argument("--script", required=True)
    materialize.add_argument("--dest", required=True)
    materialize.set_defaults(func=_cmd_materialize)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
