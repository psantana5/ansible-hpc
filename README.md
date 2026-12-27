# ansible-hpc

Ansible roles that set up a small Slurm cluster on Rocky Linux 9: controller, accounting database, compute and login nodes, shared storage, LDAP users and monitoring. I built it to learn how the parts of an HPC cluster fit together, on virtual machines in Proxmox.

It is a lab project. See [what has been tested](#what-has-been-tested) before you rely on any of it. Only Rocky Linux 9 is supported.

## What it sets up

`site.yml` runs these in order:

| Playbook | Result |
| --- | --- |
| `time.yml` | chrony on every host, since munge needs the clocks to agree |
| `dns.yml` | BIND with zones made from the inventory |
| `nfs-server.yml`, `autofs-client.yml` | `/home`, `/apps` and `/scratch` over NFSv4, mounted on the nodes |
| `openldap.yml`, `ldap-client.yml` | OpenLDAP with its own CA, logins through SSSD |
| `slurmdbd.yml`, `slurmctld.yml` | Accounting database, and the controller with its partitions |
| `slurm-accounts.yml` | QOS, accounts, users and associations in the Slurm database |
| `compute.yml`, `login.yml` | slurmd with cgroup limits, and a login node with compilers |
| `monitoring.yml` | node_exporter, slurm-exporter, and Prometheus, Alertmanager and Grafana in Podman |
| `reporting.yml` | Usage reports by email |

Optional, run separately: `spack.yml`, `backups.yml`, `hpl.yml`, `slurm-power-monitoring.yml` (power per job from RAPL), `proxmox-monitoring.yml`, `ear.yml`, `hardware-drivers.yml` (NVIDIA, InfiniBand) and `foreman.yml`.

## Usage

You need ansible-core 2.19 and root over SSH on the hosts.

```bash
git clone https://github.com/psantana5/ansible-hpc.git
cd ansible-hpc
scripts/install-collections.sh
cp inventory/group_vars/all/vault.yml.example inventory/group_vars/all/vault.yml
# set your passwords in vault.yml, then:
ansible-vault encrypt inventory/group_vars/all/vault.yml
```

Put your hosts in `inventory/hosts`, go through `inventory/group_vars/all/main.yml`, and run:

```bash
ansible-playbook site.yml --ask-vault-pass
ansible-playbook playbooks/verify.yml --ask-vault-pass
```

`verify.yml` runs jobs on the compute nodes and checks that they are held to the memory and cores they asked for, that accounts can only use the partitions that allow them, that LDAP users resolve and that Prometheus reaches every exporter.

## Users, accounts and limits

They are in `inventory/group_vars/all/accounts.yml`, and `slurm-accounts.yml` applies them. Never change a `uid` or `gid`, and put times in quotes. See [docs/accounts.md](docs/accounts.md). To upgrade from `slurm_groups` or v2, see [docs/upgrading.md](docs/upgrading.md).

## Other settings

Any line in `slurm.conf`, `slurmdbd.conf` or `cgroup.conf` can be changed with `slurm_conf_options`, `slurmdbd_conf_options` and `slurm_cgroup_options`. The versions of node_exporter, slurm-exporter, Go, Prometheus and Grafana are pinned in the role defaults, and [Renovate](https://docs.renovatebot.com/) opens a pull request for each new release. Set a version to `latest` to follow new releases on every run instead.

Alerts are mailed to `alert_email` with the same SMTP settings as the usage reports: hosts, exporters or cluster services that stop, a disk over 90 %, a clock out of sync, an unreachable slurmctld, and Slurm nodes that are down or drained. Alertmanager only listens on 127.0.0.1. Use `ssh -L 9093:127.0.0.1:9093` to silence an alert.

`examples/` has job scripts. If something breaks, see [docs/troubleshooting.md](docs/troubleshooting.md).

## What has been tested

CI runs lint, the Python tests and `tests/containers/run.sh`. That script starts five Rocky Linux 9 containers, runs the LDAP, Slurm and monitoring playbooks and `verify.yml`, and checks that a second run changes nothing. What it covers for accounts is in [docs/accounts.md](docs/accounts.md#what-has-been-tested). It runs the same on your machine with Docker.

In December 2026 the earlier version also ran on five virtual machines: `site.yml` with SELinux enforcing and LDAP logins over NFS homes, restores from `backups.yml` (see [docs/restore.md](docs/restore.md)), `hpl.yml`, `spack.yml`, `ear.yml` and InfiniBand drivers on a node without a card.

Not tested: `foreman.yml`, `proxmox-monitoring.yml`, the NVIDIA drivers, InfiniBand traffic, energy values on real hardware, `ear.yml` since its password moved to stdin, and ARM.

## Good to know

- The inventory names become the hostnames of the Slurm nodes.
- `/home` on the nodes is mounted over NFS and hides what was there, so Ansible should connect as root.
- Slurm comes from EPEL, which has 22.05. SchedMD no longer fixes security bugs in it.
- `slurmctld.yml` reads the hardware of each compute node. To run it while a node is down, set `slurm_sockets`, `slurm_cores_per_socket`, `slurm_threads_per_core` and `slurm_real_memory` for that node.
- The Slurm nodes accept all traffic from `cluster_network`, because `srun` and MPI use random ports.
- The exporters only accept connections from `cluster_network`. Prometheus and Grafana are open to all, and Prometheus has no login.
- `/scratch` and `/apps/spack` are exported with `no_root_squash`.
- LDAP users have no password until you set one with `ldappasswd`.
- The backups do not copy the LDAP CA key. On a new server, `openldap.yml` makes a new CA and `ldap-client.yml` hands it out.
- MariaDB may use 1 GB for its cache. Lower `mariadb_buffer_pool_size` on a small server.
- DOCA-OFED stops ConnectX-3 and Broadcom RDMA from working, so only set `enable_infiniband` on ConnectX-4 or newer.
- The first `spack load` of each user took two minutes and 1 GB of memory over NFS in the test. Later loads took four seconds.
- `eacct` only works on the database host, with `EAR_ETC=/etc`.

## License

MIT
