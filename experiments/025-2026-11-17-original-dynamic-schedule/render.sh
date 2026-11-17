#!/usr/bin/env bash
# Experiment 025 renders (seed 0, gui scene, other knobs default). Oracle: build/dev/src/app/smallpaint_oracle at commit 7bd16ab.
# The image chain at 1024 and 4096 passes comes from the experiment session's scratch folder (orig-vs/oracle1024, oracle4096).
# The 1024-pass dynamic runs took about 270 s each (six in parallel); the 4096-pass run took 890 s.
cd "$(dirname "$0")/out" || exit 1
ORACLE="${ORACLE:-../../../build/dev/src/app/smallpaint_oracle}"
for T in 6 8 12; do for C in vertices k; do
  "$ORACLE" --scene gui --seed 0 --passes 1024 --chain omp-dynamic:$T --dyn-cost $C --out p1024-dyn$T-$C > p1024-dyn$T-$C.log 2>&1 &
done; done
"$ORACLE" --scene gui --seed 0 --passes 1024 --chain omp-restart:8 --threads 8 --out r8-1024 > r8-1024.log 2>&1
"$ORACLE" --scene gui --seed 0 --passes 4096 --chain omp-restart:8 --threads 8 --out r8-4096 > r8-4096.log 2>&1
wait
"$ORACLE" --scene gui --seed 0 --passes 4096 --chain omp-dynamic:8 --dyn-cost vertices --out p4096-dyn8-vertices > p4096-dyn8-vertices.log 2>&1
cd .. && python3 -I analyze.py "omp-dynamic:8 vertices"
