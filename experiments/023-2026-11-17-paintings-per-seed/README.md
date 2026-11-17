# Experiment 023: one painting per seed (strokes that average to Cycles)

## Background

Experiment 022 found that `bounce = cycles` shows horizontal streaks and no strokes, and that the strokes of
`bounce = smallpaint` are the integral along one fixed curve of draws (u1 = u2). Every unbiased cycles-mode candidate
tested there smeared those strokes away, because its per-pass shifts a_i change every pass. The question here is whether
a draw can keep one curve per render (so the strokes persist at any pass count) while staying unbiased over seeds.
Code state: the scratch build `test-builds/look-6a1a221/diag-src` (6a1a221 plus the 022 `PP_*` switches plus this
experiment's two switches); no engine file in the repo changes.

## Hypothesis

Derived by Opus from SPEC §4 and the unbiasedness argument of prototype `73bac1b`: cycles-mode draws are
`u1 = frac(x + a_0)`, `u2 = frac(x + a_1)` with the same `x = vdc(k_f)`, so each pass already samples one curve (a
shifted diagonal). If `a_i` is drawn once per seed, all passes of a render share one curve per depth, so a render
converges to a curve painting. Every pass is still marginally an unbiased sample over seeds (`k_f` does not depend on
`a_i`, and `a_i` is uniform), so the mean over seeds should equal Cycles. An odd stride (`max_depth | 1`) should remove
the streaks from finite-pass noise. Predicted failure modes: large seed-to-seed variance of region brightness (a 1-D
curve integral of a small light) and loss of test power.

Variants (all `bounce = cycles`, row chain, 500 x 500 Cornell box, seeds 1-8):
- P0 `PP_STRIDE=odd`: the control of this experiment (shift per pass, odd stride).
- P1 `PP_SHIFT_PASSES=0`: shift once per seed, fixed stride 20.
- P2 `PP_SHIFT_PASSES=0 PP_STRIDE=odd`: the hypothesis.
- P3 `PP_SHIFT_PASSES=16 PP_STRIDE=odd`: one shift per 16 passes (passes/N paintings).
- M1 `PP_SHIFT_PASSES=0 PP_STRIDE=var`: power check. The stride depends on the shifted draws, so it should be biased
  as 022's A1 was.

## Method

**Switches** (`test-builds/look-6a1a221/diag-src`, the diff is `prototype.patch`; it is the diff against the worktree's
`src`, so it also contains 022's switches, which the worktree does not have). `PP_SHIFT_PASSES`: unset = the shift hash
takes `uint(pass)` (today); `0` = takes `0` (one shift per seed); `N > 0` = takes `uint(pass / N)`. `PP_STRIDE=odd`:
`painterly_bounce_base` uses `max_depth | 1` as the row/lane stride and the image-chain multiplier; the path's
`max_depth` is unchanged. Built with `tools/build_extension.py` as `diag-build.log` was, and installed into
`diag/profile0` with `extension install-file -r user_default -e`.

**Install pitfall, found and fixed in this run.** Blender loads `_painterly` from
`profile0/extensions/.local/lib/python3.13/site-packages/`, which keeps the first install. Reinstalling the zip into
`profile0` did not replace it, so the first pass of Cornell renders (P0-P3, P2_256, C0_256) ran the 022 binary: they were
bit-identical to C0 and their numbers were discarded. The `.so` there was replaced by the new build (md5 checked), the
Cornell renders were redone, and the showcase renders were unaffected because the showcase driver installs into a fresh
profile per render (its P0/P2 renders use the new code).

**Default unchanged.** C0 seed 1 re-rendered on the new build into `out/cornell/C0check` is bit-identical to
`out/cornell/C0/seed-01.npy` (max abs difference 0.0).

**Renders.** `diag/run_job.sh` (`PASSES` added to it: default 64) and `run_showcase023.sh` (the 022 showcase driver,
`showcase_seeded.py` plus `SHOWCASE_ZIP_PATH_FILE` to name the diag-src zip; `PP_*` passed through the environment).
`diag/jobs023.txt` lists the 61 jobs; run three at a time with `xargs -P 3`.
- Cornell, 64 passes, seeds 1-8: P0, P1, P2, P3, M1. Reused: C0 and S0 (022), and the Cycles ensemble `e15/cycles`
  (8 renders, 64 samples).
- Cornell, 256 passes, seeds 1-2: P2_256 and C0_256.
- Showcase `materials`, `suzanne`, `reference` (480 x 360): P0 and P2, seeds 1-8 at 64 passes; P2 seeds 1-2 at 256 passes.
  Reused from 022 (`test-builds/look-6a1a221/showcase`): smallpaint (12 seeds), current cycles (`painterly-cycles`, seeds
  1-8) and Cycles (12 seeds).
- P3 was not rendered on the showcase scenes (the brief lists P0 and P2 there).

**Measurements** (`measure023.py`, which imports 022's `diagnose.py`, `judge.py` and `look_metric.py` unchanged; output
`results.json`).
- (a) Bias: 022's eight Cornell keys (`diagnose.masks`, `keyvals`), `ensemble.compare_ensembles` against the Cycles
  ensemble, two-sided, Holm at 0.01, 022's power guard. Showcase: whole-image mean per linear channel of P0 and P2 (8
  seeds) against the 12-seed Cycles ensemble, the same test with 3 keys.
- (b) Seed-variance inflation: SD over the 8 seeds of each Cornell key, divided by P0's SD.
- (c) Persistence (Cornell, seeds 1 and 2): RMS over the RGB pixels of I64 - I256, of I256 - mean(Cycles), and of
  seed 1 - seed 2 at 256 passes. The Cycles mean includes its own noise, which is not removed.
- (d) Look: 022's `judge.verdict` (the eight fingerprint statistics against smallpaint's per-render prediction intervals,
  Cycles as geometry and grain) on the seed residual, AND on the deviation from Cycles `r_i = I_i - mean(Cycles)`,
  normalised and clipped as in `look_metric.residuals`, with smallpaint's per-seed deviations as the reference and its
  mean-image deviation (`mean(S) - mean(C)`, normalised by the smallpaint deviation scale) as a point value. The
  deviation form is `dev_stats` in `measure023.py`; it reuses `look_metric.render_stats` unchanged.
- Contact sheet: `make_sheet.py` (sRGB of the linear Cornell `.npy`; the showcase cells are the driver's 8-bit PNGs, with
  the 8-seed column the average of the 8 PNGs) and ImageMagick `-resize`/`+append`/`-append`.

## Results

**(a) Bias, Cornell, 64 passes, 8 seeds, 8 keys** (ratio = variant mean / Cycles mean, min-max over the keys; "rej" =
Holm-rejected keys of 8; min attainable p = 1.6e-4):

| variant | change | ratio (min-max) | rej | min p |
|---|---|---|---|---|
| S0 | smallpaint (022) | 0.000-1.925 | 8/8 | 1.6e-4 |
| C0 | current draw (022) | 0.973-1.010 | 0/8 | 0.096 |
| P0 | odd stride, shift per pass | 0.980-1.032 | 0/8 | 0.160 |
| P1 | shift per seed | 0.656-1.872 | 5/8 | 1.6e-4 |
| P2 | shift per seed, odd stride | 0.655-1.895 | 5/8 | 1.6e-4 |
| P3 | shift per 16 passes, odd stride | 0.803-1.547 | 1/8 | 1.6e-4 |
| M1 | shift per seed, variable stride (power check) | 0.679-1.780 | 2/8 | 1.6e-4 |

P1 per key (boxes.r, boxes.g, boxes.b, white.r/g/b, red.r, green.g): 1.83, 1.77, 1.87, 0.79, 0.90, 0.82, 0.66, 0.68.
Per-seed `boxes.r`: Cycles 0.1514 (SD 4e-5); P0 0.126-0.190; P1 0.169-0.466 (seeds 1, 2 and 6 near 0.46). The keys are
strongly correlated (the same seeds drive all of them), so 5/8 rejections are not five independent results.

**(b) Seed-variance inflation (SD over 8 seeds, divided by P0's SD), per key:**
- P1: 5.8, 9.0, 9.1, 8.0, 7.7, 6.4, 2.1, 2.7 (median 7.0).
- P2: 5.9, 9.1, 9.3, 7.8, 7.6, 6.3, 2.1, 2.7 (median 7.0).
- P3: 4.9, 5.3, 5.7, 5.7, 6.0, 5.0, 3.5, 3.2 (median 5.1).
- M1: median 9.6. C0: median 1.09.

**(c) Persistence (Cornell, RMS over linear RGB):**

| | seed | RMS(I64 - I256) | RMS(I256 - Cycles mean) | RMS(I64 - Cycles mean) |
|---|---|---|---|---|
| P2 | 1 | 0.294 | 0.689 | 0.747 |
| P2 | 2 | 0.271 | 0.571 | 0.632 |
| C0 | 1 | 0.312 | 0.274 | 0.407 |
| C0 | 2 | 0.310 | 0.282 | 0.417 |

RMS(seed 1 - seed 2) at 256 passes: P2 0.524 (64 passes: 0.660); C0 0.256 (64 passes: 0.503).

**(d) Look, Cornell** (fingerprint statistics inside smallpaint's interval, of 8; `aniso` mean; row-locked bound 0.084 on
the residual, 0.025 on the deviation; smallpaint's mean-image deviation point has `aniso` -0.27):

| variant | residual: inside / stroke-like / row-locked / aniso | deviation: inside / row-locked / aniso |
|---|---|---|
| P0 | 3/8 / no / no / -0.13 | 0/8 / no / -0.03 |
| P1 | 2/8 / no / no / -0.14 | 0/8 / no / -0.12 |
| P2 | 1/8 / no / no / -0.47 | 0/8 / no / -0.35 |
| P3 | 3/8 / no / no / -0.21 | 0/8 / no / -0.10 |
| M1 | 1/8 / no / no / -0.35 | 4/8 / no / -0.25 |
| C0 | 2/8 / no / **yes** / 1.49 | 0/8 / **yes** / 1.57 |

**(d) Look, showcase** (residual form; smallpaint 12 seeds; "inside" of 8; `aniso` mean):

| scene | C0 (022) | P0 | P2 |
|---|---|---|---|
| materials | 0/8, row-locked, 4.99 | 2/8, not row-locked, 0.19 | 2/8, row-locked, 2.44 |
| suzanne | 0/8, row-locked, 3.27 | 1/8, not row-locked, -0.01 | 1/8, row-locked, 0.54 |
| reference | 0/8, row-locked, 6.79 | 0/8, not row-locked, 0.11 | 0/8, not row-locked, -0.04 |

Deviation form on the showcase: P0 0/8, 0/8, 1/8 inside (aniso 0.20, -0.02, -0.24); P2 3/8, 2/8, 0/8 inside (aniso 2.35,
0.33, -0.34); none row-locked except C0 on materials and suzanne. No variant is stroke-like (8/8) on any scene.

**(a) Showcase, whole-image mean per channel (r shown; all three channels in `results.json`), 8 seeds vs 12 Cycles:**

| scene | smallpaint | current cycles (022) | P0 | P2 |
|---|---|---|---|---|
| materials | 0.771 (3/3 rej) | 0.993 (0/3) | 0.996 (0/3) | 0.934 (3/3; p 1e-5) |
| suzanne | 1.746 (3/3 rej) | 1.012 (0/3) | 1.009 (0/3) | 0.729 (3/3; p 1e-5) |
| reference | 1.300 (3/3 rej) | 0.406 (3/3 rej) | 0.406 (3/3 rej) | 0.415 (3/3 rej) |

P2 at 256 passes (seeds 1-2) was not tested for bias: 2 against 12 renders cannot reject (the power guard: min attainable
p 0.011 > 0.01/3).

**Contact sheet:** `contact_sheet.png` (1600 px wide; full 2856 x 1272 copy in test-builds `look2_contact_sheet.png`).
Columns: smallpaint | current cycles (022) | P0 odd stride | P2 seed 1 | P2 seed 2 | P2 mean of 8 | Cycles. Rows, top to
bottom: Cornell, materials, suzanne, reference. The Cornell row is 64 passes throughout. In the three showcase rows the
P2 seed 1 and P2 seed 2 cells are 256 passes; every other cell is 64 passes (Cycles: 64 samples).

## Results: many seeds

Run by `many023.py` (plain Python with the project venv; output in `results.json` under `many_seeds` and
`persistence_decomposition`). No render was made for this round: it reads the renders of the first round and the
64-pass variants P3 (4 paintings per render, 64 seeds) and P4 (16 paintings, 64 seeds), and P2 and P0 with 256 and 64
seeds. The first-round numbers above are unchanged; they used the first 8 seeds of P2 (the script reproduces their
p-values exactly, `first8_check_P2` = 0).

Reference: the Cycles ensemble `e15/cycles` (8 renders, 64 samples each). Its value per key is the mean of the 8 renders;
SE of that value 1.2e-5 (boxes.r) to 9.9e-5 (green.g).

**(a) Mean test.** Each variant's seeds are split into 16 equal blocks in seed order (16 seeds per block for P2, 4 for the
others). The block means minus the Cycles value are tested with `ensemble.sign_flip_pvalue` (two-sided, exact over 2^16
patterns; min attainable p 3.1e-5); Holm over the 8 keys at alpha 0.01. z = (mean - ref)/SE, which equals
(ratio - 1)/(SE/ref).

P2 (1 painting per render, 256 seeds): 0/8 rejected.

| key | mean | SE | ratio | z | p | block means (min-max) | rejected |
|---|---|---|---|---|---|---|---|
| boxes.r | 0.15984 | 0.0080 | 1.056 | 1.06 | 0.301 | 0.0947-0.2100 | no |
| boxes.g | 0.15461 | 0.0074 | 1.081 | 1.56 | 0.157 | 0.0890-0.2059 | no |
| boxes.b | 0.13216 | 0.0073 | 1.092 | 1.53 | 0.152 | 0.0733-0.1840 | no |
| white.r | 0.31659 | 0.0065 | 0.979 | -1.07 | 0.245 | 0.2757-0.3636 | no |
| white.g | 0.32026 | 0.0065 | 0.959 | -2.11 | 0.0032 | 0.2816-0.3486 | no (Holm threshold 0.00125) |
| white.b | 0.27138 | 0.0059 | 0.964 | -1.69 | 0.0173 | 0.2387-0.2967 | no |
| red.r | 0.49538 | 0.0143 | 1.006 | 0.21 | 0.799 | 0.3900-0.5476 | no |
| green.g | 0.53410 | 0.0124 | 0.984 | -0.70 | 0.374 | 0.4707-0.5878 | no |

P3 (4 paintings per render, 64 seeds): 0/8 rejected. Unadjusted p is below 0.05 on seven keys: the three boxes keys are high (ratio 1.13-1.18) and the white, red and
green keys low (0.93-0.96); none passes Holm.

| key | mean | SE | ratio | z | p | rejected |
|---|---|---|---|---|---|---|
| boxes.r | 0.17178 | 0.0100 | 1.135 | 2.02 | 0.039 | no |
| boxes.g | 0.16189 | 0.0085 | 1.132 | 2.21 | 0.028 | no |
| boxes.b | 0.14215 | 0.0086 | 1.175 | 2.46 | 0.012 | no |
| white.r | 0.30694 | 0.0069 | 0.949 | -2.38 | 0.0070 | no |
| white.g | 0.31402 | 0.0074 | 0.940 | -2.71 | 0.0051 | no |
| white.b | 0.26204 | 0.0068 | 0.931 | -2.83 | 0.0038 | no |
| red.r | 0.47029 | 0.0152 | 0.955 | -1.45 | 0.094 | no |
| green.g | 0.51205 | 0.0133 | 0.943 | -2.31 | 0.0041 | no |

P4 (16 paintings, 64 seeds): 0/8 rejected; ratios 0.99-1.01, p 0.39-0.99.
P0 (64 paintings, 64 seeds): 0/8 rejected; ratios 0.991-1.007, p 0.24-0.83.

**(b) 8-seed artefact.** 1000 random 8-seed subsets (numpy `default_rng(0)`, without replacement within a subset), each
through `ensemble.compare_ensembles` (alpha 0.01, Holm over 8 keys) against the Cycles ensemble.

| set | subsets | any key rejected | mean rejected keys | >= 5 keys rejected | per-key rejection rate (range) |
|---|---|---|---|---|---|
| P2, 256 seeds | 1000 | 6.6% | 0.149 | 7 (0.7%) | 1.4%-2.5% |
| P0, 64 seeds | 1000 | 5.2% | 0.086 | 1 (0.1%) | 0.8%-1.5% |

P2 subset histogram of rejected keys (0 to 8): 934, 28, 15, 12, 4, 3, 4, 0, 0. P0: 948, 29, 15, 6, 1, 1, 0, 0, 0.
The first round's P2 seeds 1-8 rejected 5 of 8 keys; under this design 5 or more rejections occur in 7 of 1000 subsets.

**(c) Typical render, per key.** P2 and P0 against the Cycles value; skew is the sample skewness (bias-corrected); the
last column is the Cycles ensemble's SD over P0's SD.

| key | P2 median/Cycles | P2 fraction below | P2 skew | P0 median/Cycles | P0 fraction below | P0 skew | Cycles skew | P2 SD/P0 SD | Cycles SD/P0 SD |
|---|---|---|---|---|---|---|---|---|---|
| boxes.r | 0.914 | 0.55 | 1.09 | 1.006 | 0.45 | -0.21 | -0.04 | 6.7 | 0.0018 |
| boxes.g | 0.947 | 0.53 | 0.82 | 1.003 | 0.48 | -0.24 | 0.07 | 8.2 | 0.0037 |
| boxes.b | 0.956 | 0.52 | 1.04 | 1.009 | 0.47 | -0.23 | 0.10 | 7.6 | 0.0024 |
| white.r | 0.938 | 0.59 | 0.43 | 0.992 | 0.61 | 0.56 | -0.33 | 8.3 | 0.0080 |
| white.g | 0.925 | 0.59 | 0.43 | 0.989 | 0.61 | 0.34 | 0.47 | 7.7 | 0.0056 |
| white.b | 0.930 | 0.57 | 0.32 | 0.987 | 0.61 | 0.59 | -0.69 | 7.9 | 0.0051 |
| red.r | 0.857 | 0.60 | 0.85 | 0.985 | 0.55 | -0.11 | -0.27 | 8.6 | 0.0089 |
| green.g | 1.001 | 0.50 | 0.19 | 0.992 | 0.55 | 0.52 | 0.15 | 6.9 | 0.0097 |

P2 means over the 256 seeds are 0.96-1.09 of Cycles (section (a)); the medians are 0.86-1.00.

**(d) Knob: paintings per render.** Median over seeds against the Cycles value, fraction of seeds below it, and SD over
P0's SD, per key.

| key | 1 painting (P2, n=256): median ratio / fraction below / SD ratio | 4 (P3, n=64) | 16 (P4, n=64) | 64 (P0, n=64) |
|---|---|---|---|---|
| boxes.r | 0.914 / 0.55 / 6.7 | 1.135 / 0.41 / 4.2 | 1.014 / 0.47 / 2.1 | 1.006 / 0.45 / 1.0 |
| boxes.g | 0.947 / 0.53 / 8.2 | 1.120 / 0.41 / 4.7 | 1.016 / 0.47 / 2.4 | 1.003 / 0.48 / 1.0 |
| boxes.b | 0.956 / 0.52 / 7.6 | 1.151 / 0.38 / 4.5 | 0.989 / 0.52 / 2.3 | 1.009 / 0.47 / 1.0 |
| white.r | 0.938 / 0.59 / 8.3 | 0.955 / 0.61 / 4.5 | 0.996 / 0.53 / 2.3 | 0.992 / 0.61 / 1.0 |
| white.g | 0.925 / 0.59 / 7.7 | 0.943 / 0.59 / 4.4 | 0.992 / 0.56 / 2.1 | 0.989 / 0.61 / 1.0 |
| white.b | 0.930 / 0.57 / 7.9 | 0.957 / 0.59 / 4.5 | 0.985 / 0.56 / 2.1 | 0.987 / 0.61 / 1.0 |
| red.r | 0.857 / 0.60 / 8.6 | 0.933 / 0.66 / 4.6 | 1.005 / 0.47 / 2.3 | 0.985 / 0.55 / 1.0 |
| green.g | 1.001 / 0.50 / 6.9 | 0.926 / 0.62 / 3.7 | 1.001 / 0.50 / 2.0 | 0.992 / 0.55 / 1.0 |

**(e) Look of the painting.** 022's fingerprint statistics (`look_metric` normalisation and clipping) on
r_i = I_i - mean(Cycles) for each of P2's 256 seeds. The P2 range is the 0.5th to 99.5th percentile over those seeds.
Smallpaint's painting point is `dev_point` of S0's 8 seeds: its mean image minus the Cycles mean, normalised by S0's
per-render deviation scale. The P2 values use their own stack's scale, so the two are normalised by different scales.

| statistic | P2 median | P2 0.5th-99.5th | smallpaint point | inside | smallpaint percentile in P2 |
|---|---|---|---|---|---|
| rho_row | 0.708 | 0.586-0.773 | 0.920 | **no** (above) | 100 |
| aniso | -0.439 | -1.993-1.409 | -0.267 | yes | 60 |
| coh_mean | 0.457 | 0.388-0.523 | 0.651 | **no** (above) | 100 |
| orient_R | 0.077 | 0.009-0.226 | 0.124 | yes | 78 |
| horiz_frac | 0.359 | 0.255-0.444 | 0.318 | yes | 14 |
| len_major | 14.23 | 13.98-14.37 | 14.14 | yes | 16 |
| elong | 1.595 | 1.366-1.863 | 1.441 | yes | 6 |
| edge_align | 0.849 | 0.781-0.919 | 0.853 | yes | 58 |

Smallpaint's point is inside P2's central 99% on 6 of 8 statistics; it is outside on rho_row and coh_mean, above the
99.5th percentile of P2 on both.

Row-lock flag (022's residual form: `ensemble_stats` of each variant against S0, with Cycles as geometry and grain;
`judge.verdict`; row-locked when the mean aniso exceeds its bound):

| variant | seeds | mean aniso | bound | row-locked | fingerprint statistics inside smallpaint's intervals |
|---|---|---|---|---|---|
| P0 | 64 | -0.131 | 0.041 | no | 1 of 8 |
| P2 | 256 | -0.360 | 0.035 | no | 1 of 8 |

**(f) Persistence decomposition**, from the first round's RMS numbers (seed 1 minus seed 2; RMS over linear RGB). With
d^2 = p^2 + n^2 at 64 passes and d^2 = p^2 + n^2/4 at 256 passes, n^2 = (d64^2 - d256^2) * 4/3 and p^2 = d64^2 - n^2.

| variant | d at 64 passes | d at 256 passes | n (noise at 64 passes) | p (painting difference) |
|---|---|---|---|---|
| C0 | 0.503 | 0.256 | 0.500 | 0.056 |
| P2 | 0.660 | 0.524 | 0.462 | 0.470 |

This is one pair of seeds at both pass counts, so p and n are estimates from that pair and p for C0 is a small difference
of two squared numbers (p^2 = 0.003).

## Conclusion

Criteria as set for this round; each is answered from the tables above.

- **P2 is unbiased over seeds: yes.** No key is Holm-rejected in (a) with 256 seeds (smallest p 0.0032, white.g; the
  Holm threshold for it is 0.00125). The per-key SE of the P2 mean is 2-6% of the Cycles value, so this test does not
  exclude biases of a few per cent.
- **The first round's 8-seed rejections are an artefact: not shown.** The criterion needs most 8-seed subsets to reject.
  They do not: 6.6% of P2 subsets reject any key (mean 0.15 keys), and 5 or more of 8 keys rejected occurs in 7 of 1000 subsets.
  P0, which is unbiased on the same test, rejects in 5.2% of subsets, so the 8-seed design rejects a few per cent of the
  time without any bias. The first round's P2 rejections are therefore a tail outcome of seeds 1-8, and the first
  round's "bias found" conclusion is withdrawn.
- **The painting persists: yes, on this pair.** p is 0.47 for P2 against 0.056 for C0, and the noise n is about the same
  (0.46 and 0.50). One seed pair is the only evidence for this decomposition.
- **Typical render: darker than Cycles for one painting per render; the knob removes it.** P2's median is below the
  Cycles value on 7 of 8 keys (median ratio 0.86-1.00; 0.50-0.60 of seeds below), while its mean matches Cycles. The
  gap is a positive skew (0.2-1.1; Cycles -0.7 to 0.5). P3 (4 paintings) has median ratios 1.12-1.15 on the boxes keys
  and 0.93-0.96 on the others; P4 (16) and P0 (64) have medians within about 1.5% of Cycles on every key. SD over seeds
  is 6.7-8.6 times P0's for one painting, 3.7-4.7 times for four, 2.0-2.4 for sixteen.
- **The painting resembles smallpaint's: on 6 of 8 statistics.** Smallpaint's point is inside P2's central 99% for
  aniso, orient_R, horiz_frac, len_major, elong and edge_align; it lies above P2's 99.5th percentile for rho_row and
  coh_mean. P2's residual is not row-locked.

Limits: 256 seeds for P2, 64 for the other variants, 8 Cycles renders (64 samples each), one Cornell scene, one seed
pair for (f). The 8 keys are correlated; Holm does not account for that beyond the family-wise bound. The showcase scenes
were not re-analysed in this round.
