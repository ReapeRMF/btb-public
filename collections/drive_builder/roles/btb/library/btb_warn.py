#!/usr/bin/python
"""Show a real Ansible [WARNING] for each message.

ansible.builtin.debug prints a message but no [WARNING], and a warning
is what an operator reads at the end of a long fetch. This module warns
once per message and changes nothing.
"""

from __future__ import annotations

from ansible.module_utils.basic import AnsibleModule

DOCUMENTATION = r"""
module: btb_warn
short_description: Show an Ansible [WARNING] for each message
description:
  - Calls the module warning hook once per message. Changes nothing.
options:
  messages:
    description: Warning texts. An empty list prints nothing.
    type: list
    elements: str
    required: true
"""

EXAMPLES = r"""
- name: Warn about each skipped optional package
  btb_warn:
    messages: ["python3-exampleoptional is not staged"]
"""

RETURN = r"""
warned:
  description: How many warnings were shown.
  type: int
  returned: always
"""


def main() -> None:
    module = AnsibleModule(
        argument_spec={"messages": {"type": "list", "elements": "str", "required": True}},
        supports_check_mode=True,
    )
    messages = [m for m in module.params["messages"] if m.strip()]
    for message in messages:
        module.warn(message)
    module.exit_json(changed=False, warned=len(messages))


if __name__ == "__main__":
    main()
