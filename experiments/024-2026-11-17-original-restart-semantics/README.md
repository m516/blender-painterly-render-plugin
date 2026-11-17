# Experiment 024: does the original render restart K per OpenMP thread each pass? (EXP-024)

Status: final (2026-11-17). Oracle renders and analysis only; no engine code changed. Paths are relative to this
worktree's root unless they start with `/`. The oracle renders are in `out/` (git-ignored).

## Background

Micah's acceptance bar: both render engines should converge to a nearly byte-identical render after enough cycles (the
original `smallpaint_painterly` and Painterly). Opus measured the image-chain oracle against the original reference
(`tests/data/reference/smallpaint_painterly.ppm`, 400 px, 1024 passes). The mean |difference| falls 4.14, 2.35 and
1.56 grey levels at 256, 1024 and 4096 passes, and the exact generator is as close as the incremental one (2.356 against
2.346). The interior (rows and columns 10-389) reaches 1.35 at 4096. A strip at the top rows does not converge: the mean
|d| by 5-row band is 9.39 (rows 0-4), 5.97, 4.37, 2.99 and 1.65 (rows 40-44) at 4096 passes, with a weaker left-column
excess (columns 0-4: 4.5). The original's column 0 reads 66, 66, 66, 66, 66, 66, 67 in rows 0-6, a frozen value.

Experiment 001 (`experiments/001-2026-10-08-oracle-reproduction`) concluded that the original runs without OpenMP, from
region-level keys. A 40-row strip is diluted in region-level keys.

Source: `third_party/smallpaint/smallpaint_painterly/smallpaint_painterly.cpp:276-300` creates the Halton state `hal`,
`hal2` once, then runs the pass loop with `#pragma omp parallel for schedule(dynamic) firstprivate(hal,hal2)` inside
each pass. The oracle's `omp-restart:T` chain (`src/app/smallpaint_oracle.cpp:496-508`) emulates that build: T virtual
threads, each restarting its Halton state at K = 0 every pass.

## Hypothesis

- **H1 (restart).** The original's per-pass OpenMP region gives every thread a fresh copy of the Halton state
  (`firstprivate`), so each thread's first row of each pass starts at K = 0. The rows that start fresh are the first
  rows of the thread streams, which are the top rows of the image. Derived from the source above.
- **H2 (thread count).** There is a thread count T for which `omp-restart:T` removes the top-strip excess and the
  left-column excess of the image chain against the reference, and the frozen column 0 values match.
- **H3 (noise).** With the right T, the strip is gone at 4096 passes (rows 0-4 near the interior level), and the
  rms^2 noise floor b in rms^2 = a/P + b is lower than the image chain's 6.79 (Opus).

Derived from the source and from Opus's measurements, before the renders in this experiment were run. H2's choice of T
is not derived in advance; it is selected by the criterion in Method.

## Method

Renders: `out/restart<T>/image.ppm`, oracle runs of `smallpaint_oracle --scene gui --seed 0 --passes 1024
--chain omp-restart:T` for T in 1, 2, 3, 4, 6, 8, 12, 16 (`render_restart.sh`; all eight in parallel, 1024 passes, the
oracle's default `--threads 32`, which parallelises the T virtual threads). The renders used
`.cache/oracle-build/src/app/smallpaint_oracle` (sha256 804a2dc2…; its metadata reports `oracle_version` 1). A check with
`build/dev/src/app/smallpaint_oracle` (sha256 cf85e905…, `oracle_version` 2) gave byte-identical output for `omp-restart:8`
at 1024 passes (`cmp`), so the two binaries agree on this chain.

Image chain: Opus's `oracle1024` (`--chain image`, the build/dev binary, incremental Halton).

Metrics (`analyze.py`): the per-pixel difference is the mean over R, G, B of |oracle - reference|, in grey levels on
the 0-255 scale. Reported per run: the whole-image mean |d|, the interior (rows and columns 10-389) mean |d|, the
fractions of pixels within 1 and within 4 grey levels, the 5-row band means for rows 0-59 and the 5-column band means
for columns 0-39, and the column-0 values of rows 0-10. Two ratios: top/interior, the mean over rows 0-39 divided by
the interior mean, and left/interior, the mean over columns 0-39 divided by the interior mean.

Selection criterion: the T whose top/interior ratio at 1024 passes, seed 0, is smallest (the top-row profile is
flattest relative to the interior). Robustness: seeds 1-4 for T = 6 and T = 8 at 1024 passes (`seeds.py`, build/dev
binary), with the count of seeds on which T = 8 has the lower ratio and the seed spread.

Confirmation: `omp-restart:6` and `omp-restart:8` at 4096 passes, seed 0, rendered in parallel (`out/p4096-restart<T>`,
cache binary; 228 s and 166 s wall). Image chain at 4096 passes: Opus's `oracle4096`.

Noise floor (`fit_floor.py`): rms^2 = mean over pixels and channels of (oracle - reference)^2, at 1024 and 4096 passes.
With two pass counts the model rms^2 = a/P + b has an exact solution: a = (m1 - m2)/(1/1024 - 1/4096), b = m2 - a/4096.

Triptych (`figure.py`): original | omp-restart:8 at 4096 passes | |difference| x 8.

Stated deviation from the brief: the T = 6 and T = 8 seed-0 1024-pass renders and all 4096 renders used the
`.cache/oracle-build` binary, and the seeds 1-4 renders used the build/dev binary. The check above shows the two agree
on `omp-restart:8` at 1024 passes.

## Results

**Table 1: 1024 passes, seed 0.** Interior is rows and columns 10-389; the top band is rows 0-4 (5-row band 0); col0
is the oracle's column 0, rows 0-10, with the reference below.

| run | whole | interior | <=1 | <=4 | top/int | left/int | band 0-4 | col0 rows 0-10 |
|---|---|---|---|---|---|---|---|---|
| image | 2.346 | 2.153 | 0.334 | 0.856 | 2.18 | 1.39 | 9.75 | 84 81 83 87 83 88 80 81 82 73 78 |
| omp-restart:1 | 2.392 | 2.201 | 0.330 | 0.850 | 2.21 | 1.37 | 9.29 | 66 82 79 80 76 93 81 80 88 73 82 |
| omp-restart:2 | 2.420 | 2.240 | 0.328 | 0.846 | 2.23 | 1.36 | 7.75 | 66 66 82 84 94 81 87 95 76 91 81 |
| omp-restart:3 | 2.446 | 2.280 | 0.324 | 0.841 | 2.19 | 1.33 | 6.05 | 66 66 66 82 76 70 83 88 80 85 90 |
| omp-restart:4 | 2.431 | 2.294 | 0.323 | 0.842 | 2.05 | 1.31 | 4.14 | 66 66 66 66 79 69 70 69 91 82 99 |
| omp-restart:6 | 2.375 | 2.300 | 0.321 | 0.845 | 1.63 | 1.24 | 2.44 | 66 66 66 66 66 66 76 74 71 70 82 |
| **omp-restart:8** | **2.346** | **2.293** | **0.325** | **0.848** | **1.50** | **1.17** | **2.44** | 66 66 66 66 66 66 66 66 76 74 73 |
| omp-restart:12 | 2.642 | 2.531 | 0.303 | 0.813 | 2.06 | 1.32 | 2.44 | 66 x11 |
| omp-restart:16 | 2.782 | 2.666 | 0.294 | 0.797 | 2.17 | 1.39 | 2.44 | 66 x11 |
| reference | | | | | | | | 66 66 66 66 67 67 68 72 79 78 76 |

The 5-row band means for rows
0-59 at 1024 passes: image 9.75 6.33 4.78 4.11 3.60 3.12 3.09 2.71 2.31 2.46 2.24 2.06; omp-restart:8 2.44 3.99 3.36
3.28 4.13 3.25 3.34 3.73 2.62 2.87 2.87 2.41 (full listing in `out/analyze.log` and `results.json`).

The top/interior criterion selects T = 8 (1.50), then T = 6 (1.63), T = 4 (2.05), the image chain 2.18. T = 12 and 16
have a larger interior and a larger whole-image mean. Column 0 at T = 6 and T = 8 is 66 in the top rows, the same frozen
value as the reference (T = 8: rows 0-7 are 66; the reference's rows 0-6 are 66, 66, 66, 66, 66, 66, 67).

**Table 2: seed robustness, 1024 passes (`seeds.json`).** top/interior and left/interior for seeds 0-4:

| seed | T = 6 top | T = 8 top | T = 6 left | T = 8 left |
|---|---|---|---|---|
| 0 | 1.627 | 1.500 | 1.245 | 1.173 |
| 1 | 1.626 | 1.503 | 1.254 | 1.184 |
| 2 | 1.646 | 1.516 | 1.245 | 1.171 |
| 3 | 1.635 | 1.520 | 1.264 | 1.179 |
| 4 | 1.639 | 1.516 | 1.255 | 1.183 |

T = 8 has the lower top ratio on 5 of 5 seeds. Within-T spread is 0.02 (T = 6: 1.626-1.646; T = 8: 1.500-1.520); the gap
between T = 6 and T = 8 is 0.12. The two-sided sign test on 5 of 5 gives p = 0.0625, so the count alone does not reach
0.05. The spread is the stronger evidence here.

**Table 3: 4096 passes, seed 0.**

| run | whole | interior | <=1 | <=4 | top/int | left/int | bands 0-4, 5-9, 10-14 | cols 0-4, 5-9 |
|---|---|---|---|---|---|---|---|---|
| image | 1.560 | 1.353 | 0.531 | 0.946 | 3.09 | 1.71 | 9.39, 5.97, 4.37 | 4.50, 2.90 |
| omp-restart:6 | 1.631 | 1.552 | 0.492 | 0.936 | 2.00 | 1.43 | 1.39, 3.95, 3.74 | 3.46, 2.47 |
| omp-restart:8 | 1.589 | 1.536 | 0.496 | 0.942 | 1.78 | 1.29 | 1.39, 3.34, 2.58 | 2.41, 2.17 |

At 4096 passes the top strip is gone: band 0-4 falls from 9.39 (image) to 1.39 (T = 8), the interior level. The
remaining top-band values are 3.34 (rows 5-9), 2.58 (10-14), 2.43 (15-19) and 3.52 (20-24), which are above the
interior, so the strip is shorter but not flat. The left excess falls from 1.71 to 1.29 of the interior and is reduced,
not gone (columns 0-4: 2.41 against an interior of 1.54). Column 0 at T = 8 reads 66 for rows 0-7 at 4096 passes.

Interior: at 4096 passes the interior mean |d| is 1.536 for T = 8, against 1.353 for the image chain. T = 8 is worse in
the interior, so the whole-image mean |d| is 1.589 against 1.560. The fraction within 1 grey level is 0.496 against
0.531, and within 4 is 0.942 against 0.946. The mean |d| and the interior therefore do not improve; the top and left
structure does.

**Noise floor (`results.json`, `noise_floor`):**

| run | rms^2 at 1024 | rms^2 at 4096 | a | b |
|---|---|---|---|---|
| image chain | 14.915 | 8.814 | 8329.7 | 6.780 |
| omp-restart:8 | 12.942 | 6.839 | 8332.8 | 4.805 |

The image chain's b is 6.780, which reproduces Opus's 6.79. T = 8 has a lower b (4.805) and a lower rms^2 at both pass
counts, although its interior mean |d| is higher (Table 3). The mean-absolute and the rms statistics disagree about T = 8's
interior, which is the reason to report both.

**Figures.** `row_profiles.png`: the 5-row band means for rows 0-59, image chain against T = 4, 6 and 8 at 1024 passes.
`triptych.png`: original | omp-restart:8 at 4096 passes | |difference| x 8.

**Acceptance bar.** Neither run is nearly byte-identical to the reference: at 4096 passes 0.496 (T = 8) and 0.531 (image)
of pixels lie within 1 grey level.

## Conclusion

H1 and H2 are supported. The top strip and the frozen column 0 are reproduced by `omp-restart:T` for T = 6 and 8, and the
top/interior criterion selects T = 8 (1.50 at 1024 passes; 1.78 at 4096 against 3.09 for the image chain). The selection
holds on all five seeds, with a spread of 0.02 against a gap of 0.12 to T = 6.

H3 is partly supported: the top strip is gone at 4096 passes (band 0-4: 9.39 to 1.39) and the left excess falls by about a
quarter (1.71 to 1.29), but it is not gone. T = 8's noise floor b is 4.81, below the image chain's 6.78, while its interior
mean |d| is higher (1.54 against 1.35 at 4096). Neither chain meets the acceptance bar; the interior is the remaining gap.

Answer to the restart question: the data are consistent with the original restarting its Halton state at K = 0 for a
handful of threads each pass, and the top-row shape at T = 8 matches the reference, but the identity of the original's
thread count is not established. T = 6 is a close second. Not tested: compiling the original with `-fopenmp` and
comparing it directly.

On `schedule(dynamic)` versus the oracle's static assignment: the oracle gives virtual thread t the rows i = t mod T, so
each pass's fresh starts are at rows 0 to T-1 and the rows then follow fixed streams. The original's dynamic schedule
hands rows out in first-come order, so which rows follow each thread's fresh start depends on timing, and differs between
runs. Only the fresh-start structure (T fresh starts per pass, at the top rows) can be reproduced by a static chunking; the
row-by-row pattern of the original cannot be fixed by the oracle, because it is not deterministic. This is an
expectation from the code, not a measured result.

Open questions for Opus: whether to compile the original with `-fopenmp` at T = 6 and 8 threads (a direct test, not done
here); and whether the interior excess of T = 8 (+0.18 grey levels at 4096) is a restart effect or a difference in the
streams it creates.
