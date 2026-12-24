# Troubleshooting

`ansible-playbook playbooks/verify.yml` checks the whole cluster and stops at the first thing that is broken.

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

**Jobs are missing from `sacct`.** Check that slurmdbd runs and that the cluster is registered with `sacctmgr show cluster`. Start slurmdbd before slurmctld.

## LDAP

**`getent passwd <user>` returns nothing.** Go from the server outwards:

```bash
ldapsearch -x -H ldap://localhost -b dc=hpc,dc=example uid=psantana   # on the LDAP server
ldapsearch -x -ZZ -H ldap://ldap01.hpc.example -b dc=hpc,dc=example uid=psantana   # on a client
sss_cache -E && systemctl restart sssd
```

If the first works and the second fails, look at DNS, the firewall and the certificate.

**The user exists but cannot log in.** New users have no password. Set one on the LDAP server:

```bash
ldappasswd -x -ZZ -H ldap://ldap01.hpc.example -D cn=admin,dc=hpc,dc=example -W -S uid=psantana,ou=People,dc=hpc,dc=example
```

## NFS

**A mount hangs or fails.** On the client, `showmount -e` does not work because the server only speaks NFSv4. Try the mount by hand instead:

```bash
mount -v -t nfs4 192.168.1.142:/scratch /mnt
```

On the server, `exportfs -v` shows what is shared and with whom.

**`/apps` or `/home` looks empty.** autofs mounts a directory first when you enter it, so `ls /apps` can be empty while `ls /apps/software` works.

## Monitoring

**A dashboard is empty.** Open `http://<monitoring host>:9090/targets`. If the target is down, test the exporter from the monitoring host:

```bash
curl http://192.168.1.140:9100/metrics | head    # node_exporter
curl http://192.168.1.137:9092/metrics | head    # slurm-exporter
```

The containers log to `docker logs prometheus` and `docker logs grafana`.
