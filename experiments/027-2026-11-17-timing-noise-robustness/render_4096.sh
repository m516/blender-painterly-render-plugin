#!/usr/bin/env bash
# Experiment 027, criterion (B): 4096-pass renders of the selected noise scale E (cost k), seeds 0 1 2 in parallel.
# Usage: render_4096.sh <E> where E is 4, 8, 16, 64 or uniform. Expect about 15 minutes.
set -eu
E=${1:?usage: render_4096.sh E}
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
ORACLE="${ORACLE:-$ROOT/.cache/oracle-build/src/app/smallpaint_oracle}"
mkdir -p "$(dirname "$0")/out" && cd "$(dirname "$0")/out"
for s in 0 1 2; do
  "$ORACLE" --scene gui --seed "$s" --passes 4096 --chain omp-dynamic:8 --dyn-cost k --dyn-noise "$E" \
    --out "p4096-n${E}-k-s${s}" > "p4096-n${E}-k-s${s}.log" 2>&1 &
done
wait
