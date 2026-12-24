#!/bin/bash
# Run these one at a time from the login node.

srun --time=1 hostname
srun --time=1 --ntasks=2 hostname
srun --time=1 --partition=highmem free -h

# A shell on a compute node:
# srun --time=30 --pty bash
