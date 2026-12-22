"""./btb skips the registry.redhat.io login when every Red Hat image is staged.

Each test builds a throwaway checkout (a copy of ./btb beside symlinks to the
real scripts, pins, and collections), stages fake archives with real stamps and
digests, and stubs ansible-playbook, podman, and zenity. The real `ansible`
answers the inventory probe. Nothing here touches the repo's secrets/ folder.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import re

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import image_archive_stamp  # noqa: E402
import rh_images_preflight  # noqa: E402
import versions  # noqa: E402

VERSION = "4.20.36"
LOGIN = {"auths": {"registry.redhat.io": {"auth": "ZXhhbXBsZTpleGFtcGxl"}}}
KEPT = {"auths": {"quay.io": {"auth": "ZXhhbXBsZTpleGFtcGxl"}}}

PODMAN = """#!/bin/bash
echo "podman $*" >> "$STUB_LOG"
if [ "$1" = login ]; then
    while [ "$#" -gt 0 ]; do
        if [ "$1" = --authfile ]; then dest=$2; fi
        shift
    done
    cat > /dev/null
    printf '%s' '{"auths":{"registry.redhat.io":{"auth":"ZXhhbXBsZTpleGFtcGxl"}}}' > "$dest"
fi
"""
PLAYBOOK = """#!/bin/bash
for arg in "$@"; do
    echo "ansible-playbook $arg" >> "$STUB_LOG"
    case "$arg" in
        pull_secret_file=*) cp "${arg#pull_secret_file=}" "$STUB_DIR/merged.json" ;;
    esac
done
"""
ZENITY = """#!/bin/bash
echo "zenity $*" >> "$STUB_LOG"
case "$*" in
    *--password*) echo example-password ;;
    *) echo example-user ;;
esac
"""


def make_tar(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = text.encode()
    source = path.parent / (path.name + ".src")
    source.write_bytes(body)
    with tarfile.open(path, "w") as tar:
        tar.add(source, arcname="layer.txt")
    source.unlink()


def digest_of(ref: str) -> str:
    return "sha256:" + hashlib.sha256(ref.encode()).hexdigest()


class Site:
    """A fake checkout with every Red Hat image and the imageset staged."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.root = tmp / "checkout"
        self.stubs = tmp / "stubs"
        self.drive = tmp / "drive"
        self.cache = tmp / "cache"
        self.inventory = tmp / "site" / "hosts.yml"
        self.log = tmp / "stub.log"
        self.root.mkdir()
        shutil.copy(ROOT / "btb", self.root / "btb")
        for name in ("scripts", "pins", "collections", "ansible.cfg"):
            (self.root / name).symlink_to(ROOT / name)
        (self.root / "manifest").mkdir()
        (self.root / "secrets").mkdir()
        self.inventory.parent.mkdir()
        self.inventory.write_text(
            "all:\n  hosts:\n    localhost:\n      ansible_connection: local\n",
            encoding="utf-8",
        )
        group = self.inventory.parent / "group_vars" / "all"
        group.mkdir(parents=True)
        (group / "main.yml").write_text(
            f"cache_dir: {self.cache}\ndrive_stage: {self.drive}\n", encoding="utf-8"
        )
        self.stubs.mkdir()
        for name, body in (("podman", PODMAN), ("ansible-playbook", PLAYBOOK), ("zenity", ZENITY)):
            stub = self.stubs / name
            stub.write_text(body, encoding="utf-8")
            stub.chmod(0o755)
        pins = versions.load_yaml(ROOT / "pins" / "versions.yml")
        catalog = versions.load_yaml(ROOT / "pins" / "catalog.yml")
        self.images = [
            versions.image_ref(item, pins)
            for item in catalog["container_pulls"]
            if item.get("auth") == "redhat"
        ]
        lines = []
        for image in self.images:
            archive = self.drive / image["save"]
            make_tar(archive, image["name"])
            image_archive_stamp.write(archive, digest_of(image["pull"]))
            lines.append(f"{image['pull']} {digest_of(image['pull'])}")
        self.digests = self.root / "manifest" / "image-digests.txt"
        self.digests.write_text("\n".join(lines) + "\n", encoding="utf-8")
        make_tar(self.drive / "imageset" / VERSION / "mirror_000001.tar", "imageset")
        self.secret(KEPT)

    def image(self, name: str) -> dict:
        return next(item for item in self.images if item["name"] == name)

    def archive(self, name: str) -> Path:
        return self.drive / self.image(name)["save"]

    def secret(self, document: dict) -> None:
        path = self.root / "secrets" / "pull-secret.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        path.chmod(0o600)

    def run(self, *args: str, path: str | None = None, **env: str) -> subprocess.CompletedProcess[str]:
        venv = str(Path(sys.executable).parent)
        full = os.environ.copy()
        for name in ("BTB_REGISTRY_AUTH", "BTB_INVENTORY", "RH_OFFLINE_TOKEN"):
            full.pop(name, None)
        full.update(
            PATH=path or f"{self.stubs}:{venv}:{os.environ['PATH']}",
            STUB_LOG=str(self.log),
            STUB_DIR=str(self.tmp),
            **env,
        )
        return subprocess.run(
            [str(self.root / "btb"), "-i", str(self.inventory), *args, "playbooks/fetch.yml"],
            cwd=self.root,
            env=full,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            check=False,
        )

    def calls(self) -> str:
        return self.log.read_text(encoding="utf-8") if self.log.exists() else ""


@pytest.fixture()
def site(tmp_path: Path) -> Site:
    return Site(tmp_path)


def needed(result: subprocess.CompletedProcess[str]) -> str:
    lines = [x for x in result.stderr.splitlines() if x.startswith("registry.redhat.io login needed")]
    assert len(lines) == 1, result.stderr
    return lines[0]


def prompted(site: Site) -> bool:
    return "zenity" in site.calls()


def test_all_verified_skips_the_login(site: Site) -> None:
    result = site.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert (
        f"registry.redhat.io login skipped: all {len(site.images) + 1} Red Hat images "
        "are staged and verified" in result.stdout
    )
    calls = site.calls()
    assert not prompted(site)
    assert "podman login" not in calls
    assert "pull_secret_file=" not in calls
    assert "btb_rh_login_skipped" in calls
    assert '"_pull_secret_skip_registries": ["registry.redhat.io"]' in calls
    assert json.loads((site.root / "secrets" / "pull-secret.json").read_text()) == KEPT


def test_one_missing_image_prompts_and_is_named(site: Site) -> None:
    site.archive("rhel9-redis-6").unlink()
    result = site.run()
    assert result.returncode == 0, result.stdout + result.stderr
    message = needed(result)
    assert "rhel9-redis-6" in message and "archive is missing" in message
    assert "rhel9-postgresql-15" not in message and "imageset" not in message
    assert prompted(site)
    assert "podman login" in site.calls()
    assert flag_values(playbook_lines(site)) == [False]
    merged = json.loads((site.tmp / "merged.json").read_text())
    assert set(merged["auths"]) == {"quay.io", "registry.redhat.io"}


def test_digest_mismatch_prompts_and_is_named(site: Site) -> None:
    archive = site.archive("rhel9-postgresql-15")
    image_archive_stamp.write(archive, digest_of("some other image"))
    result = site.run()
    message = needed(result)
    assert "rhel9-postgresql-15" in message and "registry digest does not match" in message
    assert "rhel9-redis-6" not in message
    assert prompted(site)


def test_changed_archive_prompts_and_is_named(site: Site) -> None:
    make_tar(site.archive("rhel9-redis-6"), "replaced after the stamp")
    message = needed(site.run())
    assert "rhel9-redis-6" in message and "does not match its stamp" in message


def test_short_archive_prompts_and_is_named(site: Site) -> None:
    archive = site.archive("rhel9-redis-6")
    archive.write_bytes(archive.read_bytes()[:700])
    message = needed(site.run())
    assert "rhel9-redis-6" in message and "short or unreadable" in message


def test_image_with_no_digest_line_is_named(site: Site) -> None:
    pull = site.image("rhel9-redis-6")["pull"]
    kept = [x for x in site.digests.read_text().splitlines() if not x.startswith(pull + " ")]
    site.digests.write_text("\n".join(kept) + "\n", encoding="utf-8")
    result = site.run()
    message = needed(result)
    assert "rhel9-redis-6" in message and "no recorded digest" in message
    assert prompted(site)


def test_missing_imageset_prompts_and_is_named(site: Site) -> None:
    (site.drive / "imageset" / VERSION / "mirror_000001.tar").unlink()
    message = needed(site.run())
    assert f"oc-mirror imageset {VERSION}" in message and "mirror_000001.tar is missing" in message
    assert "rhel9" not in message


def test_short_imageset_is_named(site: Site) -> None:
    archive = site.drive / "imageset" / VERSION / "mirror_000001.tar"
    archive.write_bytes(archive.read_bytes()[:700])
    message = needed(site.run())
    assert f"oc-mirror imageset {VERSION}" in message and "short or unreadable" in message


def test_no_terminal_no_zenity_fails_and_names_the_image(site: Site, tmp_path: Path) -> None:
    site.archive("rhel9-redis-6").unlink()
    farm = tmp_path / "farm"
    farm.mkdir()
    for folder in ("/usr/bin", "/bin"):
        for entry in Path(folder).iterdir():
            if entry.name.startswith(("zenity", "podman", "ansible", "python")):
                continue
            try:
                (farm / entry.name).symlink_to(entry)
            except FileExistsError:
                # /bin is /usr/bin on most systems. The first link wins.
                pass
    stubs = tmp_path / "nozenity"
    stubs.mkdir()
    for name in ("podman", "ansible-playbook"):
        (stubs / name).symlink_to(site.stubs / name)
    venv = Path(sys.executable).parent
    result = site.run(path=f"{stubs}:{venv}:{farm}")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "rhel9-redis-6" in needed(result)
    assert "registry.redhat.io is not in secrets/pull-secret.json." in result.stderr
    assert "ansible-playbook" not in site.calls()


def test_refresh_pull_secret_still_prompts(site: Site) -> None:
    result = site.run("--refresh-pull-secret")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "login skipped" not in result.stdout
    assert prompted(site)
    assert flag_values(playbook_lines(site)) == [False]


def test_entry_already_in_the_pull_secret_keeps_the_old_behavior(site: Site) -> None:
    site.secret({"auths": {**KEPT["auths"], **LOGIN["auths"]}})
    site.archive("rhel9-redis-6").unlink()
    result = site.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "registry.redhat.io login" not in result.stdout + result.stderr
    assert not prompted(site)
    assert "pull_secret_file=" not in site.calls()
    assert flag_values(playbook_lines(site)) == [False]


def test_btb_registry_auth_still_works(site: Site, tmp_path: Path) -> None:
    login = tmp_path / "login.json"
    login.write_text(json.dumps(LOGIN), encoding="utf-8")
    result = site.run(BTB_REGISTRY_AUTH=str(login))
    assert result.returncode == 0, result.stdout + result.stderr
    assert not prompted(site)
    assert "login skipped" not in result.stdout
    merged = json.loads((site.tmp / "merged.json").read_text())
    assert set(merged["auths"]) == {"quay.io", "registry.redhat.io"}


def test_unreadable_inventory_fails_closed(site: Site) -> None:
    (site.inventory.parent / "group_vars" / "all" / "main.yml").write_text(
        "cache_dir: {{ broken\n", encoding="utf-8"
    )
    result = site.run()
    assert "registry.redhat.io login needed" in result.stderr
    assert prompted(site)
    assert flag_values(playbook_lines(site)) == [False]


def test_extra_var_moves_the_drive_stage(site: Site, tmp_path: Path) -> None:
    other = tmp_path / "elsewhere"
    result = site.run("-e", f"drive_stage={other}")
    message = needed(result)
    assert "rhel9-redis-6" in message and "archive is missing" in message


def test_helper_counts_match_the_catalog(site: Site) -> None:
    checked, left = rh_images_preflight.review(
        site.root,
        {"drive_stage": str(site.drive), "cache_dir": str(site.cache), "releases": "[]", "versions": {}},
    )
    assert left == []
    assert checked == len(site.images) + 1
    assert len(site.images) == 8


def test_fetch_skips_oc_mirror_only_when_the_login_was_skipped() -> None:
    import yaml

    role = ROOT / "collections" / "drive_builder" / "roles" / "btb"
    tasks = yaml.safe_load((role / "tasks" / "fetch.yml").read_text(encoding="utf-8"))
    block = next(
        task
        for task in tasks
        if task.get("name") == "Create the imageset for each release" and "block" in task
    )
    mirror = next(
        task for task in block["block"] if "ansible.builtin.import_tasks" in task
    )
    assert mirror["when"] == "not (btb_rh_login_skipped | bool)"
    defaults = yaml.safe_load((role / "defaults" / "main.yml").read_text(encoding="utf-8"))
    assert defaults["btb_rh_login_skipped"] is False
    # Every other Red Hat pull in the role is inside pull_image.yml, which
    # pulls only when the archive is missing, short, or mismatched.
    pull = (role / "tasks" / "pull_image.yml").read_text(encoding="utf-8")
    assert "btb_digest_matches | bool" in pull


def playbook_lines(site: Site) -> list[str]:
    return [x for x in site.calls().splitlines() if x.startswith("ansible-playbook ")]


def flag_values(lines: list[str]) -> list[bool]:
    """The btb_rh_login_skipped values the playbook receives, in order."""
    found = []
    for line in lines:
        for match in re.finditer(
            r'"?btb_rh_login_skipped"?:?[=:\s]+(true|false)', line
        ):
            found.append(match.group(1) == "true")
    return found


def test_user_flag_cannot_skip_oc_mirror_when_the_imageset_is_missing(site: Site) -> None:
    (site.drive / "imageset" / VERSION / "mirror_000001.tar").unlink()
    result = site.run("-e", "btb_rh_login_skipped=true")
    assert "oc-mirror imageset" in needed(result)
    values = flag_values(playbook_lines(site))
    assert values[-1] is False, playbook_lines(site)
    # The user's own value is still passed, but it comes before the last one.
    assert True in values


def test_all_verified_still_passes_the_skip_last(site: Site) -> None:
    result = site.run("-e", "btb_rh_login_skipped=false")
    assert "login skipped" in result.stdout
    assert flag_values(playbook_lines(site))[-1] is True


def test_role_refuses_the_skip_when_the_imageset_archive_is_missing(site: Site) -> None:
    """The fetch.yml block re-checks the archive before honoring the skip."""
    import yaml

    role = ROOT / "collections" / "drive_builder" / "roles" / "btb"
    tasks = yaml.safe_load((role / "tasks" / "fetch.yml").read_text(encoding="utf-8"))
    block = next(
        task
        for task in tasks
        if task.get("name") == "Create the imageset for each release" and "block" in task
    )
    # Keep the two guard tasks and the skip message; replace the real oc-mirror
    # import and the archive sweep with markers.
    inner = []
    for task in block["block"]:
        if "ansible.builtin.import_tasks" in task:
            inner.append(
                {
                    "name": "Run oc-mirror",
                    "ansible.builtin.debug": {"msg": "OC_MIRROR_RUNS"},
                    "when": task["when"],
                }
            )
        else:
            inner.append(task)
    play = site.tmp / "guard.yml"
    play.write_text(
        yaml.safe_dump(
            [
                {
                    "name": "Exercise the imageset guard",
                    "hosts": "localhost",
                    "gather_facts": False,
                    "tasks": [{"name": block["name"], "block": inner}],
                }
            ]
        ),
        encoding="utf-8",
    )
    inventory = site.tmp / "guard-hosts"
    inventory.write_text("localhost ansible_connection=local\n", encoding="utf-8")

    def run_guard(skipped: bool) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(inventory),
                str(play),
                "-e",
                f"drive_stage={site.drive}",
                "-e",
                json.dumps({"btb_resolved": {"releases": [{"version": VERSION}]}}),
                "-e",
                json.dumps({"btb_rh_login_skipped": skipped}),
            ],
            cwd=ROOT,
            env={**os.environ, "ANSIBLE_CONFIG": str(ROOT / "ansible.cfg")},
            text=True,
            capture_output=True,
            check=False,
        )

    present = run_guard(True)
    assert present.returncode == 0, present.stdout + present.stderr
    assert "OC_MIRROR_RUNS" not in present.stdout
    assert "Skipping oc-mirror" in present.stdout

    (site.drive / "imageset" / VERSION / "mirror_000001.tar").unlink()
    missing = run_guard(True)
    text = missing.stdout + missing.stderr
    assert missing.returncode != 0, text
    assert "mirror_000001.tar" in text and "is missing" in text
    assert "OC_MIRROR_RUNS" not in text

    normal = run_guard(False)
    assert normal.returncode == 0, normal.stdout + normal.stderr
    assert "OC_MIRROR_RUNS" in normal.stdout


def test_inventory_release_does_not_replace_the_pinned_release(site: Site) -> None:
    """Inventory says 4.19.1 (staged); pins say 4.20.36 (missing)."""
    group = site.inventory.parent / "group_vars" / "all"
    with (group / "main.yml").open("a", encoding="utf-8") as handle:
        handle.write(
            'openshift_releases:\n  - version: "4.19.1"\n'
            '    channel: stable-4.19\n    rhcos: "4.19.1"\n'
        )
    (site.drive / "imageset" / VERSION / "mirror_000001.tar").unlink()
    make_tar(site.drive / "imageset" / "4.19.1" / "mirror_000001.tar", "old release")
    result = site.run()
    message = needed(result)
    assert f"oc-mirror imageset {VERSION}" in message, message
    assert "4.19.1" not in message
    assert prompted(site)
    assert flag_values(playbook_lines(site))[-1] is False


def test_extra_var_versions_do_not_replace_the_pinned_versions(site: Site) -> None:
    result = site.run("-e", "quay_version=v9.9.9", "-e", "clair_version=v9.9.9")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "login skipped" in result.stdout


def vault_encrypt(path: Path, password: Path) -> None:
    subprocess.run(
        [
            "ansible-vault",
            "encrypt",
            "--vault-password-file",
            str(password),
            "--encrypt-vault-id",
            "default",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_vaulted_inventory_is_read_by_the_probe_with_a_password_file(site: Site) -> None:
    password = site.tmp / "vault-pass"
    password.write_text("example-vault-password\n", encoding="utf-8")
    vault_encrypt(site.inventory.parent / "group_vars" / "all" / "main.yml", password)
    result = site.run("--vault-password-file", str(password))
    assert "login skipped" in result.stdout, result.stdout + result.stderr
    assert not prompted(site)


def test_vaulted_inventory_without_a_password_fails_closed(site: Site) -> None:
    password = site.tmp / "vault-pass"
    password.write_text("example-vault-password\n", encoding="utf-8")
    vault_encrypt(site.inventory.parent / "group_vars" / "all" / "main.yml", password)
    result = site.run()
    assert "registry.redhat.io login needed" in result.stderr
    assert "login skipped" not in result.stdout
    assert flag_values(playbook_lines(site))[-1] is False
