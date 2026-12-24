#!/bin/bash
#SBATCH --job-name=cpu
#SBATCH --output=%x_%j.out
#SBATCH --time=00:05:00
#SBATCH --cpus-per-task=4
#SBATCH --mem=1G
#SBATCH --partition=highcpu

# Keep every allocated CPU busy for two minutes.
for _ in $(seq "$SLURM_CPUS_PER_TASK"); do
    timeout 120 sh -c 'while :; do :; done' &
done
wait
