#!/usr/bin/python
# Makes QOS, accounts, users and associations in the Slurm database match the
# lists, with as few sacctmgr commands as possible.

DOCUMENTATION = r"""
module: slurm_accounts
short_description: Manage Slurm QOS, accounts, users and associations
description:
  - Reads the current state with sacctmgr, works out the difference, and runs
    only the commands needed, in this order. QOS, accounts with parents first,
    users and associations, default accounts and coordinators, removals.
  - A limit that is no longer in the lists is cleared.
  - Without prune, things in Slurm that are not in the lists are reported in
    unmanaged and left alone. With prune they are removed, except the root
    account and the normal QOS.
  - Supports check mode and diff.
options:
  cluster: {type: str, required: true}
  qos: {type: list, elements: dict, default: []}
  accounts: {type: list, elements: dict, default: []}
  users: {type: list, elements: dict, default: []}
  prune: {type: bool, default: false}
"""

import shlex

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.slurm_model import (
    ASSOC_FORMAT, COORD_FORMAT, QOS_FORMAT, USER_FORMAT, parse_descriptions, parse_state, plan)

# The messages sacctmgr prints when it did nothing because nothing differed.
NOTHING = ("Nothing modified", "Nothing new added")


def sacctmgr(module, *args):
    rc, out, err = module.run_command(["sacctmgr"] + list(args))
    if rc != 0:
        module.fail_json(msg="sacctmgr %s failed: %s" % (" ".join(args), (err or out).strip()))
    return out


def read_state(module, cluster):
    where = "cluster=%s" % cluster
    state = parse_state(
        sacctmgr(module, "-nP", "show", "qos", "format=" + QOS_FORMAT),
        sacctmgr(module, "-nP", "show", "assoc", "where", where, "format=" + ASSOC_FORMAT),
        sacctmgr(module, "-nP", "show", "account", "withcoord", "format=" + COORD_FORMAT),
        sacctmgr(module, "-nP", "show", "user", "format=" + USER_FORMAT),
    )
    descriptions = parse_descriptions(
        sacctmgr(module, "-nP", "show", "account", "format=account,description"))
    for name, account in state["accounts"].items():
        account["description"] = descriptions.get(name)
    state["orphans"] = [name for name in descriptions if name not in state["accounts"]]
    return state


def main():
    module = AnsibleModule(
        argument_spec=dict(
            cluster=dict(type="str", required=True),
            qos=dict(type="list", elements="dict", default=[]),
            accounts=dict(type="list", elements="dict", default=[]),
            users=dict(type="list", elements="dict", default=[]),
            prune=dict(type="bool", default=False),
        ),
        supports_check_mode=True,
    )
    p = module.params
    current = read_state(module, p["cluster"])
    changes, unmanaged = plan(current, p["qos"], p["accounts"], p["users"], p["cluster"], p["prune"])
    commands = ["sacctmgr -i " + " ".join(shlex.quote(a) for a in c.argv) for c in changes]
    result = dict(changed=bool(changes), commands=commands, unmanaged=unmanaged,
                  changes=[c.summary for c in changes])
    if module._diff:
        result["diff"] = dict(prepared="\n".join(commands) + ("\n" if commands else ""))
    if unmanaged:
        module.warn("In Slurm but not in the lists, and left alone: %s. "
                    "Set slurm_accounts_prune to remove them." % ", ".join(unmanaged))
    if module.check_mode:
        module.exit_json(**result)

    blocked, done = [], []
    # The QOS that were made, also when a later command fails, so the role can
    # make slurmctld read slurm.conf again.
    result["added_qos"] = []
    for change in changes:
        rc, out, err = module.run_command(["sacctmgr", "-i"] + change.argv)
        text = (out + err).strip()
        if rc == 0 or any(n in text for n in NOTHING):
            done.append(change.summary)
            if change.argv[:2] == ["add", "qos"]:
                result["added_qos"].append(change.argv[2])
            continue
        if "Job(s) active" in text:
            # Finish the rest, then fail and say who it was.
            jobs = [w.strip() for w in text.split("JobID =")[1:]]
            blocked.append("%s (jobs %s)" % (change.summary, ", ".join(j.split()[0] for j in jobs if j)))
            continue
        module.fail_json(msg="sacctmgr -i %s failed: %s" % (" ".join(change.argv), text),
                         done=done, **{k: v for k, v in result.items() if k != "changed"})
    result["done"] = done
    if blocked:
        result["blocked"] = blocked
        module.fail_json(
            msg="Slurm would not %s, because of running jobs. Everything else was changed. "
                "Run slurm-accounts.yml again when the jobs have ended." % "; ".join(blocked),
            **result)
    module.exit_json(**result)


if __name__ == "__main__":
    main()
