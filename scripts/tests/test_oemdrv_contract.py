"""Kickstart media paths are staged or explicitly classified.

The stager copies the repo overlay. Paths the kickstart reads from the
install media must either land in that overlay, with the mode assemble
uses, or be listed as a stage artifact or a secret assemble still writes.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KS = ROOT / "payload" / "ks.cfg"
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
ALLOWLIST = Path(__file__).resolve().parent / "oemdrv" / "allowlist.txt"

# Modes set with install -m. group_vars and host_vars keep the repo
# file mode. versions.yml, ansible.cfg, and hosts.yml are installed
# at 0644 on the ansible root.
INSTALL_MODES = {
    "ks.cfg": 0o644,
    "apply-site.sh": 0o755,
    "README.md": 0o644,
    "RUN-UI-AND-COLLECTOR.md": 0o644,
    "edge_secret.py": 0o755,
    "site-vault-id.sh": 0o755,
    "site.env": 0o644,
    "imageset/4.20.36/ocp-isc.yaml": 0o644,
    "ansible/ansible.cfg": 0o644,
    "ansible/hosts.yml": 0o644,
    "ansible/group_vars/all/versions.yml": 0o644,
    "ansible/group_vars/all/edge_vars.yaml": 0o600,
    "relocate-ocp-config.sh": 0o755,
    "edge/ocp-install-runner": 0o750,
    "edge/ocp-install-runner.path": 0o644,
    "edge/ocp-install-runner.service": 0o644,
    "edge/ocp-install-runner.sysconfig": 0o644,
}

# Dropping any of these from the stager must fail the test.
MUST_STAGE = (
    "apply-site.sh",
    "ansible/roles",
    "ansible/playbooks",
    "ansible/ansible.cfg",
    "ansible/hosts.yml",
    "ansible/group_vars/all/site.yml",
    "ansible/group_vars/all/edge_vars.yaml",
    "ansible/host_vars/edge.yaml",
    "site.env",
    "edge_secret.py",
    "site-vault-id.sh",
    "relocate-ocp-config.sh",
    "ks.cfg",
    "imageset/4.20.36/ocp-isc.yaml",
    "ansible/group_vars/all/versions.yml",
    "edge/ocp-install-runner",
    "edge/ocp-install-runner.path",
    "edge/ocp-install-runner.service",
    "edge/ocp-install-runner.sysconfig",
)

SECRET_ABSENT = (
    ".edge-secret.verify",
    "secrets/pull-secret.json",
    "secrets/quay-ssl.key",
    "secrets/vault_semaphore.yml",
)

PATH_CHARS = set(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-/@*$"
)


def media_paths(text: str) -> set[str]:
    found: set[str] = set()
    for rel in _raw_paths(text):
        found.update(_expand(rel, text))
    return found


def _raw_paths(text: str) -> list[str]:
    rels: list[str] = []
    for needle in ("/run/install/repo/", "${src}/", "$src/", '"$src"/'):
        start = 0
        while True:
            index = text.find(needle, start)
            if index < 0:
                break
            cursor = index + len(needle)
            end = cursor
            while end < len(text) and text[end] in PATH_CHARS:
                end += 1
            rel = _normalize(text[cursor:end])
            if rel:
                rels.append(rel)
            start = end
    return rels


def _normalize(rel: str) -> str:
    if rel.endswith("/."):
        rel = rel[:-2]
    rel = rel.rstrip("/")
    if rel in {"", ".", ".."}:
        return ""
    parts = rel.split("/")
    if rel.startswith("/") or ".." in parts:
        raise AssertionError(f"unexpected media path {rel}")
    return rel


def _expand(rel: str, text: str) -> set[str]:
    if "$" not in rel:
        return {rel}
    if rel.count("$spec") != 1:
        raise AssertionError(f"unexpanded media path variable in {rel}")
    prefix, suffix = rel.split("$spec", 1)
    if "$" in prefix or "$" in suffix:
        raise AssertionError(f"unexpanded media path variable in {rel}")
    return {prefix + spec + suffix for spec in _spec_list(text)}


def _spec_list(text: str) -> list[str]:
    marker = "for spec in"
    index = text.find(marker)
    if index < 0:
        raise AssertionError("ks.cfg references $spec but has no spec loop")
    rest = text[index + len(marker):]
    do_at = rest.find("\ndo")
    if do_at < 0:
        raise AssertionError("spec loop has no do")
    specs = rest[:do_at].replace("\\", " ").split()
    if not specs:
        raise AssertionError("spec loop is empty")
    return specs


def load_allowlist(path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        kind, rule = stripped.split(None, 1)
        if kind not in {"secret", "stage"}:
            raise AssertionError(f"{path}:{lineno}: unknown class {kind}")
        entries.append((kind, rule))
    return entries


def is_allowlisted(rel: str, entries: list[tuple[str, str]]) -> bool:
    for _kind, rule in entries:
        if rule.endswith("/"):
            root = rule[:-1]
            if rel == root or rel.startswith(rule):
                return True
        elif rel == rule:
            return True
    return False


def mode_of(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def repo_source(rel: str) -> Path | None:
    if rel == "site.env":
        return None
    if rel in {"edge_secret.py", "site-vault-id.sh"}:
        return ROOT / "scripts" / rel
    if rel == "imageset/4.20.36/ocp-isc.yaml":
        return ROOT / "collections/drive_builder/roles/btb/files/4.20.36/ocp-isc.yaml"
    if rel.startswith("ansible/") or rel.startswith("profile/"):
        return ROOT / "payload" / rel
    candidate = ROOT / "payload" / rel
    if candidate.exists():
        return candidate
    return None


def assert_staged_mode(rel: str, staged: Path) -> None:
    if rel in INSTALL_MODES:
        assert not staged.is_symlink(), rel
        assert mode_of(staged) == INSTALL_MODES[rel], (rel, oct(mode_of(staged)))
        return
    source = repo_source(rel)
    if source is None or not source.exists():
        assert staged.exists() or staged.is_symlink(), rel
        return
    if source.is_symlink():
        assert staged.is_symlink(), rel
        assert os.readlink(staged) == os.readlink(source)
        return
    assert mode_of(staged) == mode_of(source), (
        rel,
        oct(mode_of(staged)),
        oct(mode_of(source)),
    )


def stage_into(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    )


def resolved_site_env() -> Path:
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/site-env-path.sh"), str(ROOT)],
        check=True,
        text=True,
        capture_output=True,
    )
    return Path(result.stdout.strip())


def unclassified_paths(
    dest: Path,
    text: str,
    entries: list[tuple[str, str]],
) -> list[str]:
    """Media paths that are neither present in dest nor on the allowlist."""
    missing: list[str] = []
    for rel in sorted(media_paths(text)):
        staged = dest / rel
        if staged.exists() or staged.is_symlink():
            continue
        if is_allowlisted(rel, entries):
            continue
        missing.append(rel)
    return missing


def test_parser_sees_kickstart_media_paths() -> None:
    text = KS.read_text(encoding="utf-8")
    paths = media_paths(text)
    expected = {
        "apply-site.sh",
        "site.env",
        "edge_secret.py",
        ".edge-secret.verify",
        "secrets/pull-secret.json",
        "secrets/quay-ssl.key",
        "secrets/vault_semaphore.yml",
        "site-vault-id.sh",
        "html",
        "ocp-rpms",
        "imageset/4.20.36/mirror_000001.tar",
        "html/pub/images/quay/quay-rhel9.tar",
        "html/pub/images/postgresql/postgresql.tar",
        "html/pub/images/valkey/valkey.tar",
        "html/pub/images/services/bind-latest.tar",
        "html/pub/images/services/dhcp-latest.tar",
        "html/pub/images/services/tftp-latest.tar",
        "ansible/roles",
        "ansible/playbooks",
        "ansible/roles/ocp_infra_mariadb",
        "ansible/roles/ocp_infra_semaphore",
        "ansible/playbooks/semaphore-mariadb.yaml",
        "relocate-ocp-config.sh",
        "ansible/ansible.cfg",
        "ansible/hosts.yml",
        "ansible/group_vars",
        "ansible/host_vars",
        "ansible/group_vars/all/site.yml",
        "ansible/group_vars/all/edge_vars.yaml",
        "RUN-UI-AND-COLLECTOR.md",
        "html/pub/images/ui/airgap-deploy-bundle.sh",
        "html/pub/images/ui/ocp-metal-ui-engine-bundle.tar",
        "html/pub/images/hw-interrogator/run-hw-interrogator.sh",
        "html/pub/images/hw-interrogator/publish-hw-interrogator-iso.sh",
        "html/pub/images/hw-interrogator/hw-interrogator-image.tar",
    }
    missing = expected - paths
    assert not missing, sorted(missing)
    assert media_paths("${src}/from-brace.txt\n") == {"from-brace.txt"}
    # /run/install/repo is the install media root. ks.cfg binds that path
    # only to the name src. A later edit that assigns it to another name
    # would make $src and the literal diverge.
    assigned = re.findall(
        r"(?:^|[^A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)=[\"']?/run/install/repo(?![A-Za-z0-9_./])",
        text,
    )
    assert assigned, "ks.cfg does not bind /run/install/repo"
    assert set(assigned) == {"src"}
    quoted = 'other="/run/install/repo"\nkeep=/run/install/repo/html\n'
    assert re.findall(
        r"(?:^|[^A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)=[\"']?/run/install/repo(?![A-Za-z0-9_./])",
        quoted,
    ) == ["other"]


def test_contract_stages_repo_paths_and_allowlists_the_rest(tmp_path: Path) -> None:
    dest = tmp_path / "oem"
    stage_into(dest)
    entries = load_allowlist(ALLOWLIST)
    text = KS.read_text(encoding="utf-8")
    paths = media_paths(text)
    assert paths
    assert unclassified_paths(dest, text, entries) == []
    for rel in sorted(paths):
        staged = dest / rel
        if staged.exists() or staged.is_symlink():
            assert_staged_mode(rel, staged)
    for rel in MUST_STAGE:
        staged = dest / rel
        assert staged.exists() or staged.is_symlink(), rel
        assert_staged_mode(rel, staged)
    pins = dest / "ansible/group_vars/all/versions.yml"
    assert pins.is_file()
    assert not pins.is_symlink()
    checkout = ROOT / "collections/edge_host/group_vars/all/versions.yml"
    assert not (dest / "ansible/playbooks/group_vars").exists()
    assert not (dest / "ansible/playbooks/host_vars").exists()
    assert not (dest / "ansible/playbooks/hosts").exists()
    assert not (dest / "ansible/group_vars/all/profile.yaml").exists()
    assert not (dest / "ansible/group_vars/all.yaml").exists()
    assert checkout.is_symlink()
    for rel in SECRET_ABSENT:
        assert not (dest / rel).exists(), rel
    assert not (dest / "secrets").exists()
    assert (dest / "site.env").read_bytes() == resolved_site_env().read_bytes()
    assert (dest / "ks.cfg").read_bytes() == KS.read_bytes()


def test_new_src_path_is_not_silently_accepted(tmp_path: Path) -> None:
    dest = tmp_path / "oem"
    stage_into(dest)
    entries = load_allowlist(ALLOWLIST)
    text = KS.read_text(encoding="utf-8")
    assert unclassified_paths(dest, text, entries) == []
    extended = text + '\ncp -a "$src/not-on-the-drive.txt" /mnt/sysimage/root/\n'
    assert unclassified_paths(dest, extended, entries) == ["not-on-the-drive.txt"]


def test_deleted_staged_path_is_reported(tmp_path: Path) -> None:
    dest = tmp_path / "oem"
    stage_into(dest)
    (dest / "apply-site.sh").unlink()
    missing = unclassified_paths(
        dest,
        KS.read_text(encoding="utf-8"),
        load_allowlist(ALLOWLIST),
    )
    assert missing == ["apply-site.sh"]
