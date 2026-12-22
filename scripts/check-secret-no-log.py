#!/usr/bin/env python3
"""Fail when a task touches a secret and does not set no_log: true."""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class SecretLoader(yaml.SafeLoader):
    pass


def _unknown_tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node):
    del tag_suffix
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


SecretLoader.add_multi_constructor("!", _unknown_tag)
NEEDLES = (
    "_edge_shared_password",
    "_bmc_password",
    "_semaphore_access_key_encryption",
    "_edge_mirror_registry_admin_password",
    "pull-secret",
    "pull_secret",
    "pull secret",
    ".edge-secret",
    "kickstart.env",
    "vault_pass",
    "!vault",
    "quay_tls_private_key",
    "mirror_pull_token",
    "mirror_push_token",
    "mirror-robot",
    "quay_users[0].password",
    "item.password",
    "quay_password",
    "mariadb_root_password",
    "quay_db_password",
    "quay_db_admin_password",
    "quay_redis_password",
    "clair_db_password",
    "clair_db_admin_password",
    "semaphore_admin_user_password",
    "semaphore_access_key_encryption",
    "site-vault-id",
    "container_registry.users",
    "vault_ilo_password",
    "ilo_pxe_prep_password",
    "ocp_cluster_admin_user_password",
    "_ocp_cluster_admin_user_secret_",
)
NON_SECRET_NAMES = (
    "ocp_cluster_admin_user_password_command",
    "_pull_secret_manual_path",
    "_pull_secret_online_fetch_enabled",
    "_pull_secret_refresh",
    "_pull_secret_sso_url",
    "_pull_secret_access_token_url",
    "_pull_secret_required_registries",
    "_pull_secret_vault_dest",
    "_pull_secret_vault_id",
    "_pull_secret_vault_id_client",
    "_pull_secret_work_dir",
    "_pull_secret_temp_path",
    "_pull_secret_plain_path",
    "_pull_secret_cipher_path",
    "_pull_secret_stamp_path",
    "_pull_secret_uri_timeout",
    "_pull_secret_validate_certs",
    "_pull_secret_ephemeral",
    "_pull_secret_runtime_path",
    "_pull_secret_skip_network",
    "_pull_secret_token_present",
    "_pull_secret_from_cache",
    "_pull_secret_vault_current",
    "_pull_secret_online_object",
    "_pull_secret_cleanup_path",
    "_pull_secret_vault_bin",
    "_pull_secret_client_stat",
    "_pull_secret_tmpdir",
    "_pull_secret_manual_stat",
    "_pull_secret_source_path",
    "_pull_secret_vault_stat",
    "_pull_secret_cached",
    "_pull_secret_cached_check",
    "_pull_secret_hash",
    "_pull_secret_stamp",
    "_pull_secret_opened",
    "_pull_secret_auth_document_check",
    "pull_secret_file",
)
SKIP_KEYS = {"block", "rescue", "always", "tasks", "handlers", "pre_tasks", "post_tasks"}
TASK_ROOTS = (
    ROOT / "collections" / "edge_host",
    ROOT / "collections" / "drive_builder",
)


def task_text(task: dict) -> str:
    visible = {key: value for key, value in task.items() if key not in SKIP_KEYS}
    dumped = yaml.safe_dump(visible, default_flow_style=False)
    # Only path and flag names are ignored. A secret variable such as
    # _pull_secret_offline_token still has to be no_log.
    for name in sorted(NON_SECRET_NAMES, key=len, reverse=True):
        dumped = dumped.replace(name, "allowed_name")
    dumped = dumped.replace("name: pull_secret", "name: role")
    return dumped.replace("role: pull_secret", "role: role")


def walk(node, path: str, failures: list[str]) -> None:
    if isinstance(node, list):
        for item in node:
            if isinstance(item, dict):
                consider(item, path, failures)
                for key in SKIP_KEYS:
                    if key in item:
                        walk(item[key], path, failures)
    elif isinstance(node, dict):
        for key in ("tasks", "handlers", "pre_tasks", "post_tasks"):
            if key in node:
                walk(node[key], path, failures)


def consider(task: dict, path: str, failures: list[str]) -> None:
    action_keys = [key for key in task if key not in {"name", "when", "tags", "vars", "loop", "register", "notify", "become", "environment", "args"} | SKIP_KEYS]
    if "name" not in task and not action_keys:
        return
    text = task_text(task)
    if not any(needle in text for needle in NEEDLES):
        return
    if task.get("no_log") is True:
        return
    name = task.get("name", action_keys[0] if action_keys else "task")
    failures.append(f"{path}: {name}")


def main() -> int:
    failures: list[str] = []
    files: list[Path] = []
    for root in TASK_ROOTS:
        files.extend(root.rglob("*.yml"))
        files.extend(root.rglob("*.yaml"))
    for path in sorted(set(files)):
        if "tests" in path.parts:
            continue
        try:
            documents = list(yaml.load_all(path.read_text(encoding="utf-8"), Loader=SecretLoader))
        except yaml.YAMLError as exc:
            failures.append(f"{path}: YAML parse error: {exc}")
            continue
        relative = path.relative_to(ROOT).as_posix()
        for document in documents:
            walk(document, relative, failures)
    if failures:
        print("tasks that touch a secret and lack no_log: true:", file=sys.stderr)
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1
    print(f"secret no_log check passed ({len(files)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
