#!/usr/bin/env bash
# Experiment 027, criterion (A): 1024-pass grid. E in 4 8 16 64 uniform, cost k, seeds 0 1 2 (15 runs), at most 8 at once.
# Oracle: .cache/oracle-build (make.sh oracle at commit b69c50b). Outputs go to out/ (git-ignored).
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export ORACLE="${ORACLE:-$ROOT/.cache/oracle-build/src/app/smallpaint_oracle}"
mkdir -p "$(dirname "$0")/out" && cd "$(dirname "$0")/out" || exit 1

run_one() {
  local E=$1 s=$2 P=$3
  "$ORACLE" --scene gui --seed "$s" --passes "$P" --chain omp-dynamic:8 --dyn-cost k --dyn-noise "$E" \
    --out "p${P}-n${E}-k-s${s}" > "p${P}-n${E}-k-s${s}.log" 2>&1
}
export -f run_one

for s in 0 1 2; do
  for E in 4 8 16 64 uniform; do
    echo "$E $s 1024"
  done
done | xargs -P 8 -L 1 bash -c 'run_one "$0" "$1" "$2"'
wait
