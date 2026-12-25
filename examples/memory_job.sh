#!/bin/bash
#SBATCH --job-name=memory
#SBATCH --output=%x_%j.out
#SBATCH --time=00:05:00
#SBATCH --mem=3G
#SBATCH --partition=highmem

# Allocate 2 GiB and hold it for a minute.
python3 -c 'import time; data = bytearray(b"x") * (2 << 30); time.sleep(60)'
sacct -j "$SLURM_JOB_ID" --format=JobID,ReqMem,MaxRSS
