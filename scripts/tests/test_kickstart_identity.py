"""The kickstart hash ignores only the password blocks."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "kickstart_identity",
    ROOT / "scripts" / "kickstart_identity.py",
)
identity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(identity)


def test_normalized_ks_cfg_matches_the_committed_hash():
    source = (ROOT / "payload" / "ks.cfg").read_text(encoding="utf-8")
    expected = ""
    for line in (ROOT / "payload" / "ks.cfg.normalized.sha256").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            expected = line.split()[0]
            break
    assert identity.normalized_sha256(source) == expected


def test_a_non_password_edit_changes_the_hash():
    source = (ROOT / "payload" / "ks.cfg").read_text(encoding="utf-8")
    original = identity.normalized_sha256(source)
    edited = source.replace("firewall --disabled", "firewall --enabled", 1)
    assert identity.normalized_sha256(edited) != original


def test_a_password_block_edit_keeps_the_hash():
    source = (ROOT / "payload" / "ks.cfg").read_text(encoding="utf-8")
    original = identity.normalized_sha256(source)
    edited = source.replace(
        "The shared password was not set.",
        "The shared password was refused.",
        1,
    )
    assert "The shared password was refused." in edited
    assert identity.normalized_sha256(edited) == original
