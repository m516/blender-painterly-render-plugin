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

## Conclusion

The hypothesis is not confirmed on the Cornell box or on the showcase scenes, and the mechanism it names does not hold
as stated:
- **Persistence: not found.** P2 changes between 64 and 256 passes (RMS 0.27-0.29) about as much as C0 does (0.31), and
  two seeds at 256 passes differ more than C0's do (0.52 vs 0.26). One shift per seed does not give a painting that
  stops changing with passes.
- **Bias: found.** With one shift per seed (P1, P2), the Cornell means are 0.66-1.90 of Cycles (5/8 keys Holm-rejected),
  seed SD is 7x P0's, and on the showcase P2 is 0.73 (suzanne) and 0.93 (materials) of Cycles, 3/3 rejected in each. The
  per-seed values are bimodal (boxes.r at seeds 1, 2, 6 near 0.46, the rest 0.17-0.29), so 8 seeds may be too few; this
  run does not separate a real bias from that. The unbiasedness step of the hypothesis is not confirmed, and the cause is
  not identified.
- **Odd stride: works, on its own.** P0 removes the row lock (`aniso` -0.13 against C0's 1.49; C0 is row-locked, P0 is not),
  and is unbiased on Cornell (0.980-1.032, 0/8 rejected, min p 0.16). It is grain-like (1-3 of 8 fingerprint statistics
  inside smallpaint's intervals), with no strokes.
- **Shift per 16 passes (P3):** 1/8 rejected, seed SD 5x P0's, and grain-like on the residual.
- **Power check (M1):** biased (2/8 rejected, 0.68-1.78), as the variable stride predicts.

Open for Opus: whether the 8-seed bias of P1/P2 shrinks with more seeds (cheap: a render is about 5 s at 64 passes on
Cornell; 32 seeds of P0 and P1 would settle it, not run here). The `reference` showcase scene gives 0.41 of Cycles for the
022 current-cycles render as well, so that scene's `cycles` mode does not match `painterly-cycles` in the way the other
scenes do; this confound is not investigated here.

**Limits.** 8 seeds at 64 passes; 2 seeds at 256 passes; one Cornell scene and three showcase scenes; P3 not on the
showcase. The Cycles ensemble of Cornell has 64 samples. The leave-one-out residuals of an ensemble are not independent.
The `reference` confound above. The bias test ignores that the 8 keys are correlated.
