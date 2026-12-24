#!/bin/bash
#SBATCH --job-name=array
#SBATCH --output=%x_%A_%a.out
#SBATCH --time=00:05:00
#SBATCH --mem=100M
#SBATCH --array=1-5

echo "Task $SLURM_ARRAY_TASK_ID on $(hostname)"
sleep $((SLURM_ARRAY_TASK_ID * 10))
