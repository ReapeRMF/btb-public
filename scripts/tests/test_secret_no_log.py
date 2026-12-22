"""The secret checker ignores pull_secret role variable names."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def checker():
    path = ROOT / "scripts" / "check-secret-no-log.py"
    spec = importlib.util.spec_from_file_location("check_secret_no_log", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_role_variable_names_are_not_treated_as_secret_text():
    module = checker()
    failures: list[str] = []
    task = {
        "name": "Stop when neither source is available",
        "ansible.builtin.fail": {
            "msg": "No hand-placed file at {{ _pull_secret_manual_path }}."
        },
    }
    module.consider(task, "role.yml", failures)
    assert failures == []


def test_a_secret_variable_without_no_log_fails():
    module = checker()
    failures: list[str] = []
    task = {
        "name": "Show the token",
        "ansible.builtin.debug": {"var": "_pull_secret_offline_token"},
    }
    module.consider(task, "role.yml", failures)
    assert failures


def test_ilo_password_without_no_log_fails():
    module = checker()
    failures: list[str] = []
    task = {
        "name": "Show the iLO secret",
        "ansible.builtin.debug": {"var": "ilo_pxe_prep_password"},
    }
    module.consider(task, "role.yml", failures)
    assert failures


def test_ilo_password_with_no_log_passes():
    module = checker()
    failures: list[str] = []
    task = {
        "name": "Read iLO",
        "community.general.redfish_info": {"password": "{{ ilo_pxe_prep_password }}"},
        "no_log": True,
    }
    module.consider(task, "role.yml", failures)
    assert failures == []


def test_a_literal_secret_path_still_fails():
    module = checker()
    failures: list[str] = []
    task = {
        "name": "Copy the file",
        "ansible.builtin.copy": {"src": "secrets/pull-secret.json"},
    }
    module.consider(task, "role.yml", failures)
    assert failures
