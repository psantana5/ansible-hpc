#!/bin/bash
# Submit small random jobs as the users in Slurm's accounting database, so that
# there is something to look at in the reports and dashboards.
# Run as root on a node with the Slurm client tools.
#
# Usage: simulate-users.sh [users] [jobs per user]
set -euo pipefail

num_users=${1:-5}
jobs_per_user=${2:-3}

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this as root, it submits jobs as other users." >&2
    exit 1
fi

mapfile -t users < <(sacctmgr -nP show user format=user | grep -vx root | shuf -n "$num_users")
mapfile -t partitions < <(sinfo -h -o '%R %a' | awk '$2 == "up" {print $1}' | sort -u)

if [ "${#users[@]}" -eq 0 ] || [ "${#partitions[@]}" -eq 0 ]; then
    echo "No Slurm users or no partition that is up." >&2
    exit 1
fi

failed=0
for user in "${users[@]}"; do
    for ((i = 1; i <= jobs_per_user; i++)); do
        partition=${partitions[RANDOM % ${#partitions[@]}]}
        cpus=$((RANDOM % 4 + 1))
        run_seconds=$((RANDOM % 300 + 30))
        # Half of the jobs keep their CPUs busy, the rest only sleep.
        if ((RANDOM % 2)); then
            work="for c in \$(seq $cpus); do timeout $run_seconds sh -c 'while :; do :; done' & done; wait"
        else
            work="sleep $run_seconds"
        fi
        if ! runuser -u "$user" -- sbatch --chdir=/tmp --output=/dev/null \
            --job-name="sim_$i" --partition="$partition" --cpus-per-task="$cpus" \
            --mem-per-cpu="$((RANDOM % 900 + 100))M" --time=10 --wrap="$work"; then
            echo "sbatch failed for $user in $partition" >&2
            failed=$((failed + 1))
        fi
    done
done

[ "$failed" -eq 0 ]
