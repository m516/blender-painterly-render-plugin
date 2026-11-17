# Experiment 025: does an OpenMP schedule(dynamic) emulation reproduce the original's top strip and interior? (EXP-025)

Status: final (2026-11-17). Oracle chain added (commit 7bd16ab); renders and analysis here. Paths are relative to this
worktree's root unless they start with `/`. The oracle renders are in `out/` (git-ignored); `render.sh` makes them.

## Background

Experiment 024 (`experiments/024-2026-11-17-original-restart-semantics`) found that the original's per-pass OpenMP
region restarts each thread's Halton state at K = 0. `omp-restart:8` (static: row i to thread i mod 8) removes the
original's top-strip excess and reproduces the frozen column 0 (66 in rows 0-7), but its interior converges to a
different painting: at 4096 passes the interior mean |d| is 1.536 against 1.353 for the image chain.

The original (`third_party/smallpaint/smallpaint_painterly/smallpaint_painterly.cpp:276-300`) runs
`#pragma omp parallel for schedule(dynamic) firstprivate(hal,hal2)` over the image's first index inside each pass, so
rows go to whichever thread is free. Opus's noise fit against the reference (`tests/data/reference/smallpaint_painterly.ppm`,
400 px) gives rms^2 = a/P + b with a about 8000 for both the image chain and omp-restart:8, and b (the floor that does not
fall with passes) of 1.47 for the image chain's interior, 47.97 for its top strip, and 3.00 and 17.22 for omp-restart:8.

## Hypothesis

- **H1 (Opus).** Dynamic scheduling varies the row-to-thread assignment from pass to pass, because path lengths depend
  on each pass's jitter. That averages the interior as the continuous image chain does. The first T rows of every pass
  still start at K = 0, which keeps the top-strip structure of omp-restart.
- **Success criterion (stated before the 4096-pass run).** The dynamic emulation is accepted for H1 if its interior
  floor b is no higher than the image chain's (1.47) AND its top floor b is below omp-restart:8's (17.22). The whole-image
  floor and the pass count implied for the original are reported as well.
- **Derivation.** From the source above, which fixes the schedule's structure (per-pass restart, first-come row
  hand-out, rows in the first index), and from Opus's fitted floors. The cost model (the time a row takes) is not in the
  source; it is a modelling choice, so two cost models are run. The choice of T is not derived; T = 6, 8 and 12 are run.
  The selection rule for the cost model was fixed before the 4096-pass run: the model with the lower interior rms^2 at
  1024 passes, T = 8, is rendered at 4096 passes.

## Method

**Emulation (`src/app/smallpaint_oracle.cpp`, `--chain omp-dynamic:T`, commit 7bd16ab).** Each pass, T virtual threads
start with K = 0 and clock 0. Rows 0..T-1 go to threads 0..T-1 at time 0. Each later row goes to the thread whose current
row finishes first (ties: lowest id) and starts at that time. A row's cost is set by `--dyn-cost`:

- `vertices` (default): the ray segments traced by the row's paths, the camera ray included. The counter is
  incremented in `trace()` past the depth limit.
- `k`: the row's diffuse draws (`hal.index` delta).

A thread's K continues across its rows within the pass. The schedule is simulated in row order, so the output is
deterministic for a seed and does not depend on `--threads`. The chain is a model of the original's schedule, not a
measurement of it: the original's real timing is not modelled.

**Renders** (`render.sh`; seed 0, gui scene, 400 px, other knobs default; oracle binary built at 7bd16ab):

- `omp-dynamic:T` for T = 6, 8, 12, each with both cost models, 1024 passes (six runs in parallel, about 270 s each).
- The selected run, `omp-dynamic:8` with `vertices`, at 4096 passes (890 s, run in the background).
- `omp-restart:8` at 1024 and 4096 passes (`--threads 8`), regenerated with this binary. Experiment 024's renders were
  made by an earlier build, and the chain is unchanged.
- Image chain: the 1024- and 4096-pass renders from the experiment session's scratch folder (`orig-vs/oracle1024`,
  `orig-vs/oracle4096`), as in 024.

**Regression check.** Before the change and after it, `image` and `omp-restart:8` at 64 passes, seed 0, gave
byte-identical `image.ppm`, `sum.npy` and `k_consumed.npy` (`cmp`). `meta.json` differs only in `wall_seconds`.

**Metrics (`analyze.py`).** Differences are in grey levels on the 0-255 scale. mean |d| is the mean over R, G, B of
|oracle - reference|. rms^2 is the mean over R, G, B of (oracle - reference)^2. Regions (Opus's definition, which differs
from 024's rows and columns 10-389): interior = rows 40-389 and columns 20-389; top = rows 0-39; whole = all pixels.
The floor fit is rms^2 = a/P + b with P = 1024 and 4096, solved exactly (`analyze.py`, `floor_fit`). The implied pass
count of the original, if the rest of the whole-image floor is the reference PPM's own noise, is P_ref = a / (b - 2/12),
where 2/12 is the variance of the difference of two 8-bit quantisation errors (each 1/12).

## Results

**Table 1: 1024 passes, seed 0.** rms^2 is shown as whole / interior / top.

| run | mean abs whole | interior | top | rms^2 whole / interior / top | rows 0-4 band | col0 rows 0-10 |
|---|---|---|---|---|---|---|
| image | 2.346 | 2.018 | 4.687 | 14.91 / 9.16 / 57.36 | 9.75 | 84 81 83 87 83 88 80 81 82 73 78 |
| omp-restart:8 | 2.346 | 2.177 | 3.440 | 12.94 / 10.84 / 25.92 | 2.44 | 66 x8, 76 74 73 |
| omp-dynamic:8 vertices | 2.582 | 2.341 | 4.166 | 15.91 / 12.76 / 35.68 | 2.44 | 66 x8, 87 86 74 |
| omp-dynamic:8 k | 2.852 | 2.566 | 4.667 | 19.77 / 15.63 / 44.81 | 2.44 | 66 x8, 90 82 74 |
| omp-dynamic:6 vertices | 2.542 | 2.263 | 4.331 | 15.57 / 11.84 / 38.68 | 2.44 | 66 x6, 82 76 72 71 71 |
| omp-dynamic:6 k | 2.698 | 2.383 | 4.694 | 17.77 / 13.31 / 45.17 | 2.44 | 66 x6, 79 76 66 69 75 |
| omp-dynamic:12 vertices | 2.949 | 2.524 | 5.861 | 22.57 / 15.03 / 75.22 | 2.44 | 66 x11 |
| omp-dynamic:12 k | 3.369 | 2.904 | 6.353 | 29.36 / 20.37 / 87.55 | 2.44 | 66 x11 |

Reference column 0, rows 0-10: 66 66 66 66 67 67 68 72 79 78 76. Fraction of pixels within 1 grey level at 1024 passes:
image 0.334, omp-restart:8 0.325, omp-dynamic:8 vertices 0.300, k 0.277.

The `vertices` model is better than `k` for every T (interior rms^2 12.76 against 15.63 at T = 8). T = 6 has the lowest
interior mean |d| (2.263, vertices), and T = 8 has the lower top. Neither matches the image chain's interior.

**Table 2: 4096 passes, seed 0.** Selected run only (`omp-dynamic:8 vertices`).

| run | mean abs whole | interior | top | rms^2 whole / interior / top (4096) | bands 0-59 by 5 |
|---|---|---|---|---|---|
| image | 1.560 | 1.197 | 4.181 | 8.81 / 3.39 / 50.32 | 9.39 5.97 4.37 3.65 2.99 2.55 2.44 2.09 1.65 1.72 1.54 1.38 |
| omp-restart:8 | 1.589 | 1.412 | 2.726 | 6.84 / 4.96 / 19.40 | 1.39 3.34 2.58 2.43 3.52 2.51 2.70 3.35 2.02 2.33 2.37 1.79 |
| omp-dynamic:8 vertices | 1.909 | 1.657 | 3.569 | 9.84 / 7.00 / 28.65 | 1.39 3.53 3.57 4.08 4.59 3.79 3.73 3.85 2.89 2.99 2.83 2.41 |

Column 0, rows 0-10 at 4096 passes: image 84 86 83 86 82 87 82 81 85 77 80; omp-restart:8 66 x8, 74 74 74;
omp-dynamic:8 66 x8, 88 84 77. The reference is 66 x4, 67 67 68 72 79 78 76.

**Table 3: noise floor (rms^2 = a/P + b, P = 1024 and 4096, from `results.json`).**

| run | whole a / b | interior a / b | top a / b | implied P_ref (whole) |
|---|---|---|---|---|
| image | 8329.7 / 6.780 | 7870.8 / 1.471 | 9616.2 / 47.974 | 1259 |
| omp-restart:8 | 8332.8 / 4.805 | 8029.7 / 2.998 | 8908.6 / 17.220 | 1797 |
| omp-dynamic:8 vertices | 8283.0 / 7.822 | 7859.4 / 5.081 | 9599.2 / 26.304 | 1082 |

The `a` values agree across the three runs to within 6%, so the convergence rate is the same. The difference is in b.

**Success criterion.** Interior b 5.081 against the image chain's 1.471: not met (the criterion requires no higher than
1.471). Top b 26.304 against omp-restart:8's 17.220: not met (the criterion requires below 17.220). The emulation fails
both parts. The top strip is also not flattened: bands 5-39 stay 3.5-4.6 grey levels at 4096 passes (rows 0-4 are
1.39, the same frozen value as omp-restart:8).

**Figures.** `row_profiles.png`: 5-row band means for rows 0-59 at 4096 passes for the image chain, omp-restart:8 and
omp-dynamic:8 (vertices). `triptych.png`: original | omp-dynamic:8 (vertices) at 4096 passes | |difference| x 8.

Not measured: the `k` model at 4096 passes; T = 6 and 12 at 4096 passes.

## Conclusion

H1 is not supported by this emulation. A dynamic schedule model with per-pass K = 0 restarts does not average the
interior toward the image chain's floor: its interior b is 5.08, more than three times the image chain's 1.47, and its
top b is 26.3, above omp-restart:8's 17.2. Its a values match the other runs, so the excess is a persistent error, not a
slower convergence. Among the models tested, the `vertices` cost is better than `k` at every T, and T = 8 and T = 6 are
close; neither gives an interior that matches the image chain.

What this means for the original: the schedule as modelled here is not the mechanism that makes the original's interior
differ from the image chain. Either the real thread timing (which this model does not represent) matters, or the
cost of a row is not vertices or k. Since the top strip is set by the first rows of each pass, which the restart model
already reproduces, the remaining gap is in the interior. The whole-image floor implies P_ref of 1082 to 1797 passes for
the three runs, which disagree; if the rest of the floor were the reference's own noise, the original would have been
rendered with a pass count that depends on the model, so the implied count is not usable as an estimate.

Not tested: compiling the original with `-fopenmp` and timing its threads (the direct test of the schedule); a cost
model fitted to measured per-row times.
