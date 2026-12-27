# Troubleshooting

Start with `ansible-playbook playbooks/verify.yml`. It stops at the first thing that is broken.

## Slurm

**Nodes are down or drained.** `sinfo -R` gives the reason. When it is fixed:

```bash
scontrol update nodename=nodo01 state=resume
```

If the reason is `Low RealMemory` or `Low socket*core*thread count`, the node no longer has the hardware that is written in `slurm.conf`. Run `slurmd -C` on the node to see what it has now, then run `playbooks/slurmctld.yml` and `playbooks/compute.yml` again.

**A daemon does not start.** Run it in the foreground:

```bash
slurmctld -D -vvv    # controller
slurmd -D -vvv       # compute node
slurmdbd -D -vvv     # database node
```

**`Invalid credential` or `Munge decode failed`.** The nodes have different munge keys or their clocks differ. Test from the controller:

```bash
munge -n | ssh nodo01 unmunge
```

**Jobs stay pending.** The last column of `squeue` has the reason, and `scontrol show job <id>` has the details.

**`slurm-accounts.yml` fails after moving a user to another account.** Slurm does not remove a user from an account while they have a running job there. The error names the user and the job. The other changes are made, and the user is in both accounts until you run `slurm-accounts.yml` again after the job has ended.

**A job waits with `QOSMaxWallDurationPerJobLimit` or another QOS reason.** It asks for more than its QOS allows. Give the QOS the `DenyOnLimit` flag to refuse such jobs when they are submitted.

**Jobs are missing from `sacct`.** Check that slurmdbd runs and that the cluster is registered with `sacctmgr show cluster`. Start slurmdbd before slurmctld.

## LDAP

**`getent passwd <user>` returns nothing.** Go from the server outwards:

```bash
ldapsearch -x -H ldap://localhost -b dc=hpc,dc=example uid=<user>          # on the LDAP server
ldapsearch -x -ZZ -H ldap://ldap01.hpc.example -b dc=hpc,dc=example uid=<user>   # on a client
sss_cache -E && systemctl restart sssd
```

If the first works and the second fails, look at DNS and the firewall, and check the certificate against the CA:

```bash
echo | openssl s_client -starttls ldap -connect ldap01.hpc.example:389 -CAfile /etc/openldap/certs/ldap-ca.crt | grep 'Verify return'
```

**The user exists but cannot log in.** New users have no password. Set one on the LDAP server:

```bash
ldappasswd -x -ZZ -H ldap://ldap01.hpc.example -D cn=admin,dc=hpc,dc=example -W -S uid=<user>,ou=People,dc=hpc,dc=example
```

## NFS

**A mount hangs or fails.** On the client, `showmount -e` does not work because the server only speaks NFSv4. Try the mount by hand instead:

```bash
mount -v -t nfs4 <nfs server>:/scratch /mnt
```

On the server, `exportfs -v` shows what is shared and with whom.

**`/apps` or `/home` looks empty.** autofs mounts a directory first when you enter it, so `ls /apps` can be empty while `ls /apps/software` works.

## Monitoring

**A dashboard is empty.** Open `http://<monitoring host>:9090/targets`. If a target is down, test the exporter from the monitoring host. The exporters only answer hosts in `cluster_network`.

```bash
curl http://<node>:9100/metrics | head          # node_exporter
curl http://<controller>:9092/metrics | head    # slurm-exporter
```

Prometheus and Grafana run as the systemd services `prometheus` and `grafana`. Their logs are in `journalctl -u prometheus` and `journalctl -u grafana`.
