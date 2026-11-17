# Experiment 027: is the timing-noise model of experiment 026 robust across seeds and noise scales? (EXP-027)

Status: final (2026-11-17). Criteria fixed before any run of this experiment; renders run by the coordinator (see Method); adopted with E* = 4. Paths are relative to this
worktree's root unless they start with `/`. The oracle renders are in `out/` (git-ignored): `render_1024.sh` and
`render_4096.sh` make them, and `analyze.py` writes `results.json` and `robustness.png`.

## Background

Experiment 026 (`experiments/026-2026-11-17-original-timing-noise`) proposed `--chain omp-dynamic:8 --dyn-cost k
--dyn-noise 4`: 8 threads, per-pass K restarts, and a dynamic row hand-off whose row costs carry timing noise. Against
`tests/data/reference/smallpaint_painterly.ppm` (400 px) it gave the per-region floors (rms^2 = a/P + b, P = 1024 and
4096 passes) interior b 1.226 and top b 10.398, against the image chain's 1.471 and 47.974 and omp-restart:8's 3.000
and 17.220. Those numbers come from one seed (seed 0), and the noise scale E = 4 was the largest value of a four-value
grid, selected on the same 1024-pass image that the 4096-pass floor uses. 026 said the optimum of E lies between 4 and
the uniform assignment, and that the result is not yet robust. This experiment tests that before the model is put into
the engine core.

## Hypothesis

- **H1 (optimum).** The noise scale that minimises the interior and top rms^2 at 1024 passes, averaged over seeds 0,
  1 and 2, is inside the grid {4, 8, 16, 64, uniform} and is not E = 4.
- **H2 (robustness).** With E* fixed, the floors fitted per seed keep the interior b at most the image chain's 1.471 and
  the top b below omp-restart:8's 17.220 on every seed. If so, the model is adopted.

Neither hypothesis was derived from a run in this experiment. H1 is a guess: 026 showed the rms^2 falls with E up to
E = 4 and that uniform is about 0.5 worse at 1024 passes, so the optimum could be at any grid point.

## Method

The renders use the oracle at this worktree's commit (b69c50b, which contains 53a7f83's `--dyn-noise`), built with
`make.sh oracle` into `.cache/oracle-build`. Every run: `--scene gui --chain omp-dynamic:8 --dyn-cost k`, 400 px, other
knobs default, seed S in {0, 1, 2}.

**Criteria (fixed before the first render).**

(A) The optimum. Grid: E in {4, 8, 16, 64} and uniform (the assignment of 026's uniform, with cost k; cost is unused by
uniform), at 1024 passes, seeds 0, 1 and 2: 15 runs (`render_1024.sh`). For each run S = interior rms^2 + top rms^2
(grey^2, each the mean over R, G, B). The chosen E* is the grid point with the lowest mean of S over the three seeds.
Ties are not expected; the margin to the second grid point is reported.

(B) Robustness. E* is rendered at 4096 passes for seeds 0, 1 and 2 (`render_4096.sh E*`). Seed 0 is re-rendered
rather than reused if E* = 4, because the 026 outputs are not kept in this worktree; the seed-0 floors are compared with
026's Table 3 as a reproduction check. For each seed the floors are fitted from the 1024 and 4096 renders of that seed,
for the interior (rows 40-389, columns 20-389), the top (rows 0-39) and the whole image. **Adopt** the model if, on every
seed, interior b <= 1.471 and top b < 17.220. Otherwise it is not adopted, and the failing seed and region are named.

(C) Reported, not used in the decision: the whole-image mean |d| (mean over R, G, B of |oracle - reference|), the
fraction of channel values with |d| <= 1 and with |d| <= 2 grey levels (each channel value counted separately), and
column 0 of rows 0-10, all at 4096 passes for each seed.

**Order of work.** The criteria above were written into this file before any render was started. The 1024-pass grid
is rendered first, then the selection rule is applied (`analyze.py` prints it), then the 4096-pass runs of E* are
started. The table of results is written from `results.json`.

**Metrics.** As in 025 and 026: rms^2 and mean |d| per region, with the two-point floor fit. Differences are in grey
levels on the 0-255 scale.

## Results

All numbers are from `results.json` as printed by `python -I analyze.py` (exit 0). Differences are in grey levels.

**Criterion A (1024 passes, cost k): S = interior rms^2 + top rms^2, per seed and E.**

| E | seed 0 | seed 1 | seed 2 | mean S |
|---|-------:|-------:|-------:|-------:|
| 4 | 28.188 | 28.186 | 28.074 | **28.149** (E*) |
| 8 | 28.808 | 28.378 | 28.414 | 28.533 |
| uniform | 28.721 | 28.627 | 28.643 | 28.664 |
| 16 | 29.068 | 28.817 | 28.939 | 28.941 |
| 64 | 29.024 | 29.166 | 28.994 | 29.061 |

E = 4 is the lowest of the five grid points on each of the three seeds. The runner-up is E = 8, with margin 0.3837
on the mean S.

**Criterion B (4096-pass runs of E* = 4; floors rms^2 = a/P + b per seed).**

| seed | whole b | interior a / b | top a / b | interior b <= 1.471 | top b < 17.220 |
|-----:|--------:|---------------:|----------:|:-------------------:|:--------------:|
| 0 | 2.285 | 7912.7 / 1.226 | 9049.8 / 10.398 | yes | yes |
| 1 | 2.284 | 7867.0 / 1.236 | 9304.4 / 10.180 | yes | yes |
| 2 | 2.266 | 7943.1 / 1.193 | 8996.8 / 10.338 | yes | yes |

Adopted: True (on every seed both conditions hold).

Reproduction of experiment 026 (seed 0, E = 4): the 1024-pass rms^2 is whole 10.37, interior 8.95, top 19.24 (the
values `analyze.py` carries as REPRO_026, from 026's README), and the floors are interior b 1.226 and top b 10.398,
the same as 026.

**Criterion C (reported, 4096 passes, not used in the decision).**

| seed | rms^2 whole / interior / top | mean abs whole | mean abs interior / top | channel values within 1 | within 2 |
|-----:|------------------------------|---------------:|------------------------:|------------------------:|---------:|
| 0 | 4.307 / 3.157 / 12.607 | 1.3005 | 1.162 / 2.305 | 0.6959 | 0.8464 |
| 1 | 4.300 / 3.157 / 12.452 | 1.2993 | 1.162 / 2.273 | 0.6954 | 0.8464 |
| 2 | 4.291 / 3.132 / 12.535 | 1.2973 | 1.156 / 2.298 | 0.6968 | 0.8475 |

Column 0, rows 0-10 (mean over R, G, B of the oracle at 4096 passes; the same for all three seeds in rows 0-7):

| row | 0-7 | 8 | 9 | 10 |
|-----|----:|--:|--:|---:|
| seed 0 | 66.33 | 77.67 | 74.00 | 78.67 |
| seed 1 | 66.33 | 78.33 | 78.00 | 80.00 |
| seed 2 | 66.33 | 77.67 | 76.67 | 80.33 |

The column-0 value 66.33 in rows 0-7 is the frozen column that experiment 024 also reads (66).

## Conclusion

**Adopted, with E* = 4.** The omp-dynamic:8 chain with cost k and noise scale E = 4 keeps the interior floor b between
1.193 and 1.236 (image chain 1.471) and the top floor b between 10.180 and 10.398 (omp-restart:8 17.220) on all three
seeds. H2 holds. H1 is refuted: the optimum over the grid {4, 8, 16, 64, uniform} is E = 4, which the hypothesis excluded.
E = 4 wins by 0.38 over E = 8 on mean S. E = 4 is the lowest grid value, but it is an interior optimum over the wider
range, because experiment 026 scored E = 1 at 31.7. The seed-to-seed spread of the floors is 0.043 in interior b
(1.193 to 1.236) and 0.218 in top b (10.180 to 10.398).

This makes the model the omp-dynamic:8, cost k, E = 4 model of the 2017 GUI build's schedule: 8 threads, per-pass
restarts K, and row costs carrying timing noise at scale 4. The renders were run by the coordinator, not by the
worker that wrote this experiment: the worker's background jobs died with its session, so the 1024-pass grid
(15 runs) and the 4096-pass runs of E = 4 (seeds 0, 1, 2) were run in the foreground from `render_1024.sh` and
`render_4096.sh`, and `analyze.py` was run on their output. The criteria above were written before any render, and
the decision follows the rule as written.

The engine adopts this model as the chain `smallpaint_gui` (SPEC section 3; steward commit 8189ee6; card EXACT-11).
In the engine the noise draw's purpose moves from 5 to 6. This changes only the noise realisation.

