# Experiment 022: a look metric for painterly strokes

## Background

Micah (2026-11-17): "The painterly effect is still obviously broken in the cycles version". In `bounce = smallpaint` the
renders show organic brushstrokes; in `bounce = cycles` (SPEC §4, the cycles-mode draw
`u = frac(vdc(k_f) + a)` with a fixed stride `k_f = K0 + col*max_depth + depth + 1`) they show horizontal streaks and no
strokes. Experiment 015 chose that draw (V3) for unbiasedness and read the row lag-1 autocorrelation of the residual as
"stroke structure" (H4). A new cycles-mode draw is needed that keeps the Cycles-consistent expectation and restores the
strokes. Before designing one, we need a number that says "stroke-like" and "row-locked" for a render ensemble.
This experiment builds that metric and checks it on three noise classes: smallpaint strokes (015 V0, showcase
`painterly-smallpaint`), cycles-mode streaks (015 V3, showcase `painterly-cycles`) and structureless grain (015 V1,
Cycles). Code state: worktree at `6a1a221`; the 015 renders were re-made because its `out/` is gone.

## Hypothesis

Derived from the qualitative previews of 015 and from the structure of the two draws (K advances by the draws a path
consumes in smallpaint, by a fixed stride in cycles mode):
- **H1**: the row/column anisotropy of the residual's autocorrelation separates streaks from both strokes and grain.
- **H2**: the structure-tensor coherence separates strokes and streaks from grain.
- **H3**: strokes vary in orientation across the image while streaks have one orientation everywhere
  (orientation resultant `orient_R` lower for strokes than for streaks).
- **H4**: strokes follow geometry: the residual's orientation aligns with the converged image's edge/gradient field
  (`edge_align`) in smallpaint and not in grain.
"Separates" = Holm-rejected at alpha 0.01 by `ensemble.py` `permutation_pvalue` (two-sided) on the per-render values,
in every scene.

## Method

**Data.** (1) 015's Cornell box (scene rebuilt by 015's `make_scene.py` from `scene.json`; `out/` of 015 is gone) with
015's `render_painterly.py` and `render_cycles.py`, `prototype.patch` applied to `aba8995` in a scratch copy (never
committed) and built with `make.sh extension`: V0, V1, V2, V3 at 64 passes and Cycles at 64 samples, seeds 1-8,
500x500. (2) The showcase scenes `reference`, `materials`, `textures`, `suzanne` at 480x360, `painterly-smallpaint`,
`painterly-cycles` (both 64 passes) and `cycles` (64 samples, no denoise), seeds 1-12, with `showcase_seeded.py`: the
`showcase-6a1a221` driver plus `--seed` and a linear float32 `.npy` dump (the diff is the seed arguments and the dump;
`run_showcase.sh` runs it). Showcase built worktree `t-showcase` at `6a1a221`. Data under
`test-builds/look-6a1a221/{e15,showcase}`.

**Residual.** Luminance (Rec.709), `r_i = x_i - mean_{j!=i} x_j` (leave-one-out ensemble mean), divided by the local scale
`sqrt(gauss_12(mean r^2))` and clipped to +-3 (fireflies are white and hide structure). Mask: local scale above 5% of
its median and mean > 0, eroded 3 px. All constants are named in `look_metric.py`.

**Candidate statistics** (one value per render, all on r; `look_metric.py`):
- `rho_row`, `rho_col`: lag-1 autocorrelation along rows and columns; `aniso = L_row - L_col`, with `L` the sum of the
  autocorrelation over lags 2..16 (zero for white noise; the correlation that is not at the pixel scale). `log_ratio`,
  `L_row`, `L_col` as well. Lag-1 alone is dominated by the pixel-scale component, so `aniso` uses the longer lags.
- Structure tensor of r (Gaussian 1 px, 40 px tiles, tiles over 50% in the mask): per tile the dominant stripe
  orientation `phi` (0 = along the rows) and coherence `c`. `coh_mean` = mean c; `orient_R` = |sum c e^{2i phi}| / sum c
  (1 = one orientation everywhere); `horiz_frac` = c-weighted fraction of tiles within 15 degrees of horizontal;
  `orient_entropy` of the c-weighted 12-bin histogram (1 = uniform). Histograms are in `results.json`.
- Correlation lengths: per 64 px tile the 2-D autocorrelation of r smoothed by a 2 px Gaussian; the lags above the
  3-sigma noise floor `3/sqrt(n_eff)` and connected to the origin give second moments, whose eigenvalues give
  `len_major`, `len_minor` (px, 2 sqrt(lambda); median over tiles), `elong` = ratio, `acf_axis_R` = orientation
  resultant of the major axes. White grain gives about 4 px (the 2 px smoothing).
- `edge_align` = c-weighted mean of cos(2 (phi - psi)) over tiles where the geometry image has coherence above 0.5,
  psi = edge-tangent orientation of the converged Cycles image of the same scene (relative brightness, 2 px
  Gaussian). +1: stripes parallel to edges; -1: perpendicular. The geometry reference is the Cycles ensemble of the
  scene for every class: using the ensemble's own mean made the statistic depend on the seed subset for smallpaint
  (split-half values 0.06 and -0.70) because that mean is itself a stroke image.

**Tests.** For each scene and class pair, `permutation_pvalue` (two-sided) per statistic on the per-render values,
Holm at alpha 0.01 over the statistics. The leave-one-out residuals of one ensemble are not independent; this is a
known approximation (mean subtraction couples them by 1/(n-1)).

**The metric** (`judge.py`, `look_metric.py judge`). Fingerprint = `rho_row, aniso, coh_mean, orient_R, horiz_frac,
len_major, elong, edge_align`, measured on an ensemble of the candidate and an ensemble of `bounce = smallpaint` of the
same scene (and a Cycles ensemble as grain/geometry reference). For each statistic the smallpaint renders give the
interval for the mean of the candidate's n renders, `mean +- t_{1-a/2,n-1} s sqrt(1/n + 1/n_c)` with
`a = 0.01/8` (`prediction_interval` of `ensemble.py` for a mean). Stroke-like: every fingerprint statistic inside its
interval. Row-locked: `aniso` above the upper bound of the smallpaint interval and of the Cycles interval. No number
is hand-picked; the thresholds are printed per scene. Self-check: even/odd split of each smallpaint ensemble.

## Results

Per-class statistics, mean ± sd over seeds (`results.json`, `out/tables.md`; `analyse.py`, `tables.py`). Cornell
box (015) V0 has 6% of pixels in the mask (the open box is nearly black, 015's 0.01x): its numbers are from the red and
green wall strokes only.

reference (n = [12, 12, 12])

| class | rho_row | rho_col | aniso | coh_mean | orient_R | horiz_frac | orient_entropy | len_major | elong | edge_align |
|---|---|---|---|---|---|---|---|---|---|---|
| smallpaint | 0.3 ± 0.0063 | 0.000588 ± 0.0052 | 3.01 ± 0.097 | 0.456 ± 0.0087 | 0.935 ± 0.0088 | 0.961 ± 0.0059 | 0.356 ± 0.013 | 8.23 ± 0.71 | 2.32 ± 0.23 | -0.0588 ± 0.016 |
| streak | 0.355 ± 0.025 | 0.0506 ± 0.028 | 6.87 ± 0.28 | 0.667 ± 0.017 | 0.994 ± 0.0034 | 0.995 ± 0.0032 | 0.287 ± 0.0069 | 13.8 ± 0.14 | 3.31 ± 0.37 | -0.0888 ± 0.022 |
| grain | -0.017 ± 0.002 | -0.0187 ± 0.0022 | -0.00323 ± 0.015 | 0.0611 ± 0.0035 | 0.103 ± 0.054 | 0.126 ± 0.033 | 0.961 ± 0.02 | 4 ± 0.074 | 1.17 ± 0.026 | -0.0163 ± 0.11 |

materials (n = [12, 12, 12])

| class | rho_row | rho_col | aniso | coh_mean | orient_R | horiz_frac | orient_entropy | len_major | elong | edge_align |
|---|---|---|---|---|---|---|---|---|---|---|
| smallpaint | -0.184 ± 0.02 | 0.0181 ± 0.036 | 0.132 ± 0.11 | 0.346 ± 0.021 | 0.873 ± 0.036 | 0.00723 ± 0.0045 | 0.511 ± 0.083 | 3.95 ± 0.44 | 1.6 ± 0.22 | -0.773 ± 0.058 |
| streak | 0.22 ± 0.068 | 0.0693 ± 0.067 | 4.95 ± 0.29 | 0.49 ± 0.028 | 0.985 ± 0.0042 | 0.974 ± 0.013 | 0.312 ± 0.026 | 13.9 ± 0.26 | 3.14 ± 0.58 | 0.855 ± 0.03 |
| grain | -0.0325 ± 0.0049 | -0.0311 ± 0.0035 | -0.00531 ± 0.016 | 0.0888 ± 0.004 | 0.131 ± 0.067 | 0.141 ± 0.053 | 0.946 ± 0.026 | 3.87 ± 0.12 | 1.16 ± 0.041 | 0.0659 ± 0.16 |

textures (n = [12, 12, 12])

| class | rho_row | rho_col | aniso | coh_mean | orient_R | horiz_frac | orient_entropy | len_major | elong | edge_align |
|---|---|---|---|---|---|---|---|---|---|---|
| smallpaint | -0.165 ± 0.017 | 0.0077 ± 0.044 | 0.157 ± 0.11 | 0.338 ± 0.025 | 0.833 ± 0.038 | 0.0104 ± 0.0052 | 0.54 ± 0.078 | 3.99 ± 0.33 | 1.55 ± 0.14 | -0.813 ± 0.041 |
| streak | 0.202 ± 0.062 | 0.057 ± 0.066 | 4.66 ± 0.24 | 0.457 ± 0.028 | 0.981 ± 0.0078 | 0.963 ± 0.021 | 0.33 ± 0.032 | 13.9 ± 0.34 | 2.92 ± 0.89 | 0.958 ± 0.019 |
| grain | -0.0329 ± 0.0023 | -0.0304 ± 0.0033 | -0.000117 ± 0.019 | 0.0895 ± 0.0041 | 0.128 ± 0.051 | 0.138 ± 0.057 | 0.934 ± 0.027 | 3.91 ± 0.063 | 1.17 ± 0.023 | -0.0328 ± 0.16 |

suzanne (n = [12, 12, 12])

| class | rho_row | rho_col | aniso | coh_mean | orient_R | horiz_frac | orient_entropy | len_major | elong | edge_align |
|---|---|---|---|---|---|---|---|---|---|---|
| smallpaint | -0.184 ± 0.0038 | -0.00407 ± 0.0025 | -0.232 ± 0.024 | 0.217 ± 0.011 | 0.832 ± 0.024 | 0.00507 ± 0.011 | 0.615 ± 0.031 | 3.87 ± 0.15 | 1.31 ± 0.058 | -0.659 ± 0.074 |
| streak | 0.106 ± 0.047 | 0.0586 ± 0.044 | 3.27 ± 0.23 | 0.31 ± 0.015 | 0.918 ± 0.03 | 0.914 ± 0.023 | 0.424 ± 0.032 | 13.9 ± 0.15 | 3.09 ± 0.52 | 0.724 ± 0.042 |
| grain | -0.0562 ± 0.0025 | -0.0538 ± 0.0036 | -0.0116 ± 0.012 | 0.0696 ± 0.0042 | 0.106 ± 0.055 | 0.0999 ± 0.029 | 0.953 ± 0.018 | 3.75 ± 0.1 | 1.13 ± 0.03 | -0.0737 ± 0.14 |

cornell015 (n = [8, 8, 8, 8, 8])

| class | rho_row | rho_col | aniso | coh_mean | orient_R | horiz_frac | orient_entropy | len_major | elong | edge_align |
|---|---|---|---|---|---|---|---|---|---|---|
| V0 | -0.134 ± 0.011 | -0.00712 ± 0.014 | -0.118 ± 0.056 | 0.198 ± 0.026 | 0.905 ± 0.058 | 0 ± 0 | 0.374 ± 0.12 | 3.36 ± 0.14 | 1.4 ± 0.099 | -0.848 ± 0.1 |
| V1 | 0.000999 ± 0.0021 | 0.000898 ± 0.0017 | -0.00231 ± 0.015 | 0.0682 ± 0.004 | 0.076 ± 0.022 | 0.144 ± 0.035 | 0.972 ± 0.015 | 3.99 ± 0.044 | 1.17 ± 0.021 | 0.0324 ± 0.095 |
| V2 | 0.00184 ± 0.012 | 0.0672 ± 0.0098 | -0.071 ± 0.025 | 0.0953 ± 0.0038 | 0.58 ± 0.061 | 0.0596 ± 0.029 | 0.824 ± 0.035 | 12.9 ± 0.62 | 1.97 ± 0.12 | 0.459 ± 0.067 |
| V3 | 0.0282 ± 0.0085 | 0.0314 ± 0.011 | 1.53 ± 0.045 | 0.144 ± 0.0064 | 0.822 ± 0.019 | 0.774 ± 0.047 | 0.589 ± 0.041 | 12.1 ± 0.92 | 2.46 ± 0.18 | -0.0535 ± 0.1 |
| Cycles | -0.0202 ± 0.0016 | -0.0204 ± 0.0019 | -0.00459 ± 0.011 | 0.0661 ± 0.0029 | 0.0944 ± 0.026 | 0.129 ± 0.017 | 0.973 ± 0.0079 | 3.99 ± 0.078 | 1.17 ± 0.011 | 0.0109 ± 0.062 |

Holm-rejected statistics (alpha 0.01, permutation test), per pair

- reference:smallpaint-vs-streak: rho_row, rho_col, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, edge_align
- reference:smallpaint-vs-grain: rho_row, rho_col, aniso, log_ratio, L_row, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R
- reference:streak-vs-grain: rho_row, rho_col, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R
- materials:smallpaint-vs-streak: rho_row, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- materials:smallpaint-vs-grain: rho_row, rho_col, aniso, L_row, coh_mean, orient_R, horiz_frac, orient_entropy, len_minor, elong, acf_axis_R, edge_align
- materials:streak-vs-grain: rho_row, rho_col, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- textures:smallpaint-vs-streak: rho_row, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- textures:smallpaint-vs-grain: rho_row, aniso, L_row, coh_mean, orient_R, horiz_frac, orient_entropy, len_minor, elong, acf_axis_R, edge_align
- textures:streak-vs-grain: rho_row, rho_col, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- suzanne:smallpaint-vs-streak: rho_row, rho_col, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- suzanne:smallpaint-vs-grain: rho_row, rho_col, aniso, L_row, coh_mean, orient_R, horiz_frac, orient_entropy, len_minor, elong, acf_axis_R, edge_align
- suzanne:streak-vs-grain: rho_row, rho_col, aniso, log_ratio, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- cornell015:V0-vs-V3: rho_row, rho_col, aniso, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- cornell015:V0-vs-V1: rho_row, aniso, L_row, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R, edge_align
- cornell015:V3-vs-V1: rho_row, rho_col, aniso, L_row, L_col, coh_mean, orient_R, horiz_frac, orient_entropy, len_major, len_minor, elong, acf_axis_R
- cornell015:V1-vs-Cycles: rho_row, rho_col

Verdicts

| ensemble | stroke_like | row_locked | statistics inside smallpaint's interval |
|---|---|---|---|
| reference/streak | False | True |  |
| reference/grain | False | False |  |
| materials/streak | False | True |  |
| materials/grain | False | False | aniso, len_major |
| textures/streak | False | True |  |
| textures/grain | False | False | aniso, len_major |
| suzanne/streak | False | True |  |
| suzanne/grain | False | False | len_major |
| cornell015/V1 | False | False | aniso, elong |
| cornell015/V2 | False | False | aniso |
| cornell015/V3 | False | True | coh_mean, orient_R |
| cornell015/Cycles | False | False | aniso, elong |
| reference/smallpaint-split-half | True | False | rho_row, aniso, coh_mean, orient_R, horiz_frac, len_major, elong, edge_align |
| materials/smallpaint-split-half | True | False | rho_row, aniso, coh_mean, orient_R, horiz_frac, len_major, elong, edge_align |
| textures/smallpaint-split-half | True | False | rho_row, aniso, coh_mean, orient_R, horiz_frac, len_major, elong, edge_align |
| suzanne/smallpaint-split-half | True | False | rho_row, aniso, coh_mean, orient_R, horiz_frac, len_major, elong, edge_align |

Smallpaint intervals (mean of 12 renders)

- reference: rho_row [0.289, 0.311]; aniso [2.84, 3.18]; coh_mean [0.441, 0.471]; orient_R [0.92, 0.951]; horiz_frac [0.951, 0.971]; len_major [6.98, 9.49]; elong [1.92, 2.72]; edge_align [-0.0867, -0.0309]; row-locked above 3.18
- materials: rho_row [-0.219, -0.148]; aniso [-0.0674, 0.331]; coh_mean [0.309, 0.384]; orient_R [0.81, 0.937]; horiz_frac [-0.000649, 0.0151]; len_major [3.17, 4.72]; elong [1.23, 1.98]; edge_align [-0.876, -0.671]; row-locked above 0.331
- textures: rho_row [-0.196, -0.135]; aniso [-0.0386, 0.353]; coh_mean [0.293, 0.382]; orient_R [0.766, 0.9]; horiz_frac [0.00135, 0.0195]; len_major [3.41, 4.56]; elong [1.3, 1.79]; edge_align [-0.885, -0.742]; row-locked above 0.353
- suzanne: rho_row [-0.191, -0.178]; aniso [-0.274, -0.19]; coh_mean [0.199, 0.236]; orient_R [0.79, 0.875]; horiz_frac [-0.014, 0.0241]; len_major [3.6, 4.15]; elong [1.21, 1.41]; edge_align [-0.789, -0.529]; row-locked above 0.00949

Images (residual of one render, per row smallpaint / cycles mode / Cycles; columns: converged image, residual, tile
orientation of the residual (hue = orientation, brightness = coherence), edge-tangent field of the Cycles image):
`look_materials.png`, `look_textures.png`, `look_suzanne.png` here; `look_reference.png` and `look_cornell015.png`
(rows V0, V3, V1, Cycles) in `test-builds/look-6a1a221/` (over 1 MB).

**What the numbers say, by hypothesis.**
- H1 holds: `aniso` is 3.3-6.9 for cycles-mode streaks, -0.23 to 3.0 for smallpaint and about 0 for grain; Holm-rejects
  streak vs smallpaint and streak vs grain in all four scenes. Cornell box: V3 1.53, V0 -0.12, V1 -0.002. On the
  `reference` scene smallpaint itself is row-anisotropic (3.0, `horiz_frac` 0.96): the cycles-mode draw is about 2.3x
  that, not a different kind.
- H2 holds: `coh_mean` is 0.06-0.09 for grain and 0.22-0.46 (smallpaint), 0.31-0.67 (streaks).
- H3 is not supported: `orient_R` is 0.83-0.94 for smallpaint and 0.92-0.99 for streaks. Smallpaint's residual is not
  isotropic in orientation either. What differs is which orientation: in `materials`, `textures`, `suzanne` and Cornell V0
  smallpaint's lag-1 row correlation is negative (-0.13 to -0.18; consecutive pixels alternate, as consecutive
  van der Corput values do) and `horiz_frac` is 0 (the tensor sees gradients along x). Streaks have +0.1 to +0.36 and
  `horiz_frac` 0.91-0.99. On `reference` both are horizontal. The row lag-1 autocorrelation that 015 used as
  stroke structure is the wrong sign for smallpaint on three of four showcase scenes.
- H4 partly: `edge_align` is -0.66 to -0.81 (smallpaint, 3 scenes), +0.72 to +0.96 (streaks), about 0 +- 0.15 (grain),
  -0.06 (smallpaint on `reference`). The sign flip between smallpaint and streaks is robust; whether it means
  "follows geometry" is not shown: streaks align with edges here because those scenes' edges are mostly horizontal.
- Lengths: `len_major` 12-14 px (streaks, saturating the 12 px window) against 3.4-4.0 (smallpaint, 3 scenes, same as
  grain) and 8.2 (`reference`); `elong` 1.3-1.6 against 2.9-3.3. Smallpaint's strokes are visible in the *image* (the mean
  of `painterly-smallpaint` is a stroke image, top row of the figures), not in the seed-to-seed residual, for most scenes.

**Verdicts** (candidate vs smallpaint of the same scene; stroke_like needs all 8 statistics inside):
see the table above. Streaks: stroke_like False and row_locked True in 4 of 4 scenes and on Cornell V3; Cycles grain:
stroke_like False and row_locked False in 4 of 4; the smallpaint split-half self-check: stroke_like True and row_locked
False in 4 of 4. Before the geometry reference and the Bonferroni split, the same self-check failed on 2 of 4 scenes.
The intervals are the numbers a draw must reach; they are scene-specific (above).

## Diagnosis

Branch `task/look-b` (merged `task/look-a`; base v1x `6a1a221`). Question: which ingredients of the cycles-mode draw
create smallpaint's strokes, which create the cycles-mode streaks, and what bias each one brings. (Micah's other question,
"at what commit did it break": it did not break. `bounce = cycles` landed with the fixed stride and the shifts in `3b68e29`
(V1X-BOUNCE, 2026-11-05), and 015's own V3 preview shows the streaks. The glossy lobes took the same draw in `1692160`.)

**Method.** A scratch copy of `6a1a221` (`test-builds/look-6a1a221/diag-src`, never committed; the diff is `diag/switches.patch`)
reads environment switches once:
- `PP_STRIDE`: `fixed` (default, `k_f = K0 + col*max_depth + depth + 1`, the current draw) or `var` (`k_f` = the K that smallpaint's
  draw would read, i.e. K advancing by the draws the paths actually use);
- `PP_SHIFT`: `perdim` (default: the current Cranley-Patterson shift per pass, depth and dimension), `shared` (dimension 0's shift
  for both dimensions), `none`, `hash` (a hashed u: the grain control);
- `PP_U2`: `same` (default: dimension 1 reads the same `vdc(k_f)` as dimension 0), `b3` (radical inverse base 3 of `k_f`), `hash`;
- `PP_FRAME=off` (spiral frame F replaced by the identity), `PP_K0=zero` (no per-row K0 hash);
- the render script takes `--bounce`, `--chain` and `PP_MAXDEPTH`.

Everything else is the current engine. The diffuse bounce is the full-sphere unit-weight one (SPEC §4), so
`PP_STRIDE=var PP_SHIFT=none` is smallpaint's draw with the full sphere and weight 1 and nothing else changed.

Scene: 015's Cornell box (015's `render_painterly.py` plus `--bounce`; 500 x 500, `max_depth` 20, 64 passes, chain row, seeds 1-8).
Cycles reference: the 8 Cycles renders of `look-6a1a221/e15/cycles` (64 samples). 28 variants, one Blender process each, 4 at a
time (`diag/run_job.sh`, `diag/jobs.txt`, `diag/jobs2.txt`). For ingredient 5 a second scene, the same box with every Diffuse BSDF
replaced by a Glossy BSDF (GGX, roughness 0.5; `diag/make_glossy.py`): 8 Cycles renders and 6 Painterly variants.
`diagnose.py` writes `diagnosis.json`.
- **Look**: `judge.verdict` of 022 against the same scene's smallpaint ensemble (S0), with the Cycles ensemble as geometry and
  grain reference. "stats inside" counts the fingerprint statistics inside smallpaint's interval (of 8; 8 = stroke-like).
  "look class" is read off the table's numbers: stroke-like (8/8), stroke-like residual (5-6/8, `aniso` inside smallpaint's),
  row-locked (`judge.py`'s rule; "weakly" when `aniso` < 0.6, which is 3-50x below the streaks), column-locked (`aniso` < -2: the same
  effect along the other axis, which `judge.py` does not test), grain-like otherwise. "seed var / hash" is the median, over the
  pixels that Cycles lights (luminance > 0.05), of the seed-to-seed variance of the pixel, divided by the same for `H_hash`:
  near 0 means the image is nearly the same for every seed (structure that is not noise).
- **Bias**: the 8 keys of 015 (mean of one channel over a 3 px eroded material mask), `ensemble.compare_ensembles` against Cycles,
  n = m = 8, two-sided, Holm at alpha 0.01. `min_attainable_pvalue(8, 8)` = 1.6e-4, below the first Holm threshold 0.01/8 = 1.25e-3
  (the guard passed). "ratio" = variant mean / Cycles mean per key, min-max over the 8 keys. "min p" is the smallest raw p over
  the keys (1.6e-4 is the floor: no resample as extreme). "Holm-rejected" is the count of the 8 keys.

**Cornell box, 64 passes, 8 seeds** (`diagnosis.json`). S0 = `bounce = smallpaint` of the same build. S0's look values are measured
on 6% of the frame, because the box is nearly black, so its intervals are wide and its numbers describe the red and green wall
strokes.

| variant | change | rho_row | aniso | stats inside smallpaint | look class | seed var / hash | ratio to Cycles (min-max of 8 keys) | Holm-rejected keys | min p |
|---|---|---|---|---|---|---|---|---|---|
| S0 | bounce = smallpaint (V0) | -0.135 | -0.09 | 8/8 | stroke-like | 0.000 | 0.000-1.925 | 8/8 | 1.6e-04 |
| H_hash | hashed u (grain control, V1) | -0.001 | -0.00 | 3/8 | grain-like | 1.000 | 0.998-1.003 | 0/8 | 1.0e-02 |
| C0 | current: fixed stride 20, shift per dim, u2 = x, F on, row, K0 hash (V3) | 0.037 | 1.49 | 2/8 | row-locked | 0.979 | 0.973-1.010 | 0/8 | 9.6e-02 |
| A1_var_perdim | (1) stride variable (K consumed), else C0 (V2) | 0.013 | -0.09 | 1/8 | grain-like | 1.015 | 1.002-1.188 | 2/8 | 1.6e-04 |
| A3_fixed_none | (2) no shift, else C0 | -0.002 | 1.36 | 1/8 | row-locked | 0.007 | 0.838-1.501 | 8/8 | 1.6e-04 |
| B1_fixed_shared | (2) one shift for both dims, else C0 | 0.012 | 1.35 | 1/8 | row-locked | 0.219 | 0.423-1.469 | 8/8 | 1.6e-04 |
| B4_fixed_perdim_b3 | (2) shift per dim, u2 = base-3 radical inverse of k_f | -0.004 | 0.08 | 3/8 | grain-like | 0.992 | 0.977-1.005 | 0/8 | 9.9e-02 |
| B2_fixed_none_b3 | (2) no shift, u2 = base 3 | -0.007 | 0.06 | 3/8 | grain-like | 1.107 | 0.816-1.340 | 8/8 | 1.6e-04 |
| B3_fixed_none_hash | (2) no shift, u2 hashed | 0.004 | 0.22 | 2/8 | weakly row-locked | 1.042 | 0.964-1.058 | 6/8 | 1.6e-04 |
| A2_var_none | (1+2) variable stride, no shift, u2 = x (smallpaint draw, unit weight, full sphere) | -0.115 | -0.15 | 5/8 | stroke-like residual | 0.000 | 1.113-6.125 | 8/8 | 1.6e-04 |
| B7_var_shared | (1+2) variable, one shift for both dims | -0.002 | -0.03 | 1/8 | grain-like | 0.245 | 0.540-1.508 | 8/8 | 1.6e-04 |
| B5_var_none_b3 | (1+2) variable, no shift, u2 = base 3 | -0.015 | -0.06 | 3/8 | grain-like | 0.893 | 0.761-2.571 | 8/8 | 1.6e-04 |
| B6_var_none_hash | (1+2) variable, no shift, u2 hashed | -0.007 | 0.00 | 3/8 | grain-like | 0.905 | 0.921-2.539 | 8/8 | 1.6e-04 |
| D20_var_perdim_b3 | (1+2) variable, shift per dim, u2 = base 3 | -0.003 | -0.05 | 3/8 | grain-like | 1.019 | 1.025-1.124 | 6/8 | 1.6e-04 |
| D16_fixed_perdim | (1) stride 16 (max_depth 16), else C0 | 0.301 | 5.29 | 1/8 | row-locked | 0.965 | 0.963-0.996 | 0/8 | 2.4e-02 |
| D19_fixed_perdim | (1) stride 19, else C0 | -0.007 | -0.13 | 3/8 | grain-like | 0.985 | 0.979-1.030 | 0/8 | 1.9e-01 |
| D21_fixed_perdim | (1) stride 21, else C0 | -0.010 | -0.13 | 3/8 | grain-like | 0.982 | 0.980-1.032 | 0/8 | 1.6e-01 |
| D32_fixed_perdim | (1) stride 32, else C0 | 0.531 | 7.12 | 1/8 | row-locked | 0.964 | 0.962-0.999 | 0/8 | 4.5e-02 |
| F1_fixed_perdim_Foff | (3) F off, else C0 | 0.037 | 1.67 | 2/8 | row-locked | 0.967 | 0.936-1.014 | 0/8 | 8.6e-02 |
| F2_var_none_Foff | (3) F off, else A2 | -0.069 | -0.04 | 3/8 | grain-like | 0.000 | 0.032-1.031 | 8/8 | 1.6e-04 |
| D20_fixed_perdim_b3_Foff | (2)+(3) u2 = base 3, F off, else C0 | -0.005 | 0.14 | 2/8 | weakly row-locked | 0.996 | 0.997-1.017 | 0/8 | 3.7e-02 |
| K1_fixed_perdim_image | (4) chain image, else C0 | 0.015 | -3.91 | 2/8 | column-locked | 1.022 | 0.981-1.069 | 0/8 | 5.2e-01 |
| K2_fixed_perdim_lane | (4) chain lane, else C0 | 0.032 | 0.55 | 1/8 | weakly row-locked | 0.979 | 0.982-1.028 | 0/8 | 2.0e-01 |
| K3_fixed_perdim_K0zero | (4) K0 = 0 (no per-row hash), else C0 | 0.017 | -7.35 | 1/8 | column-locked | 1.016 | 0.984-1.044 | 0/8 | 7.0e-01 |
| K4_var_none_K0zero | (4) K0 = 0, else A2 | -0.166 | -0.14 | 6/8 | stroke-like residual | 0.000 | 1.121-5.991 | 8/8 | 1.6e-04 |
| K5_var_none_image | (4) chain image, else A2 | -0.121 | -0.15 | 6/8 | stroke-like residual | 0.000 | 1.111-6.128 | 8/8 | 1.6e-04 |
| K6_var_none_lane | (4) chain lane, else A2 | -0.102 | -0.09 | 5/8 | stroke-like residual | 0.000 | 1.110-5.604 | 8/8 | 1.6e-04 |
| F3_S0_smallpaint_K0zero | (4) smallpaint with K0 = 0 | -0.204 | 0.02 | 3/8 | grain-like | 0.000 | 0.000-1.966 | 8/8 | 1.6e-04 |

Single-seed images: `diag_montage1.png` (S0, A2_var_none, A1_var_perdim, C0 / K3, K1, B6, H_hash) and `diag_montage2.png`
(A3, B4, D19, D16 / B1, F2, B5, B7); a crop of the box, sRGB, linear x1.

**Glossy variant of the box** (Glossy GGX 0.5; Cycles = 8 renders of this scene). The Painterly smallpaint reference is unusable
here: `bounce = smallpaint` turns a GGX lobe into a perfect mirror, and the image is nearly black. So the stroke test is not run,
only the row-lock rule against the Cycles grain.

| variant | change | rho_row | aniso | row-locked | ratio to Cycles | Holm-rejected keys | min p |
|---|---|---|---|---|---|---|---|
| S0 | bounce = smallpaint (GGX is a mirror lobe there: image nearly black) | 1.000 | 3.95 | True | 0.000-0.802 | 8/8 | 1.6e-04 |
| H_hash | hashed u (grain control) | 0.000 | -0.00 | False | 0.998-1.004 | 0/8 | 3.0e-01 |
| C0 | current draw | 0.016 | 0.97 | True | 0.979-1.023 | 0/8 | 3.1e-01 |
| A3_fixed_none | no shift | -0.009 | 1.01 | True | 0.604-2.158 | 8/8 | 1.6e-04 |
| A1_var_perdim | variable stride (K does not advance for a mirror lobe: degenerate, see text) | -0.048 | 0.16 | True | 0.027-0.051 | 8/8 | 1.6e-04 |
| A2_var_none | variable stride, no shift (degenerate, see text) | 0.042 | -0.02 | False | 0.013-0.081 | 8/8 | 1.6e-04 |

**What each ingredient does.**

1. *Stride.* Fixed stride 20 = 4 x 5: the two low bits of `K0 + 20 col + depth + 1` do not change along the row, so the high digits
   of `vdc` (bit 0 is the 0.5 digit, bit 1 the 0.25 digit) do not either. Every pixel of a row-pass draws its `u` from the same
   quarter-interval, shifted by the pass shift: one narrow band of directions for the whole row, a new band for the next row (K0 hash)
   and the next pass. That is the streak. The dose-response is in the table: stride 16 gives `aniso` 5.3 (`rho_row` 0.30), 32 gives 7.1
   (0.53), 20 gives 1.5 (0.04), 19 and 21 give -0.13 (-0.01, grain). The number of constant low bits sets the strength, and an odd
   stride has none and is unbiased (ratio 0.979-1.032, 0/8 rejected). With the per-row K0 removed (K3) the band is the same for every
   row: vertical streaks (`aniso` -7.4). The image chain (K1; stride 20 W per row, a multiple of 16) is column-locked too (-3.9).
   The lane chain is a row chain with shorter chains (K2, 0.55). F on or off does not change the streaks (1.49 vs 1.67) or the bias.
   With the variable stride no lattice is fixed and no row-lock appears (A1 -0.09, A2 -0.15). The streak is a property of the
   regular stride, not of the shift.
2. *Shifts and u2.* Dimensions 0 and 1 both read the same `x = vdc(k_f)`. A shift per dimension makes `(u1, u2) = (x + a0, x + a1)`
   independent and uniform over the shifts, for any fixed `x` (a diagonal line on the torus at a random offset); the shift per depth
   makes the depths independent as well. With one shared shift (B1, B7) `u1 = u2` is a one-dimensional curve and the estimate is
   the curve's: ratios 0.42-1.47 (B1) and 0.54-1.51 (B7), seed variance 0.22-0.25 of the grain (smooth smears in
   `diag_montage2.png`). With no shift (A3) the depths share one K0, so their `x` are lattice-correlated (`vdc(k)` and `vdc(k+1)`
   differ by about 0.5): ratio 0.84-1.50. A second independent coordinate (u2 = base 3) removes the row-lock even at stride 20
   (B4: `aniso` 0.08, unbiased 0.977-1.005, 0/8 rejected), but the result is grain: 3/8 inside, seed variance 0.99.
3. *Spiral frame F.* It rotates the curve. F off changes C0's `aniso` from 1.49 to 1.67 and its ratios from 0.973-1.010 to
   0.936-1.014 (min p 0.086, none rejected). On the smallpaint-like draw it changes the smears' shape (F2 vs A2, 3/8 vs 5/8 inside).
   F is not what makes strokes or streaks.
4. *Chain and K0.* With the variable stride, K0 = 0 (K4), the image chain (K5) and the lane chain (K6) keep the stroke-like residual
   (6/8, 6/8, 5/8): the stroke signature does not depend on the chain. With the fixed stride the chain decides the direction of the
   locking (row, column, lane above). Smallpaint itself with K0 = 0 (F3) loses its mask (2% of the pixels) and its `rho_row` goes to
   -0.20.
5. *Lambert vs glossy.* On the glossy box the current draw is row-locked as on Lambert (`aniso` 0.97 against 1.49) and still
   unbiased (0.979-1.023, 0/8 rejected); no shift is biased (0.60-2.16); the hash is grain. The variable stride cannot be tested on
   glossy lobes: a GGX lobe is a mirror lobe, K does not advance for mirror and glass lobes (SPEC §6), so `k_f = K` is the same for every pixel of
   the row-pass and the render collapses (ratio 0.03; this is a degenerate variant, not a measurement of the idea). In smallpaint
   the glossy lobe has no draw at all. So "variable consumption" is not defined for glossy closures; a new draw has to say what
   advances there.

**Mechanism of the strokes.** Two layers, from different ingredients.
- *The image.* In `bounce = smallpaint` and in every variant with `u1 = u2`, the bounce directions of a pass lie on one curve (the
  spiral `s(x) = (r cos 2 pi x, r sin 2 pi x, z(x))`). With K0 random, `x` is uniform, so the pass average converges to the line
  integral of the radiance along that curve: a deterministic function of the surface point. It jumps where the curve starts to
  see the light or the box, i.e. along the geometry, and it has almost no seed noise (seed variance 0.000 of the grain's for S0,
  A2, A3, K4-K6, F2). These are the strokes in the mean image of `painterly-smallpaint` and of A2 and A3 in the montages. They are a
  bias (A2 1.11-6.1, S0 0-1.9), because Cycles's expectation is the 2-D integral. The unbiased draws (a shift per dimension, or an
  independent second coordinate) have no such structure.
- *The residual.* With variable consumption K advances by the number of draws `n` that a path used. Over a patch of surface where
  every path has the same length, `x_i = vdc(K0 + n i)`: a fixed arithmetic progression, with a fixed relation between neighbours (for
  odd `n` consecutive `vdc` values alternate between the halves, so the lag-1 correlation is negative: -0.10 to -0.17 on the box,
  -0.17 to -0.18 on three showcase scenes, 022's finding). The relation changes where `n` changes, which is where the geometry, the
  light's visibility or the surface type changes. So the correlation is coupled to the scene. With the fixed stride the relation is
  the same everywhere (one lattice for any scene), which is why it is row-locked and blind to geometry. The stroke-like residual
  variants (A2, K4-K6) match smallpaint on `rho_row`, `aniso`, `orient_R`, `len_major` and `elong`, and miss `horiz_frac` and
  `edge_align` (and `coh_mean` in A2 and K6), on the 6% of the frame that S0 has.
- Both are needed for the full look. A variable stride without `u1 = u2` (B5, B6, D20_var_perdim_b3, A1) has no strokes (grain-like,
  seed variance 0.9-1.0). `u1 = u2` with the fixed stride (A3, B1) has the smears, but along the row and not coupled to the
  geometry. The residual metric does not see those smears (1/8 inside) because they live in the mean image.

**Mechanism of the bias.** Each shift is shared by all pixels of a pass. For the estimate to be unbiased it must be independent of
the `x` it is added to (then `frac(x + a)` is uniform for any `x`), and the `x` of different depths and dimensions must not be tied.
What breaks that:
- *No shift* (A3 0.84-1.50, B2 0.82-1.34, B3 0.96-1.06): the `x` of the successive depths of a path come from one K0 and are tied.
- *One shift for both dimensions* (B1, B7, 0.42-1.51): `u1 = u2`, a curve instead of the square.
- *Variable stride* (A1: 1.002-1.188, red.r and green.g Holm-rejected, boxes 1.13-1.19; D20_var_perdim_b3: 1.025-1.124, 6/8 rejected,
  so an independent second coordinate does not cure it): K at pixel i is K0 plus the sum of the draws consumed by the pixels before
  it in the row, and each of those path lengths depends on the shifted draws `frac(vdc(K) + a)` of the same pass. So K at pixel i is
  not independent of `a`, the map from K0 to K at pixel i is not measure-preserving (several K0 lead to the same K), and
  `frac(vdc(K) + a)` is no longer uniform. This is why 015 found the shift without the fixed stride biased by 1.03-1.17 (its V2; here
  A1 1.002-1.188 on the same kind of keys: the coloured walls and the boxes, not the white). The fixed stride makes `k_f` a function
  of (row, col, pass, depth) alone, so independent of the shifts, and every draw is uniform and independent: C0 0.973-1.010, 0/8
  rejected (min p 0.096).
- Without the shift the variable stride is far worse (A2: boxes 5.1-6.1, the rest 1.1-1.9): the feedback has no random shift to wash
  it out.
- `toy_stride.py` shows the mechanism in isolation: a 3-bounce path ends when u < 0.3, so P(hit) is exactly 0.657; 200,000 rows;
  the pixel index is the position in the row. Fixed stride, no shift: 0.801 at every pixel (tied depths). Fixed stride, shift per
  depth: 0.657, 0.656, 0.657 (pixels 1, 10, 59). Variable stride, no shift: 0.448, 0.752, 0.451 (a different bias at every
  pixel, the coupling). Variable stride with a shift: 0.665, 0.650, 0.638 (small, drifting with the pixel index, the order of the
  Cornell 1.00-1.19).

**Consequences for the design.**
- Cheap cures for the streaks that keep the expectation: an odd stride (D19, D21: `aniso` -0.13, 0/8 rejected) or an independent
  second coordinate (B4). Both give grain, not strokes.
- Strokes and the Cycles expectation conflict inside this family. The strokes of the image come from a one-dimensional set of
  directions (a bias by construction). The residual signature of smallpaint comes from K coupled to path length, which biases the
  estimate unless the shifts are independent of it. No variant here has at least 5/8 statistics inside smallpaint's intervals and a
  ratio inside Cycles's: A2 and K4-K6 are 1.1-6.1, and the unbiased ones are grain or streaks.
- A candidate worth testing next (not tested here): a stride that depends on the geometry but not on the shifted draws, for example
  consumption counted from an unshifted pilot path of the same pixel (or from the previous pass), so that `k_f` is independent of `a`
  and the neighbours' relation still changes where the geometry does. That keeps the independence argument and the variable-stride
  coupling. Whether it gives the stroke look in the residual, and whether the mean image gets strokes at all without `u1 = u2`, is open.

**Limits.** 8 seeds and 64 passes (min attainable p 1.6e-4). One scene for the stride, shift, frame and chain grid, and the glossy box
only for ingredient 5. S0's intervals come from 6% of the frame, so "inside" for the Cornell stroke variants is weaker than on the
showcase scenes (and `edge_align` depends on the geometry image). "Row-locked" for `aniso` < 0.6 is at the edge of the grain's
interval. Leave-one-out residuals within an ensemble are not independent. A1 is compared with 015's numbers, not with a re-run of
its patch. The glossy variable stride is degenerate (above). The seed-variance column is a median over the lit pixels and depends on
the pixels that Cycles lights.

## Conclusion

The metric separates the three classes in every scene on the statistics `rho_row`, `aniso`, `coh_mean`, `horiz_frac`,
`edge_align` and `len_major` (Holm-rejected in at least 3 of 3 pairs where listed above), and the verdict code accepts
smallpaint halves and rejects both streaks and grain. Findings that change the design question:
1. A stroke-like draw must be compared to smallpaint on the same scene; there is no scene-independent number. Its
   fingerprint is a negative or small row lag-1 correlation with orientation set by the scene, not a positive one.
2. The row-locked test is simple and clean: `aniso` of streaks is 2-30x smallpaint's.
3. Limits: 8 or 12 seeds, one residual definition, tile counts of 9-144, leave-one-out dependence, 64 passes only,
   Cornell V0 measured on 6% of the frame, and `edge_align` is scene-geometry-coupled. Orientation variation (H3) did
   not separate strokes from streaks and should not be used as a criterion.
Use: `look_metric.py judge --reference 'SMALLPAINT*.npy' --candidate 'CAND*.npy' --geometry 'CYCLES*.npy'` (venv python,
`-I`, exit 0 = stroke-like and not row-locked), same scene, >= 3 seeds each, linear float32 `.npy` (H, W, 4).
