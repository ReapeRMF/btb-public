# Syntax-check stub. Not a working module.
from ansible.module_utils.basic import AnsibleModule

DOCUMENTATION = """
module: infra.quay_configuration.quay_organization
short_description: Syntax-check stub
description: Syntax-check stub
author: Build the Builder
"""
EXAMPLES = """stub"""
RETURN = """stub"""


def main():
    module = AnsibleModule(argument_spec={}, supports_check_mode=True)
    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
