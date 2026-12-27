#!/bin/bash
# Runs the playbooks on five Rocky Linux 9 containers with the accounts in
# accounts.yml, then verify.yml. Then checks that a second run and a run in
# check mode change nothing, and changes the accounts to accounts-changed.yml.
#
# Needs Docker, ansible-core 2.19, the collections in requirements.yml and
# community.docker. The ansible 12 package from pip has all but ansible.mysql.
#
# Usage: tests/containers/run.sh
#   KEEP=1     leave the containers running afterwards
#   LOG_DIR=x  keep the logs in x
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
work=$(mktemp -d)
logs=${LOG_DIR:-$work/logs}
mkdir -p "$logs" "$work/group_vars/all"

network=ahpc-ci
subnet=172.30.98
image=ahpc-ci-rocky9
nodes="slurmdb01:10 slurm01:11 nodo01:12 ldap01:13 mon01:14"
playbooks="time openldap ldap-client slurmdbd slurmctld slurm-accounts compute monitoring slurm-power-monitoring"

cleanup() {
    if [ "${KEEP:-0}" != 1 ]; then
        for n in $nodes; do docker rm -f "ahpc-ci-${n%%:*}" >/dev/null 2>&1 || true; done
        docker network rm "$network" >/dev/null 2>&1 || true
        rm -rf "$work"
    else
        echo "The containers are still running. Inventory: $work/hosts.yml" >&2
    fi
}
trap cleanup EXIT

fail() {
    echo "FAILED: $*" >&2
    exit 1
}

echo "== Starting the containers"
docker build -q -t "$image" "$here" >/dev/null
docker network inspect "$network" >/dev/null 2>&1 ||
    docker network create --subnet "$subnet.0/24" "$network" >/dev/null
for n in $nodes; do
    name=${n%%:*}
    docker rm -f "ahpc-ci-$name" >/dev/null 2>&1 || true
    docker run -d --name "ahpc-ci-$name" --hostname "$name" \
        --network "$network" --ip "$subnet.${n##*:}" \
        --privileged --cgroupns=private --tmpfs /run --tmpfs /run/lock \
        "$image" >/dev/null
done
for n in $nodes; do
    name=ahpc-ci-${n%%:*}
    for _ in $(seq 60); do
        state=$(docker exec "$name" systemctl is-system-running 2>/dev/null || true)
        [ "$state" = running ] || [ "$state" = degraded ] && break
        sleep 1
    done
    # Docker mounts /etc/hosts, so the roles could not write to it.
    docker exec "$name" sh -c 'cp /etc/hosts /root/hosts && umount /etc/hosts && cp /root/hosts /etc/hosts'
done

echo "== Writing the inventory"
cp "$here/hosts.yml" "$work/hosts.yml"
sed "s|^cluster_network:.*|cluster_network: \"$subnet.0/24\"|" \
    "$repo/inventory/group_vars/all/main.yml" > "$work/group_vars/all/main.yml"
cp "$repo/inventory/group_vars/all/accounts.yml" "$work/group_vars/all/accounts.yml"
password() { openssl rand -hex 16; }
cat > "$work/group_vars/all/vault.yml" <<EOF
---
vault_ldap_root_password: "$(password)"
vault_slurmdbd_db_password: "$(password)"
vault_mysql_root_password: "$(password)"
vault_grafana_admin_password: "$(password)"
vault_smtp_password: "$(password)"
vault_ear_db_password: "$(password)"
# Small, so that five containers fit on a CI runner.
mariadb_buffer_pool_size: 128M
EOF
# Alerts go to a mail server on slurm01, which prints what it gets. The file
# name sorts after main.yml, so it wins.
cat > "$work/group_vars/all/test-mail.yml" <<EOF
---
smtp_server: "$subnet.11"
smtp_port: 2525
smtp_use_tls: false
smtp_username: ""
EOF
docker exec -d ahpc-ci-slurm01 sh -c 'python3 -u -W ignore -m smtpd -n -c DebuggingServer 0.0.0.0:2525 >/root/mail.log 2>&1'
cat > "$work/ansible.cfg" <<EOF
[defaults]
inventory = $work/hosts.yml
roles_path = $repo/roles
callback_result_format = yaml
EOF
export ANSIBLE_CONFIG=$work/ansible.cfg

# Runs a playbook, and prints the end of its log if it fails.
play() {
    local log=$logs/$1.log
    shift
    # Later --extra-vars win, so accounts-changed.yml replaces accounts.yml.
    if ! ansible-playbook --extra-vars "@$here/accounts.yml" "$@" >"$log" 2>&1; then
        tail -60 "$log" >&2
        fail "$(basename "$log" .log)"
    fi
}

on_ctl() { docker exec ahpc-ci-slurm01 "$@"; }
as_user() {
    local user=$1
    shift
    on_ctl runuser -u "$user" -- sbatch --test-only --chdir=/tmp "$@" --wrap true
}
# Everything sacctmgr knows about QOS, accounts and users.
dump() {
    on_ctl sacctmgr -nP show qos format=name,priority,maxwall,maxtrespu,maxjobspu,flags
    on_ctl sacctmgr -nP show assoc format=account,user,parentname,fairshare,grptres,qos,defaultqos
    on_ctl sacctmgr -nP show user format=user,defaultaccount,adminlevel
    on_ctl sacctmgr -nP show account withcoord format=account,descr,coordinators
}
qos_field() { on_ctl sacctmgr -nP show qos "$1" format="$2"; }

echo "== First run"
for p in $playbooks; do
    echo "   $p"
    play "$p" "$repo/playbooks/$p.yml"
done

echo "== Checks"
play verify "$repo/playbooks/verify.yml" --skip-tags nfs
as_user carol -A physics -p physics >/dev/null 2>&1 || fail "carol cannot use physics"
as_user carol -p chemistry >/dev/null 2>&1 || fail "carol cannot use chemistry with her default account"
[ "$(on_ctl sacctmgr -nP show user carol format=defaultaccount)" = chemistry ] ||
    fail "the default account of carol is not chemistry"
# A job longer than max_wall of long is refused when it is submitted, because
# of DenyOnLimit. Without it, the job would wait forever. batch has no
# max_time, so the partition is not what refuses it.
if out=$(on_ctl runuser -u alice -- sbatch --chdir=/tmp -p batch -q long -t 8-0 --wrap true 2>&1); then
    on_ctl scancel -u alice
    fail "a job over max_wall of long was accepted: $out"
fi
grep -qi "QOSMaxWallDurationPerJobLimit\|time limit" <<<"$out" ||
    fail "a job over max_wall was refused for another reason: $out"

on_mon() { docker exec ahpc-ci-mon01 "$@"; }
prom() { on_mon curl -sf "http://127.0.0.1:9090/api/v1/$1"; }
grep -q '"activeAlertmanagers":\[{' <<<"$(prom alertmanagers)" || fail "Prometheus does not know Alertmanager"
# Each rule has been evaluated once within a minute. A wrong expression shows
# up as health err.
for _ in $(seq 12); do
    rules=$(prom rules)
    grep -q '"health":"unknown"' <<<"$rules" || break
    sleep 5
done
grep -q '"name":"SlurmNodesUnavailable"' <<<"$rules" || fail "the alert rules are not loaded"
if grep -q '"health":"err"' <<<"$rules"; then fail "an alert rule does not work: $rules"; fi
on_mon curl -sf -XPOST -H 'Content-Type: application/json' http://127.0.0.1:9093/api/v2/alerts \
    -d '[{"labels":{"alertname":"ContainerTest","severity":"warning"}}]' >/dev/null
for _ in $(seq 24); do
    grep -q ContainerTest <<<"$(on_ctl cat /root/mail.log)" && break
    sleep 5
done
grep -q ContainerTest <<<"$(on_ctl cat /root/mail.log)" || fail "Alertmanager did not mail the test alert"
[ "$(docker exec ahpc-ci-nodo01 systemctl is-active chronyd)" = active ] || fail "chronyd is not running"
grep -q '^node_systemd_unit_state{name="slurmd.service",state="active"' <<<"$(docker exec ahpc-ci-nodo01 curl -s localhost:9100/metrics)" ||
    fail "node_exporter does not export the state of slurmd"

echo "== Second run, which should change nothing"
changed=0
for p in $playbooks; do
    play "$p-again" "$repo/playbooks/$p.yml"
    if grep -E 'changed=[1-9]' "$logs/$p-again.log" >/dev/null; then
        echo "   $p changed:" >&2
        grep -B3 '^changed:' "$logs/$p-again.log" | grep '^TASK' >&2 || true
        changed=1
    fi
done
[ "$(on_ctl sacctmgr -nP show user carol format=defaultaccount)" = chemistry ] ||
    fail "the second run changed the default account of carol"
[ "$changed" = 0 ] || fail "the second run changed something"

echo "== Check mode with the changed accounts, which should change nothing"
# An account made by hand, which must survive while prune is off.
on_ctl sacctmgr -i add account extra >/dev/null
on_ctl sacctmgr -i add user alice account=extra >/dev/null
before=$(dump)
play accounts-check "$repo/playbooks/slurm-accounts.yml" --extra-vars "@$here/accounts-changed.yml" --check --diff
grep -q 'changed=1' "$logs/accounts-check.log" || fail "check mode did not report the changes"
grep -q 'delete user where name=alice account=physics' "$logs/accounts-check.log" ||
    fail "check mode did not show the move of alice"
[ "$before" = "$(dump)" ] || fail "check mode changed the database"

echo "== Moving alice to chemistry and changing the QOS"
for p in openldap slurm-accounts; do
    play "$p-change" "$repo/playbooks/$p.yml" --extra-vars "@$here/accounts-changed.yml"
done
grep -q 'extra' "$logs/slurm-accounts-change.log" || fail "the hand-made account was not reported"
docker exec ahpc-ci-nodo01 sss_cache -E
group=$(docker exec ahpc-ci-nodo01 id -gn alice)
[ "$group" = chemistry ] || fail "the primary group of alice is $group"
as_user alice -p chemistry >/dev/null 2>&1 || fail "alice cannot use chemistry"
if as_user alice -p physics >/dev/null 2>&1; then fail "alice can still use physics"; fi
grep -qx extra <<<"$(on_ctl sacctmgr -nP show assoc user=alice format=account)" ||
    fail "the change removed the account alice got by hand"
grep -qx extra <<<"$(on_ctl sacctmgr -nP show account format=account)" ||
    fail "the hand-made account extra was removed"
[ "$(qos_field normal maxtrespu)" = cpu=32 ] || fail "max_tres_per_user of normal is $(qos_field normal maxtrespu)"
[ -z "$(qos_field long maxjobspu)" ] || fail "max_jobs_per_user of long was not cleared"
[ "$(on_ctl sacctmgr -nP show account physics withcoord format=coordinators)" = bob ] ||
    fail "bob is not the only coordinator of physics"
play accounts-change-again "$repo/playbooks/slurm-accounts.yml" --extra-vars "@$here/accounts-changed.yml"
grep -E 'changed=[1-9]' "$logs/accounts-change-again.log" >/dev/null && fail "the change was not complete in one run"

echo "== Prune"
# A QOS made by hand. With prune, it goes, and so do the account extra and
# alice in it. root and normal stay.
on_ctl sacctmgr -i add qos old >/dev/null
prune=(--extra-vars "@$here/accounts-changed.yml" --extra-vars '{"slurm_accounts_prune": true}')
play accounts-prune-check "$repo/playbooks/slurm-accounts.yml" "${prune[@]}" --check --diff
grep -q 'delete account where name=extra' "$logs/accounts-prune-check.log" || fail "check mode did not show the prune"
grep -qx extra <<<"$(on_ctl sacctmgr -nP show account format=account)" || fail "prune in check mode removed extra"
play accounts-prune "$repo/playbooks/slurm-accounts.yml" "${prune[@]}"
accounts=$(on_ctl sacctmgr -nP show account format=account)
qos=$(on_ctl sacctmgr -nP show qos format=name)
grep -qx extra <<<"$accounts" && fail "prune left the account extra"
grep -qx old <<<"$qos" && fail "prune left the QOS old"
grep -qx extra <<<"$(on_ctl sacctmgr -nP show assoc user=alice format=account)" && fail "prune left alice in extra"
for a in root physics chemistry; do grep -qx "$a" <<<"$accounts" || fail "prune removed the account $a"; done
for q in normal long debug; do grep -qx "$q" <<<"$qos" || fail "prune removed the QOS $q"; done
[ -n "$(on_ctl sacctmgr -nP show assoc account=root user=root format=user)" ] || fail "prune removed root from root"
play accounts-prune-again "$repo/playbooks/slurm-accounts.yml" "${prune[@]}"
grep -E 'changed=[1-9]' "$logs/accounts-prune-again.log" >/dev/null && fail "a second prune changed something"

echo "== All passed"
