#!/usr/bin/python
# Checks cluster_groups, cluster_users, slurm_accounts, slurm_qos and
# slurm_partitions together, before any role changes anything.

DOCUMENTATION = r"""
module: slurm_model_check
short_description: Check the account model before anything is changed
description:
  - Fails with every problem found in the lists, such as names that are not
    lower case, references to accounts, QOS, groups, users or nodes that do
    not exist, parent cycles, or a QOS max_wall that its partition caps.
  - Runs no Slurm or LDAP command.
options:
  qos: {type: list, elements: dict, default: []}
  accounts: {type: list, elements: dict, default: []}
  partitions: {type: list, elements: dict, default: []}
  groups: {type: list, elements: dict, default: []}
  users: {type: list, elements: dict, default: []}
  nodes: {type: list, elements: str, default: []}
  legacy: {type: bool, default: false, description: True when slurm_groups is still set.}
"""

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.slurm_model import validate


def main():
    module = AnsibleModule(
        argument_spec=dict(
            qos=dict(type="list", elements="dict", default=[]),
            accounts=dict(type="list", elements="dict", default=[]),
            partitions=dict(type="list", elements="dict", default=[]),
            groups=dict(type="list", elements="dict", default=[]),
            users=dict(type="list", elements="dict", default=[]),
            nodes=dict(type="list", elements="str", default=[]),
            legacy=dict(type="bool", default=False),
        ),
        supports_check_mode=True,
    )
    p = module.params
    errors = validate(p["qos"], p["accounts"], p["partitions"], p["groups"], p["users"],
                      p["nodes"], p["legacy"])
    if errors:
        module.fail_json(msg="The account model has %d problem(s): %s" % (len(errors), " ".join(errors)),
                         errors=errors)
    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
