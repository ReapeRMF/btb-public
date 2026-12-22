"""Test-only Ansible strategy used by test_custom_site_role_flag.py.

It runs a play's control-flow tasks for real (include_role, include_tasks,
include_vars, facts, assert, stat, debug, meta) and never runs any other
module, so nothing on the machine changes. Every task the play reaches is
recorded to $FWTRACE_FILE as "role<TAB>task name", including tasks whose
"when" is false (the same set --list-tasks prints), except that dynamic
include_role entries are expanded into the tasks of the roles they load.
Skipped include_role entries are not expanded, just as at run time.

Not running set_fact means a later task can fail on a variable that a
set_fact would have computed. The plays that do this stop at the same point
before and after the flag change, so comparisons stay valid.
"""

from __future__ import annotations

import os

from ansible import constants as C
from ansible.errors import AnsibleError
from ansible.plugins.strategy.linear import StrategyModule as LinearStrategyModule
from ansible.template import Templar

REAL_ACTIONS = set(
    list(C._ACTION_ALL_INCLUDES)
    + list(C._ACTION_INCLUDE_VARS)
    + list(C._ACTION_META)
    + list(C._ACTION_SETUP)
    + [
        "ansible.builtin.assert", "assert", "ansible.legacy.assert",
        "ansible.builtin.stat", "stat", "ansible.legacy.stat",
        "ansible.builtin.debug", "debug", "ansible.legacy.debug",
        "ansible.legacy.include_role", "ansible.legacy.include_tasks",
        "ansible.legacy.include_vars",
    ]
)


class StrategyModule(LinearStrategyModule):
    def _record(self, task: object, templar: Templar) -> None:
        path = os.environ.get("FWTRACE_FILE")
        if not path:
            return
        role = task._role.get_name() if task._role else ""  # type: ignore[attr-defined]
        try:
            name = templar.template(task.name)  # type: ignore[attr-defined]
        except AnsibleError:
            name = task.name  # type: ignore[attr-defined]
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{role}\t{name}\n")

    def _queue_task(self, host, task, task_vars, play_context):  # type: ignore[no-untyped-def]
        templar = Templar(loader=self._loader, variables=task_vars)
        try:
            action = templar.template(task.action)
        except AnsibleError:
            action = task.action
        self._record(task, templar)
        if action in REAL_ACTIONS:
            return super()._queue_task(host, task, task_vars, play_context)
        self._blocked_hosts[host.get_name()] = False
        return None
