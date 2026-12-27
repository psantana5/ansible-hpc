# Upgrading

## From slurm_groups

`slurm_groups` and `slurm_admin_accounts` are gone, and the roles stop if `slurm_groups` is still set. To stay on `slurm_groups` for now, use the tag `v2.1`, not `v2`: `v2` still numbers users by their position in the list.

Before:

```yaml
slurm_admin_accounts: [admins]
slurm_groups:
  - name: physics
    description: Physics department
    gid: 5001
    partition: physics
    members:
      - {name: alice, uid: 1001}
      - {name: bob, uid: 1002}
```

After, in `accounts.yml`:

```yaml
cluster_groups:
  - {name: physics, gid: 5001}
cluster_users:
  - {name: alice, uid: 1001, group: physics, accounts: [physics], default_account: physics}
  - {name: bob, uid: 1002, group: physics, accounts: [physics], default_account: physics}
slurm_accounts:
  - name: physics
    description: Physics department
  - name: admins
slurm_partitions:
  - name: batch
    default: true
  - name: physics
    allow_accounts: [physics, admins]
```

Keep every `uid` and `gid` as it was. `openldap.yml` stops and lists the differences if LDAP has other numbers. Run `slurm-accounts.yml --check --diff` first to see what it would change.

## From v2

- `slurm_groups` needs a `gid` per group and `{name, uid}` per member. v2 numbered them by position in the list, from 1001 and 5001. Give everyone the number they already have.
- `slurm_partitions` is a list of open partitions, and `highmem` and `highcpu` are gone.
- A job without `--mem` gets 1 GB per CPU (`slurm_def_mem_per_cpu`) instead of the whole node.
- LDAP gets a CA that signs a new server certificate, and the clients check it. Run `openldap.yml` before `ldap-client.yml`.
- Prometheus and Grafana move from Docker to Podman. The role stops the Docker containers and keeps the data.
- Spack is 1.2. An existing Spack is left alone until you move its directory away, and packages built with 0.23 have to be built again.
- `time.yml` writes `/etc/chrony.conf` on every host with `ntp_servers`. Set your own servers there first if the hosts already use internal ones.
- Alerts are now mailed to `alert_email`, which is `report_recipient` unless you set it. `HighCpuLoad` is gone, since busy compute nodes are normal.
