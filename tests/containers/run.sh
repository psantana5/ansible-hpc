#!/bin/bash
# Runs the playbooks on five Rocky Linux 9 containers with the test users in
# users.yml, then verify.yml, and then checks that a second run changes nothing.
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
playbooks="openldap ldap-client slurmdbd slurmctld compute monitoring slurm-power-monitoring"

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
    # Later --extra-vars win, so users-moved.yml replaces users.yml.
    if ! ansible-playbook --extra-vars "@$here/users.yml" "$@" >"$log" 2>&1; then
        tail -60 "$log" >&2
        fail "$(basename "$log" .log)"
    fi
}

echo "== First run"
for p in $playbooks; do
    echo "   $p"
    play "$p" "$repo/playbooks/$p.yml"
done

echo "== Checks"
play verify "$repo/playbooks/verify.yml" --skip-tags nfs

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
[ "$changed" = 0 ] || fail "the second run changed something"

echo "== Moving alice from physics to chemistry"
# An account made by hand, which the move must leave alone.
docker exec ahpc-ci-slurm01 sacctmgr -i add account extra >/dev/null
docker exec ahpc-ci-slurm01 sacctmgr -i add user alice Account=extra >/dev/null
for p in openldap slurmctld; do
    play "$p-move" "$repo/playbooks/$p.yml" --extra-vars "@$here/users-moved.yml"
done
docker exec ahpc-ci-nodo01 sss_cache -E
group=$(docker exec ahpc-ci-nodo01 id -gn alice)
[ "$group" = chemistry ] || fail "the primary group of alice is $group"
as_alice() { docker exec ahpc-ci-slurm01 runuser -u alice -- sbatch --test-only --chdir=/tmp "$@" --wrap true; }
as_alice -p chemistry >/dev/null 2>&1 || fail "alice cannot use chemistry"
if as_alice -p physics >/dev/null 2>&1; then fail "alice can still use physics"; fi
grep -qx extra <<<"$(docker exec ahpc-ci-slurm01 sacctmgr -nP show assoc user=alice format=account)" ||
    fail "the move removed the account alice got by hand"

echo "== All passed"
