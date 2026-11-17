#!/usr/bin/env bash
# Renders the oracle with omp-restart:T for each T (1024 passes, seed 0, other settings default). Usage: render_restart.sh T...
cd "$(dirname "$0")"
for T in "$@"; do
  "/scratch/code/little-puzzles/43-blender-smallpaint/blender-painterly-render-plugin/.cache/oracle-build/src/app/smallpaint_oracle" --scene gui --seed 0 --passes 1024 --chain omp-restart:$T --out out/restart$T > out/restart$T.log 2>&1 &
done
wait
