# ansible-hpc

Ansible roles that set up a small Slurm cluster on Rocky Linux: controller, accounting database, compute and login nodes, shared storage, LDAP users and monitoring. I built it to learn how the parts of an HPC cluster fit together, on virtual machines in Proxmox.

It is a lab project. See [what has been tested](#what-has-been-tested) before you rely on any of it.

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
| `slurm-web.yml` | The Slurm-web interface |
| `hardware-drivers.yml` | NVIDIA and InfiniBand drivers |
| `foreman.yml` | Foreman, with Puppet agents on the other hosts |

## Usage

You need Ansible 2.15 or later and root access over SSH on hosts with Rocky Linux 8 or 9.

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

In December 2026 these playbooks were run on Rocky Linux 9 containers: `dns.yml`, `openldap.yml`, `ldap-client.yml`, `slurmdbd.yml`, `slurmctld.yml`, `compute.yml`, `login.yml`, `reporting.yml`, `slurm-power-monitoring.yml` and the exporters in `monitoring.yml`. LDAP users could run jobs on two nodes. The cgroup plugins were replaced in that test, because they do not work in a container.

Not tested since the last rewrite:

- NFS and autofs, and the home directories that `ldap-client.yml` creates on the NFS server
- the Prometheus and Grafana containers
- `backups.yml` as a playbook (the script worked for the database and LDAP, but not tried for `/home`)
- `hpl.yml` and `spack.yml`
- `ear.yml`, which has only been compared with the EAR 7.5.3 source
- `foreman.yml`, `hardware-drivers.yml`, `proxmox-monitoring.yml` and `slurm-web.yml`
- Rocky Linux 8

## Good to know

- The names in the inventory become the hostnames of the Slurm nodes.
- `/home` on the nodes is mounted from the NFS server and hides what was there. That is why Ansible should connect as root.
- The Slurm nodes accept all traffic from `cluster_network`, because `srun` and MPI use random ports.
- Slurm comes from EPEL, so the version depends on the Rocky release.
- LDAP uses a self-signed certificate that clients do not verify. Change `ldap_tls_reqcert` when you have a real one.
- LDAP users are created without a password. Set one with `ldappasswd`.
- `/scratch` and `/apps/spack` are exported with `no_root_squash`, so root on any node is root there.
- Prometheus and slurm-exporter have no login. Keep the cluster network closed to others.

## License

MIT
