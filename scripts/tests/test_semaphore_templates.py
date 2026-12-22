"""Semaphore templates point at playbooks the built drive installs.

The staged-layout rule is the pair of copies in
scripts/stage-drive-payload.sh and payload/ks.cfg.
collections/edge_host/playbooks becomes media ansible/playbooks, and
the kickstart installs that directory at
/var/lib/edge-ansible/playbooks. The project backup is copied as a
file. semaphore-backup.yaml does not rewrite playbook paths, so the
JSON strings are the paths Semaphore restores.

Semaphore 2.18.12 project backups identify templates by name. Numeric
ids are omitted (backup:"-" on Template.ID) and restore allocates them.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BACKUP = (
    ROOT
    / "collections/edge_host/roles/ocp_infra_edge_mirror_registry/files"
    / "semaphore-backup-edge.json"
)
STAGER = ROOT / "scripts" / "stage-drive-payload.sh"
KS = ROOT / "payload" / "ks.cfg"
IMPORT_TASK = (
    ROOT
    / "collections/edge_host/roles/ocp_infra_edge_mirror_registry/tasks"
    / "semaphore-backup.yaml"
)

# Pinned names. The other templates are checked by invariant, not by a
# frozen list of pairs.
NEW_TEMPLATES = {
    "03 - Install OCP Cluster": "playbooks/ocp-cluster-install.yaml",
}
# Dated with the entries in docs/lint-followups.md. Remove a playbook
# from this map in the same change that implements it and deletes that
# dated line. Empty: the cluster install plays landed 2026-12-09.
NOT_YET_IMPLEMENTED: dict[str, tuple[str, str]] = {}
# Roles a template playbook may name before they are in the tree. Each
# include must be conditional on the named flag, so the play skips it
# while the role is missing. Remove an entry when its role merges.
PENDING_ROLES = {
    "ocp_cluster_admin_user": "ocp_cluster_admin_user_enabled",  # PR #42
}
FOLLOWUPS = ROOT / "docs" / "lint-followups.md"
ROLE_KEYS = (
    "ansible.builtin.include_role",
    "ansible.builtin.import_role",
    "include_role",
    "import_role",
)
CONTENT_MODULES = {
    "ansible.builtin.copy",
    "ansible.builtin.template",
    "ansible.builtin.lineinfile",
    "ansible.builtin.blockinfile",
    "ansible.builtin.replace",
    "copy",
    "template",
    "lineinfile",
    "blockinfile",
    "replace",
}


def load_backup() -> dict:
    return json.loads(BACKUP.read_text(encoding="utf-8"))


def _walk_strings(value: object) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_walk_strings(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_walk_strings(item))
    return found


def assert_import_copies_backup() -> None:
    """The import task copies the backup file and does not rewrite it."""
    tasks = yaml.safe_load(IMPORT_TASK.read_text(encoding="utf-8"))
    assert isinstance(tasks, list) and tasks, IMPORT_TASK
    copies = []
    for task in tasks:
        assert isinstance(task, dict), task
        modules = [key for key in task if key not in {"name", "when", "tags", "vars"}]
        assert modules, task
        for module in modules:
            spec = task[module]
            if module in {"ansible.builtin.copy", "copy"} and isinstance(spec, dict):
                copies.append(spec)
            if module in CONTENT_MODULES and isinstance(spec, dict):
                assert "content" not in spec, module
    assert len(copies) == 1, copies
    assert copies[0]["src"] == "{{ ocp_infra_edge_mirror_registry_semaphore_backup_filename }}"
    assert copies[0]["dest"] == "{{ ocp_infra_edge_mirror_registry_semaphore_backup_dir }}"


def staged_layout() -> tuple[Path, Path, str]:
    """Return the repo playbooks dir, the media relative dir, and the install path."""
    stager = STAGER.read_text(encoding="utf-8")
    ks = KS.read_text(encoding="utf-8")
    stage = re.search(
        r'cp -a "\$root/(collections/edge_host/playbooks)" '
        r'"\$dest/(ansible/playbooks)"',
        stager,
    )
    refresh = re.search(
        r'"\$root/(collections/edge_host/playbooks)/" '
        r'"\$dest/(ansible/playbooks)/"',
        stager,
    )
    kick = re.search(
        r'cp -a "\$src/ansible/playbooks" '
        r"/mnt/sysimage(/var/lib/edge-ansible/playbooks)",
        ks,
    )
    assert stage is not None, (
        "scripts/stage-drive-payload.sh no longer copies "
        "collections/edge_host/playbooks to ansible/playbooks"
    )
    assert refresh is not None, (
        "scripts/stage-drive-payload.sh no longer rsyncs "
        "collections/edge_host/playbooks to ansible/playbooks on --refresh"
    )
    assert kick is not None, (
        "payload/ks.cfg no longer copies ansible/playbooks to "
        "/var/lib/edge-ansible/playbooks"
    )
    assert stage.group(1) == refresh.group(1)
    assert stage.group(2) == refresh.group(2)
    repo_playbooks = ROOT / stage.group(1)
    assert repo_playbooks.is_dir()
    assert_import_copies_backup()
    return repo_playbooks, Path(stage.group(2)), kick.group(1)


def resolve_playbook(git_url: str, playbook: str) -> Path:
    repo_playbooks, _media, installed_playbooks = staged_layout()
    installed_root = str(Path(installed_playbooks).parent)
    if git_url != installed_root and not git_url.startswith(installed_root + "/"):
        raise AssertionError(git_url)
    relative_root = git_url[len(installed_root):].lstrip("/")
    return (repo_playbooks.parent / relative_root / playbook).resolve()


def roles_in_task(task: dict) -> list[str]:
    found: list[str] = []
    for key in ROLE_KEYS:
        spec = task.get(key)
        if isinstance(spec, str):
            found.append(spec)
        elif isinstance(spec, dict) and isinstance(spec.get("name"), str):
            found.append(spec["name"])
    for section in ("block", "rescue", "always"):
        for child in task.get(section) or []:
            if isinstance(child, dict):
                found.extend(roles_in_task(child))
    return found


def roles_in_playbook(path: Path) -> list[str]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    plays = document if isinstance(document, list) else [document]
    found: list[str] = []
    for play in plays:
        if not isinstance(play, dict):
            continue
        for role in play.get("roles") or []:
            if isinstance(role, str):
                found.append(role)
            elif isinstance(role, dict):
                role_name = role.get("role", role.get("name"))
                if isinstance(role_name, str):
                    found.append(role_name)
        for section in ("pre_tasks", "tasks", "post_tasks", "handlers"):
            for task in play.get(section) or []:
                if isinstance(task, dict):
                    found.extend(roles_in_task(task))
    return found


def test_install_templates_replace_the_missing_playbook() -> None:
    backup = load_backup()
    templates = backup["templates"]
    names = [item["name"] for item in templates]
    assert len(names) == len(set(names))
    # One bare-metal install template. vSphere is not supported.
    assert [name for name in names if name.startswith("03")] == ["03 - Install OCP Cluster"]
    assert not any("vSphere" in name or "not yet implemented" in name for name in names)
    for text in _walk_strings(backup):
        assert "ocp-install.yaml" not in text
    for template in templates:
        assert "id" not in template, template["name"]
        assert template["name"]
        assert template["playbook"]
        assert template["repository"] == "OCP Playbooks"
        assert template["inventory"] == "OCP Inventory"
    by_name = {item["name"]: item for item in templates}
    for name, playbook in NEW_TEMPLATES.items():
        assert by_name[name]["playbook"] == playbook
    assert not set(NOT_YET_IMPLEMENTED) & set(NEW_TEMPLATES.values())
    (metal_name,) = NEW_TEMPLATES
    metal = by_name[metal_name]
    assert metal["environments"] == ["Configuration Root Path"]
    assert metal["survey_vars"] == []
    assert metal["roles"] == []
    assert metal["vaults"] == [{"type": "password", "vault_key": "ansible-vault"}]
    assert metal["task_params"] == {
        "allow_override_skip_galaxy_install": True,
        "skip_galaxy_install": True,
    }
    assert metal["app"] == "ansible"
    assert metal["arguments"] == "[]"
    assert metal["type"] == ""


@pytest.fixture(scope="module")
def staged_oem(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("oem")
    subprocess.run(
        ["bash", str(STAGER), str(ROOT), str(dest)],
        check=True,
        text=True,
        capture_output=True,
    )
    return dest


def test_every_template_playbook_is_staged(staged_oem: Path) -> None:
    backup = load_backup()
    repo_playbooks, media_playbooks, installed_playbooks = staged_layout()
    installed_root = str(Path(installed_playbooks).parent)
    repos = {item["name"]: item for item in backup["repositories"]}
    ocp = repos["OCP Playbooks"]
    # The repository root is the Ansible tree. Template paths already
    # start with playbooks/, which is the directory the kickstart installs.
    assert ocp["git_url"] == installed_root
    assert ocp["git_url"] != installed_playbooks
    media_root = staged_oem / media_playbooks.parent
    for template in backup["templates"]:
        git_url = repos[template["repository"]]["git_url"]
        playbook = template["playbook"]
        assert "ocp-install.yaml" not in playbook
        resolved = resolve_playbook(git_url, playbook)
        assert resolved.is_file(), resolved
        assert repo_playbooks.resolve() in resolved.parents
        relative = resolved.relative_to(repo_playbooks.resolve())
        assert "playbooks" not in relative.parts, relative
        staged = media_root / playbook
        assert staged.is_file(), staged
        assert staged.read_bytes() == resolved.read_bytes()


def _role_cases() -> list[pytest.ParameterSet]:
    return [
        pytest.param(template["name"], id=template["name"])
        for template in load_backup()["templates"]
    ]


def assert_not_yet_implemented(path: Path, dated: str, repo_path: str) -> None:
    assert roles_in_playbook(path) == []
    text = path.read_text(encoding="utf-8")
    assert "acs-cluster" not in text
    document = yaml.safe_load(text)
    plays = document if isinstance(document, list) else [document]
    messages: list[str] = []
    for play in plays:
        assert isinstance(play, dict)
        for task in play.get("tasks") or []:
            spec = task.get("ansible.builtin.fail") if isinstance(task, dict) else None
            if isinstance(spec, dict) and isinstance(spec.get("msg"), str):
                messages.append(spec["msg"])
    assert messages, path
    assert all("docs/lint-followups.md" in message for message in messages)
    followups = FOLLOWUPS.read_text(encoding="utf-8")
    assert f"{dated}: `{repo_path}`" in followups


def assert_pending_role_is_guarded(path: Path, role: str, flag: str) -> None:
    """A role that is not in the tree yet may only be included behind its flag."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    guarded = []
    for play in document:
        for task in play.get("tasks") or []:
            if role in roles_in_task(task):
                assert "ansible.builtin.include_role" in task, task
                guarded.append(task)
    assert guarded, f"{role} not found in {path}"
    text = path.read_text(encoding="utf-8")
    assert flag in text, f"{path} includes {role} without {flag}"
    for task in guarded:
        assert task.get("when"), f"{path}: include of {role} has no when"


def test_pending_role_guard_rejects_an_unguarded_include(tmp_path: Path) -> None:
    play = tmp_path / "play.yaml"
    play.write_text(
        "- hosts: all\n  tasks:\n    - ansible.builtin.include_role:\n        name: ocp_cluster_admin_user\n",
        encoding="utf-8",
    )
    with pytest.raises(AssertionError):
        assert_pending_role_is_guarded(play, "ocp_cluster_admin_user", "ocp_cluster_admin_user_enabled")


@pytest.mark.parametrize("template_name", _role_cases())
def test_staged_template_roles_resolve(staged_oem: Path, template_name: str) -> None:
    backup = load_backup()
    template = next(item for item in backup["templates"] if item["name"] == template_name)
    _repo_playbooks, media_playbooks, _installed = staged_layout()
    repos = {item["name"]: item for item in backup["repositories"]}
    playbook = resolve_playbook(repos[template["repository"]]["git_url"], template["playbook"])
    staged_playbook = staged_oem / media_playbooks.parent / template["playbook"]
    assert staged_playbook.is_file(), staged_playbook
    assert staged_playbook.read_bytes() == playbook.read_bytes()
    if template["playbook"] in NOT_YET_IMPLEMENTED:
        dated, repo_path = NOT_YET_IMPLEMENTED[template["playbook"]]
        assert_not_yet_implemented(staged_playbook, dated, repo_path)
        return
    roles_root = (staged_oem / media_playbooks.parent / "roles").resolve()
    names = roles_in_playbook(playbook)
    assert names, playbook
    for name in names:
        role_path = (roles_root / name).resolve()
        role_path.relative_to(roles_root)
        if name in PENDING_ROLES and not role_path.exists():
            assert_pending_role_is_guarded(playbook, name, PENDING_ROLES[name])
            continue
        assert role_path.is_dir(), role_path
        assert (role_path / "tasks").is_dir(), role_path
