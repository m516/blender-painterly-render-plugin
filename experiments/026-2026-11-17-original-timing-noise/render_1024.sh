#!/usr/bin/env bash
# Experiment 026, 1024-pass selection renders (seed 0, gui scene, 400 px, other knobs default).
# Oracle: .cache/oracle-build/src/app/smallpaint_oracle at commit 53a7f83 (the 025 chain plus --dyn-noise; the default
# output is byte-identical to 025's). The image chain at 1024 passes comes from the experiment session's scratch folder.
# Ten runs in parallel took about 4 minutes on this 32-core host.
cd "$(dirname "$0")/out" || exit 1
ORACLE="${ORACLE:-../../../.cache/oracle-build/src/app/smallpaint_oracle}"
for E in 0.25 1 4 uniform; do
  "$ORACLE" --scene gui --seed 0 --passes 1024 --chain omp-dynamic:8 --dyn-cost vertices --dyn-noise $E \
    --out p1024-n$E-vertices > p1024-n$E-vertices.log 2>&1 &
  "$ORACLE" --scene gui --seed 0 --passes 1024 --chain omp-dynamic:8 --dyn-cost k --dyn-noise $E \
    --out p1024-n$E-k > p1024-n$E-k.log 2>&1 &
done
# Reference points: 025's omp-dynamic:8 with E = 0 (vertices), and omp-restart:8, regenerated with the new binary.
"$ORACLE" --scene gui --seed 0 --passes 1024 --chain omp-dynamic:8 --dyn-cost vertices --out p1024-n0-vertices > p1024-n0-vertices.log 2>&1 &
"$ORACLE" --scene gui --seed 0 --passes 1024 --chain omp-restart:8 --threads 8 --out r8-1024 > r8-1024.log 2>&1 &
wait
