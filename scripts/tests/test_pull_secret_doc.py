"""The commands in docs/pull-secret.md work on example data.

The test pulls the fenced bash blocks out of the page, so the page and the
test cannot drift. Every credential here is a made-up base64 string.
"""

from __future__ import annotations

import json
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "pull-secret.md"
VALIDATE = ROOT / "collections/drive_builder/roles/pull_secret/files/validate_document.py"
REGISTRIES = [
    "cloud.openshift.com",
    "quay.io",
    "registry.connect.redhat.com",
    "registry.redhat.io",
]

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed")


def blocks() -> list[str]:
    return re.findall(r"```bash\n(.*?)```", DOC.read_text(encoding="utf-8"), re.S)


def block_with(text: str) -> str:
    found = [item for item in blocks() if text in item]
    assert len(found) == 1, (text, found)
    return found[0]


def old_secret() -> dict:
    return {
        "auths": {
            name: {"auth": f"b2xkLXtuYW1lfQ=={i}", "email": "old@example.com"}
            for i, name in enumerate(REGISTRIES)
        }
    }


NEW = {"auths": {"registry.redhat.io": {"auth": "bmV3LXRva2Vu"}}}


@pytest.fixture()
def work(tmp_path: Path) -> Path:
    (tmp_path / "secrets").mkdir()
    secret = tmp_path / "secrets" / "pull-secret.json"
    secret.write_text(json.dumps(old_secret()), encoding="utf-8")
    secret.chmod(0o644)
    (tmp_path / "collections").symlink_to(ROOT / "collections")
    (tmp_path / "rh-auth.json").write_text(json.dumps(NEW), encoding="utf-8")
    return tmp_path


def bash(work: Path, script: str) -> subprocess.CompletedProcess[str]:
    script = script.replace("/tmp/rh-auth.json", str(work / "rh-auth.json"))
    return subprocess.run(
        ["bash", "-euo", "pipefail", "-c", script],
        cwd=work,
        text=True,
        capture_output=True,
        check=False,
    )


def test_listing_the_registries(work: Path) -> None:
    result = bash(work, block_with("jq -r '.auths|keys[]' secrets/pull-secret.json"))
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == REGISTRIES


def test_recursive_merge_would_keep_a_stale_field(work: Path) -> None:
    """Why the page does not use `jq -s '.[0] * .[1]'`."""
    result = bash(work, "jq -s '.[0] * .[1]' secrets/pull-secret.json /tmp/rh-auth.json")
    entry = json.loads(result.stdout)["auths"]["registry.redhat.io"]
    assert entry == {"auth": "bmV3LXRva2Vu", "email": "old@example.com"}


def test_documented_merge_replaces_the_entry_and_passes_the_role_check(work: Path) -> None:
    merge = block_with("--slurpfile login")
    check = block_with("validate_document.py")
    replace = block_with("shred -u")
    for script in (merge, check, replace):
        result = bash(work, script)
        assert result.returncode == 0, result.stdout + result.stderr
        if script is check:
            assert result.stdout.splitlines()[-1] == "ok"
    final = work / "secrets" / "pull-secret.json"
    auths = json.loads(final.read_text(encoding="utf-8"))["auths"]
    assert auths["registry.redhat.io"] == NEW["auths"]["registry.redhat.io"]
    old = old_secret()["auths"]
    for name in REGISTRIES[:3]:
        assert auths[name] == old[name]
    assert sorted(auths) == REGISTRIES
    assert stat.S_IMODE(final.stat().st_mode) == 0o600
    assert not (work / "secrets" / "pull-secret.merged.json").exists()
    assert not (work / "rh-auth.json").exists()


def test_the_merged_file_is_accepted_by_the_role_validator(work: Path) -> None:
    bash(work, block_with("--slurpfile login"))
    merged = work / "secrets" / "pull-secret.merged.json"
    stat_mode = stat.S_IMODE(merged.stat().st_mode)
    assert stat_mode == 0o600
    result = subprocess.run(
        ["python3", str(VALIDATE), str(merged), ",".join(REGISTRIES)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.stdout.strip() == "ok", result.stdout


def test_an_empty_login_fails_the_role_validator(work: Path) -> None:
    """A merge that leaves a registry empty is caught by the page's own check."""
    (work / "rh-auth.json").write_text(json.dumps({"auths": {"registry.redhat.io": {}}}), encoding="utf-8")
    bash(work, block_with("--slurpfile login"))
    result = bash(work, block_with("validate_document.py"))
    assert result.returncode != 0
    assert "registry.redhat.io" in result.stdout


def test_invalid_json_fails_the_jq_check(work: Path) -> None:
    merged = work / "secrets" / "pull-secret.merged.json"
    merged.write_text("{not json", encoding="utf-8")
    result = bash(work, block_with("jq -e '.auths|type"))
    assert result.returncode != 0


def test_the_page_names_files_that_exist_and_are_ignored() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert VALIDATE.is_file()
    assert "collections/drive_builder/roles/pull_secret/files/validate_document.py" in text
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "secrets/pull-secret.json"], cwd=ROOT, check=False
    )
    assert ignored.returncode == 0
    catalog = yaml.safe_load((ROOT / "pins" / "catalog.yml").read_text(encoding="utf-8"))
    pins = {
        item.get("pull")
        for item in catalog["container_pulls"]
        if item.get("auth") == "redhat"
    }
    image = re.search(r"docker://(registry\.redhat\.io/\S+)", text).group(1)
    assert image in pins
