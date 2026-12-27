# Users, accounts and limits

All of it is in `inventory/group_vars/all/accounts.yml`, which has an example in comments.

- `cluster_groups` and `cluster_users` become LDAP groups and users. Each user has one primary `group`.
- `slurm_accounts` and the `accounts` of each user become Slurm accounts and associations. A user in several accounts needs a `default_account`.
- `slurm_qos` holds the limits: `max_wall`, `max_tres_per_user`, `max_jobs_per_user` and so on.
- `slurm_partitions` become partitions in `slurm.conf`, limited with `allow_accounts` and `allow_qos` if you want.

Never change a `uid` or `gid`: they own the files in `/home`. To move a user, change their `group`, `accounts` and `default_account`.

Put times in quotes: `max_wall: "12:00:00"`. Without them YAML reads 12:00:00 as the number 43200, which Slurm takes as minutes, so 30 days. The roles stop on a time that is a number.

## Checks

The roles check the lists together before they change anything, and stop with every problem they find: names that are not lower case, an account, QOS, group, user or node that is not listed, parents that loop, and a QOS `max_wall` longer than the `max_time` of a partition that allows it.

## Applying

`slurm-accounts.yml` reads the database and runs only the `sacctmgr` commands needed. `--check --diff` shows them first. A limit removed from the file is removed in Slurm too.

Things in Slurm that are not in the file, such as an account made by hand, are reported and left alone. `slurm_accounts_prune: true` removes them, except the `root` account and the `normal` QOS.

Slurm will not remove a user from an account while they have a running job. The playbook then makes the other changes, names the user and the job, and fails. Run it again when the job has ended.

## Limits

Put limits in QOS rather than on accounts or partitions. Slurm 22.05 takes a limit from the partition QOS first, then the job QOS, then the user, then the account. A partition's `max_time` caps the `max_wall` of every QOS unless the QOS has the `PartitionTimeLimit` flag.

A QOS with `DenyOnLimit` refuses a job over its limits when it is submitted. Without it, the job waits in the queue forever.

Fairshare and QOS priority only count with `PriorityType=priority/multifactor`, which `slurm.conf` has. Change the weights with `slurm_conf_options`.

## What has been tested

The container test covers a user in two accounts, moving a user, a changed and a removed QOS limit, a new coordinator, a hand-made account that survives, `--check` leaving the database alone, `DenyOnLimit` refusing a job over `max_wall`, and `prune: true` removing a hand-made account and QOS while keeping `root` and the listed ones. The Python tests cover the checks, reading `sacctmgr` output and the commands for each change.

Not in the container test: parents other than `root`, `admin_level`, and a running job blocking a removal. That last one was tried by hand on Slurm 22.05.11 and behaved as described above. A held job did not block it.
