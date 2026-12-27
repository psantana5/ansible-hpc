# ansible-hpc

Ansible roles that set up a small Slurm cluster on Rocky Linux 9: controller, accounting database, compute and login nodes, shared storage, LDAP users and monitoring. I built it to learn how the parts of an HPC cluster fit together, on virtual machines in Proxmox.

It is a lab project. See [what has been tested](#what-has-been-tested) before you rely on any of it.

## Supported systems

**Rocky Linux 9 only.** Rocky Linux 8 is not supported: `site.yml` was tried there once, with ansible-core 2.16, and failed while creating the `slurm` group.

## What it sets up

`site.yml` runs these in order:

| Playbook | Result |
| --- | --- |
| `dns.yml` | BIND with forward and reverse zones made from the inventory |
| `nfs-server.yml` | `/home`, `/apps` and `/scratch` over NFSv4 |
| `openldap.yml`, `ldap-client.yml` | OpenLDAP with TLS, logins through SSSD |
| `autofs-client.yml` | Mounts `/home`, `/apps` and `/scratch` on compute and login nodes |
| `slurmdbd.yml` | MariaDB and slurmdbd |
| `slurmctld.yml` | Slurm controller, accounts and users |
| `compute.yml`, `login.yml` | slurmd on the compute nodes, client tools and compilers on the login node |
| `monitoring.yml` | node_exporter, a Slurm exporter, Prometheus and Grafana with dashboards |
| `reporting.yml` | Daily, weekly and monthly usage reports by email |

The rest of `playbooks/` is optional and you run it separately:

| Playbook | Result |
| --- | --- |
| `spack.yml` | Spack on the NFS server, mounted on the nodes |
| `backups.yml` | Nightly copies of `/home`, configuration, the Slurm database and LDAP |
| `hpl.yml` | Builds HPL and runs it on each compute node |
| `slurm-power-monitoring.yml` | Power per node and per job, measured with RAPL where the CPU has it |
| `proxmox-monitoring.yml` | Estimated power per virtual machine |
| `ear.yml` | Energy Aware Runtime |
| `hardware-drivers.yml` | NVIDIA and InfiniBand drivers |
| `foreman.yml` | Foreman, with Puppet agents on the other hosts |

## Usage

You need ansible-core 2.19 or later and root access over SSH on your hosts, which must run Rocky Linux 9.

```bash
git clone https://github.com/psantana5/ansible-hpc.git
cd ansible-hpc
ansible-galaxy collection install -r requirements.yml

cp inventory/group_vars/all/vault.yml.example inventory/group_vars/all/vault.yml
# set your own passwords in vault.yml, then:
ansible-vault encrypt inventory/group_vars/all/vault.yml
```

Put your hosts in `inventory/hosts` and go through `inventory/group_vars/all/main.yml`. Then:

```bash
ansible-playbook site.yml --ask-vault-pass
ansible-playbook playbooks/verify.yml --ask-vault-pass
```

`verify.yml` runs a job on every compute node, looks up an LDAP user and asks Prometheus if anything is down.

To run one part again, use its playbook or a tag: `ansible-playbook site.yml --tags compute`.

`examples/` has job scripts to try, and `scripts/simulate-users.sh` submits random jobs so that the reports and dashboards have data. If something breaks, see [docs/troubleshooting.md](docs/troubleshooting.md).

## What has been tested

CI checks syntax, lint and the Python scripts. It does not install anything.

In December 2026 these were run on five Rocky Linux 9 virtual machines:

- `site.yml` and `verify.yml`. A second run of `site.yml` changed nothing. LDAP users could log in with a password and run jobs on two nodes, with the real cgroup plugins and their home directory on NFS. SELinux was enforcing.
- `backups.yml`, including the rotation of `/home`. On three machines, `/home`, the configuration, LDAP and the Slurm database were deleted and [restored](docs/restore.md). Restoring to a new server was not tried.
- `hpl.yml` on one node, with a small problem size.
- `spack.yml`. One small package, `pigz`, was built on the NFS server and used in a Slurm job.
- `ear.yml`. It builds, and jobs end up in the EAR database. Virtual machines have no power meter, so every energy value was zero.
- `slurm-power-monitoring.yml` on one node, for the same reason with estimated values only.
- `hardware-drivers.yml` with `enable_infiniband`, on one node without an InfiniBand card. The DOCA modules load after a reboot, and `dnf update` rebuilds them for a new kernel.
- In December 2026, also in Rocky Linux 9.9 containers with systemd and ansible-core 2.19: `slurmdbd.yml`, `slurmctld.yml`, `compute.yml`, `monitoring.yml` and `slurm-power-monitoring.yml` on three containers, with a job running. slurm-exporter showed the allocated CPUs, and the job got its own power line with CPU power from RAPL. The third run changed nothing. The `spack`, `hpl` and `slurm_power_monitoring` roles were also run alone, without the inventory's variables.

Not tested:

- `foreman.yml` and `proxmox-monitoring.yml`
- `hardware-drivers.yml` with `enable_nvidia`, and InfiniBand traffic on real cards
- `ear.yml` and `slurm-power-monitoring.yml` on real hardware

## Good to know

- The names in the inventory become the hostnames of the Slurm nodes.
- `/home` on the nodes is mounted from the NFS server and hides what was there. That is why Ansible should connect as root.
- The Slurm nodes accept all traffic from `cluster_network`, because `srun` and MPI use random ports.
- Slurm comes from EPEL, which has 22.05 for Rocky Linux 9.
- MariaDB may use up to 1 GB of memory for its cache. On a small database server, set `mariadb_buffer_pool_size` lower. The tests used `128M`.
- DOCA-OFED replaces the kernel's RDMA core. Rocky's own RDMA modules for ConnectX-3 (`mlx4_ib`) and Broadcom (`bnxt_re`) do not load after that, so only set `enable_infiniband` on nodes with ConnectX-4 or newer.
- The first `spack load` of each user reads every package file over NFS. It took two minutes and about 1 GB of memory in the test, and later loads took four seconds. Programs also run by their full path, without `spack load`.
- `eacct` only works on the database host, because MariaDB listens on localhost. Set `EAR_ETC=/etc` first.
- LDAP uses a self-signed certificate that clients do not verify. Change `ldap_tls_reqcert` when you have a real one.
- LDAP users are created without a password. Set one with `ldappasswd`.
- `/scratch` and `/apps/spack` are exported with `no_root_squash`, so root on any node is root there.
- Prometheus and slurm-exporter have no login. Keep the cluster network closed to others.
- Run alone, the `hpl` role only builds HPL. Set `hpl_run_benchmark: true` to run it, as `playbooks/hpl.yml` does. A run uses every core and, by default, 80% of the memory (`hpl_memory_fraction`).
- `slurm_exporter` stops with an error if Slurm is not installed on the host. The exporter, node_exporter and the power collector are checked after they start, so a service that exits straight away fails the run.

## License

MIT
