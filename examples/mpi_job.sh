#!/bin/bash
#SBATCH --job-name=mpi
#SBATCH --output=%x_%j.out
#SBATCH --time=00:05:00
#SBATCH --ntasks=4
#SBATCH --mem-per-cpu=500M

module load mpi/openmpi-x86_64
mpirun hostname
