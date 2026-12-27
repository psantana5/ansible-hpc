# Restoring a backup

`playbooks/backups.yml` writes one directory per host and day to `/export/backup`. These steps put the data back on servers that are still installed. On a new server, run `site.yml` and `backups.yml` first.

The backups are on the NFS server, the same machine as `/home`. They help when someone deletes a file or an upgrade goes wrong, but if that machine breaks, `/home` and the backups go together. For anything but a lab, also copy `/export/backup` to another machine.

On the host you restore, set its name in the inventory and the day you want. The name can differ from the hostname.

```bash
B=/export/backup/<name in the inventory>/2026-12-25
```

## /home, on the NFS server

This overwrites files that have changed since the backup. It leaves newer files that are not in the backup.

```bash
rsync -aHAX $B/home/ /home/
```

For one user, use `$B/home/<user>/` and `/home/<user>/`.

## Configuration

```bash
rsync -a $B/etc/ /etc/
restorecon -RF /etc/slurm /etc/munge /etc/openldap /etc/ssh
```

Leave out the directories that the host does not have. Restart the services afterwards.

## LDAP

This replaces the whole directory. Restore `/etc/openldap` first if it is gone.

```bash
systemctl stop slapd
rm -rf /var/lib/ldap/*
zcat $B/ldap-data.ldif.gz | slapadd -n 1
chown -R ldap:ldap /var/lib/ldap
restorecon -R /var/lib/ldap
systemctl start slapd
```

## Slurm database

This replaces all accounts and the job history. Stop `slurmctld` on the controller first.

```bash
systemctl stop slurmdbd
mysql -e 'DROP DATABASE IF EXISTS slurm_acct_db; CREATE DATABASE slurm_acct_db'
zcat $B/slurm_acct_db.sql.gz | mysql slurm_acct_db
systemctl start slurmdbd
```

Then start `slurmctld` again.

## What is not in the backup

- Pending and running jobs, which Slurm keeps in `/var/spool/slurm/ctld`
- `/scratch` and `/apps`
- The EAR database, Prometheus data and Grafana
- The LDAP CA key. `openldap.yml` makes a new CA, and `ldap-client.yml` gives it to the clients.
