#!/bin/bash
# Submit one SLURM array task per line of a commands file, and print the job ID.
#
#   bash submit.sh <commands file> <job name> <max tasks running> [sbatch options...]
#
# The sbatch options (e.g. --cpus-per-task, --mem, --time, --dependency) override the defaults in
# send_array.sh. Run from this folder: the commands use paths relative to it.
#
#   J1=$(bash submit.sh commands_proteins.txt busco_prot 16 --cpus-per-task=2 --mem=12G --time=1:00:00)
#   bash submit.sh commands_busco.txt busco_run 32 --cpus-per-task=8 --mem=32G --time=2:00:00 --dependency=afterany:$J1

set -euo pipefail

COMMANDS=$1
NAME=$2
MAX_RUNNING=$3
shift 3

NUM_LINES=$(wc -l < "$COMMANDS")
if [ "$NUM_LINES" -eq 0 ]; then
    echo "$COMMANDS is empty: nothing to submit" >&2
    exit 1
fi
sbatch --parsable --array=0-$((NUM_LINES - 1))%"$MAX_RUNNING" -J "$NAME" "$@" send_array.sh "$COMMANDS"
