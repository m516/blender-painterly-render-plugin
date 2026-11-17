#!/usr/bin/env bash
# Experiment 026, 4096-pass render of the candidate selected at 1024 passes (omp-dynamic:8, cost k, --dyn-noise 4;
# the lowest interior rms^2 + top rms^2 among the eight noise candidates, see analyze.py). Seed 0, gui, 400 px.
# Oracle: .cache/oracle-build/src/app/smallpaint_oracle at commit 53a7f83. Expect about 15 minutes; run it in the
# background and wait for the notice.
cd "$(dirname "$0")/out" || exit 1
ORACLE="${ORACLE:-../../../.cache/oracle-build/src/app/smallpaint_oracle}"
"$ORACLE" --scene gui --seed 0 --passes 4096 --chain omp-dynamic:8 --dyn-cost k --dyn-noise 4 \
  --out p4096-n4-k > p4096-n4-k.log 2>&1
