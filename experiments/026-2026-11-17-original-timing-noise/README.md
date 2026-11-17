# Experiment 026: do timing-noise row costs in the omp-dynamic emulation reproduce the original's top strip and interior? (EXP-026)

Status: final (2026-11-17). The 1024-pass selection and the rule that picks the 4096-pass run are recorded here before
the 4096-pass render. Paths are relative to this worktree's root unless they start with `/`. The oracle renders are in
`out/` (git-ignored): `render_1024.sh` and `render_4096.sh` make them, and `analyze.py` writes `results.json` and
`row_profiles.png`.

## Background

Experiment 024 (`experiments/024-2026-11-17-original-restart-semantics`) found that the original's per-pass OpenMP
region restarts each thread's Halton state at K = 0. `omp-restart:8` (static: row i to thread i mod 8) reproduces the
frozen rows 0-7 but its interior converges to a different painting from the continuous image chain. Experiment 025
(`experiments/025-2026-11-17-original-dynamic-schedule`) modelled the original's `schedule(dynamic)` with a deterministic
clock (`omp-dynamic:T`). It failed: the clocks pick nearly the same row-to-thread assignment every pass, so the pattern
freezes, and at 4096 passes `omp-dynamic:8` (vertices cost) has interior floor b = 5.08 against the image chain's 1.47 and
top floor b = 26.3 against omp-restart:8's 17.2. 025 noted that the real timing of the 2017 run had noise, which the
deterministic model does not have.

The floors come from the fit rms^2 = a/P + b (P = 1024 and 4096 passes) against `tests/data/reference/smallpaint_painterly.ppm`
(400 px). Regions: interior rows 40-389, columns 20-389; top rows 0-39. Floors from 024 and 025: image chain interior b
1.47 (about the reference's own noise plus 8-bit rounding, so the interior is solved), top b 47.97; omp-restart:8
interior 3.00, top 17.22.

## Hypothesis

- **H1 (Opus).** The original's row-to-thread assignment after the first 8 rows varies from pass to pass because of timing
  noise. Each pass's first T rows still start at K = 0 (so the top strip keeps the restart structure), and the rest are
  spread over the threads at random, which averages the interior toward the image chain. A deterministic emulation with
  noisy costs should reproduce that averaging, with a top floor below omp-restart:8's.

## Method

**Oracle change (commit 53a7f83, `src/app/smallpaint_oracle.cpp`, `src/app/CHANGES.md` item 25).** `--dyn-noise` applies to
`--chain omp-dynamic:T` only:

- `0` (default): 025's behaviour. The default output is byte-identical to 025's build (checked at 64 passes, seed 0:
  `image.ppm`, `sum.npy`, `k_consumed.npy` for `omp-dynamic:8` vertices and for `image`, `cmp` equal).
- `E` (E >= 0): row i's cost (vertices or k, as in 025) is multiplied by `1 + E*u`, rounded to an integer, where
  `u = rng_unit(seed, PURPOSE_DYN_NOISE, 0, i, 0, pass)` in [0, 1). `PURPOSE_DYN_NOISE` = 5 (`smallpaint_oracle_hash.h`).
- `uniform`: after the first T rows, each row goes to thread `floor(T * u)` with the same hash, and that thread's K continues.
  Its cost is not used, so `uniform` with cost vertices and with cost k are the same run (checked: identical output).

The schedule is simulated, so each run is deterministic for a seed. The noise is a model of timing noise (the original's
real timing is not measured); its scale E is a free parameter, which is why four values are run.

**1024-pass candidates (`render_1024.sh`; seed 0, gui, 400 px, other knobs default; 10 runs in parallel, 7 minutes).**
`omp-dynamic:8` for E = 0.25, 1, 4 and uniform, each with cost vertices and k (eight candidates); the 025 run with E = 0
(vertices), as the regression check against 025's Table 1; and `omp-restart:8` with `--threads 8`, regenerated. The image
chain at 1024 and 4096 passes is the scratch-folder render from 024 and 025.

**Selection rule (fixed before the 1024-pass renders were started; recorded here before the 4096-pass render).** The
candidate with the lowest interior rms^2 + top rms^2 at 1024 passes is rendered at 4096 passes. The sum gives the two
regions equal weight. Ties are not expected; the margin is reported. The 4096-pass render is `render_4096.sh`.

**Stopping rule (fixed before the 4096-pass render).** Let B_int and B_top be the interior and top floors of the selected
candidate, from the 1024 and 4096 renders.

- **Success** if B_int <= 1.47 (the image chain's interior floor) and B_top < 17.22 (omp-restart:8's top floor). The
  emulation is then accepted as a model of the original's pass structure, and the whole-image floor and the pass count
  implied for the original are reported.
- **Otherwise**, the conclusion is that the reference used the continuous image chain (the interior agrees with it), and
  that the top strip is the original's thread-race artefact, which a deterministic emulation does not reproduce. No
  further emulation of the schedule is run in this experiment.

Order of work: the 1024-pass renders were started after the selection rule and the stopping rule were fixed in the
working notes, and before this file held them. This file was then written with the rules (above) before the 4096-pass
render. A first start of the 4096-pass render was killed within seconds, before it wrote any output, and restarted
after the file was saved; no 4096 output from the killed run was kept.

Two caveats are reported with the result, not used to change it. The selection uses the 1024-pass rms^2, which the 4096
fit also uses, so the selected candidate's floors are somewhat optimistic. A single seed is used for every run.

**Metrics (`analyze.py`).** As in 025: mean |d| and rms^2 per region, the floor fit (`floor_fit`), the 5-row band profile
of rows 0-59, and the implied pass count of the original, P_ref = a / (b - 2/12).

## Results

**Table 1: 1024 passes, seed 0 (rms^2 as whole / interior / top; `analyze.py` output).**

| run | rms^2 whole / interior / top | interior + top | mean abs interior / top |
|---|---|---|---|
| image (024/025 scratch) | 14.91 / 9.16 / 57.36 | 66.52 | 2.018 / 4.687 |
| omp-restart:8 | 12.94 / 10.84 / 25.92 | 36.76 | 2.177 / 3.440 |
| omp-dynamic:8 E = 0, vertices (025 reproduced) | 15.91 / 12.76 / 35.68 | 48.43 | 2.341 / 4.166 |
| E = 0.25, vertices | 12.35 / 10.43 / 24.61 | 35.03 | 2.134 / 3.370 |
| E = 0.25, k | 12.39 / 10.45 / 24.68 | 35.13 | 2.139 / 3.371 |
| E = 1, vertices | 10.93 / 9.25 / 22.40 | 31.65 | 2.026 / 3.228 |
| E = 1, k | 10.91 / 9.20 / 22.48 | 31.68 | 2.023 / 3.246 |
| E = 4, vertices | 10.36 / 8.90 / 19.33 | 28.23 | 1.991 / 3.060 |
| **E = 4, k (selected)** | 10.37 / 8.95 / 19.24 | **28.19** | 1.999 / 3.051 |
| uniform (both costs) | 10.49 / 8.89 / 19.83 | 28.72 | 1.994 / 3.126 |

The E = 0 row reproduces 025's Table 1 (interior 12.76, top 35.68). Every noise setting beats E = 0 and omp-restart:8 at
1024 passes, and the gain rises with E up to E = 4. The selected candidate (E = 4, cost k) is 0.04 below E = 4 with
vertices, which is within noise for a single seed; the rule picks it. The uniform assignment is about 0.5 above E = 4.

**Table 2: 4096 passes, selected candidate (E = 4, cost k), and the references.**

| run | mean abs whole / interior / top | rms^2 interior / top (4096) | bands 0-59 by 5 (mean abs) | col0 rows 0-10 |
|---|---|---|---|---|
| image | 1.560 / 1.197 / 4.181 | 3.39 / 50.32 | 9.39 5.97 4.37 3.65 2.99 2.55 2.44 2.09 1.65 1.72 1.54 1.38 | 84 86 83 86 82 87 82 81 85 77 80 |
| omp-restart:8 | 1.589 / 1.412 / 2.726 | 4.96 / 19.40 | 1.39 3.34 2.58 2.43 3.52 2.51 2.70 3.35 2.02 2.33 2.37 1.79 | 66 x8, 74 74 74 |
| **026 selected (E = 4, k)** | 1.300 / 1.162 / 2.305 | 3.16 / 12.61 | 1.39 3.01 2.25 2.78 2.69 2.16 2.13 2.03 1.55 1.59 1.45 1.26 | 66 x8, 78 74 79 |

The reference's column 0, rows 0-10: 66 x4, 67 67 68 72 79 78 76. The rms^2 values in Table 2 are measured at 4096 passes.

**Table 3: noise floors (rms^2 = a/P + b, P = 1024 and 4096; `results.json`).**

| run | whole a / b | interior a / b | top a / b | implied P_ref (whole) |
|---|---|---|---|---|
| image (024/025) | 8329.7 / 6.780 | 7870.8 / 1.471 | 9616.2 / 47.974 | 1259 |
| omp-restart:8 | 8332.8 / 4.805 | 8029.7 / 2.998 | 8908.6 / 17.220 | 1797 |
| **026 selected (E = 4, k)** | 8283.9 / 2.285 | 7912.7 / 1.226 | 9049.8 / 10.398 | 3911 |

The `a` values agree across the three runs to within 6%, as in 025. The selected run's top b (10.4) is the lowest of the
three, and its interior b (1.23) is below the image chain's (1.47). The omp-restart:8 floors reproduce 025's (3.00 and
17.22), so the 4096-pass render was made with the same chain.

**Stopping rule.** Interior b 1.226 is at most the image chain's 1.471: met. Top b 10.398 is below omp-restart:8's 17.220:
met. Both parts hold, so the stated success condition is satisfied.

**Figure.** `row_profiles.png`: 5-row band means of |oracle - reference| for rows 0-59 at 4096 passes, drawn in order
as blue: image chain, orange: omp-restart:8, green: the 026 selected variant (E = 4, cost k). The figure has no legend or
axis labels; read the values from Table 2 and the `row_profiles` entries in `results.json`.

**Not measured.** Other seeds; E between the grid values; the other E values at 4096 passes (only the selected candidate
was rendered at 4096).

## Conclusion

Under the stopping rule fixed above, the result is a success. The selected model, omp-dynamic:8 with per-row cost k
multiplied by 1 + 4u (u a seeded hash of row and pass), reproduces the image chain's interior floor (b 1.23 against
1.47) and has a top-strip floor 40% below omp-restart:8's (b 10.4 against 17.2). Its rows 0-7 are the reference's frozen
66, as omp-restart:8's are. Its interior band profile for rows 20-59 is within about 0.4 grey levels of the image chain's;
for rows 5-19 it is 0.9 to 3 grey levels above it (Table 2 and `results.json`).
H1 is supported as a model: after the first T rows of each pass, a random row-to-thread assignment, with timing noise on
the row costs, gives the interior averaging and a top strip that the restart alone does not.

Limits, which bound the claim:

- The noise scale E is a free parameter. It was chosen among four values, the largest (E = 4) at the grid's edge. The
  uniform assignment, the limit of large noise, is about 0.5 worse at 1024 passes, so the optimum lies between E = 4 and
  uniform; E is not identified.
- The selection used 1024-pass rms^2 and the 4096 result is the first check of the floors, so the floors are fitted on
  the two pass counts with one seed. The interior b of 1.23 is below the image chain's 1.47 at the point estimate only.
- The implied pass count of the original (3911 from the whole-image floor) depends on the model's floor and on the
  reference's own noise, which was assumed to be the 8-bit rounding term plus a pass-limited part. It is not a measurement
  of the original's pass count.
- The emulation is a model of the original's randomness, not the original's threads. Compiling the original with
  `-fopenmp` and measuring per-row times remains the direct test.

Ruled out by this experiment: a deterministic schedule (025) cannot produce the averaging, and the static restart
(024) cannot produce it either. The noisy random assignment can, within the limits above.
