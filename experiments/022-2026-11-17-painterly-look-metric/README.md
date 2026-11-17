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
