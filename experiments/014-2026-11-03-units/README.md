# Experiment 014: the light and emission units against Cycles (EXP-UNITS)

Status: draft (round 3). The Background, Hypothesis and Method below are the round-1 text of commit 34e0101, restored unedited. The round-1 text was committed together with the round-1 results (34e0101), and the time of the renders cannot be dated from git, so "pre-registered before any render" is the author's claim, not a checked one. Four decision or text points changed after the round-1 data. Each change, with its verdict under the frozen rule and under the amended rule, is in "Post-data amendments" below.

## Background

**The question.** Painterly's film maps a radiance sum `L` to output as `L/255` (SPEC §8, `film.py:41-43`): `L = 255`
is white. A Blender scene is authored in Blender units, where 1.0 is white. SPEC §6 maps a light's power (W) and an
emitter's strength straight to smallpaint emission, and calls those mappings provisional. This experiment measures
the ratio `R = mean(Cycles) / mean(Painterly)` on three kinds of emitting scene, so that Opus can decide the mapping
from numbers. It recommends nothing.

**Painterly's side.**
- Emission: a hit adds `E · emission_gain` per channel (`src/painterly/kernel/integrator/path.h:118`, SPEC §6). The
  default `emission_gain` is 2.0 (`src/painterly/scene/integrator.cpp:67`).
- A miss adds the world radiance times `emission_gain` (`path.h:88-91`, SPEC §6).
- The film writes `L / passes / 255 · exposure` in `scene_linear` (`src/blender/addon/film.py`, `scene_linear`; SPEC §8).
- A Mesh emitter's material: the Emission node's `Color · Strength` becomes the emission (`sync/material.py`, the
  `EMISSION` branch of `_shader`).
- A point or spot light is a ghost sphere whose emission is `colour · energy · 2^exposure · emission_scale`, with lobe
  weight 0 (`sync/light.py`, `light_emission`, `_add_ghost_sphere`; SPEC §6). The sphere's radiance is therefore `P`,
  not normalised by its area.
- A diffuse bounce is `L += (cost · (L_child · color)) · diffuse_gain` with `cost = d·N` and `d = N + F·s` (SPEC §4,
  `painterly.cpp:205-211`). Its direction is not cosine-weighted, so the expected bounce need not equal Cycles' Lambert
  term. This is the first reason R on lit surfaces need not be constant (H2).

**Cycles' side (Cycles v5.2.2, `MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`).**
- A material's Emission node contributes `Color · Strength`: the closure weight is built from `color` and `strength`
  (`scene/shader_nodes.cpp:3056-3060` for the socket defaults, `:3072-3090` for `EmissionNode::compile`). The surface
  emission on a camera hit is `surface_shader_emission` (`kernel/integrator/surface_shader.h:1201-1206`).
- A light without a node tree gets an Emission shader of colour 1 and strength 1 (`blender/shader.cpp:1963-1964`).
  Its kernel strength is `colour · energy · 2^exposure` (`blender/light.cpp:58-59`, `kernel/light/sample.h:36,105`).
- A point light's evaluation factor is `invarea / π`, with `invarea = 1 / (4π r²)` when normalised (`scene/light.cpp:
  133-145`). Its radiance is therefore `P · colour / (4π² r²)`. With `use_soft_falloff` off (`blender/light.cpp:24`) the
  light is the sphere branch of `kernel/light/point.h:20-60`, which the formula below assumes.
- The world Background contributes `Color · Strength` (`scene/shader_nodes.cpp:3131-3140`).
- The film exposure defaults to 1.0 (`intern/cycles/blender/addon/properties.py:858-863`), and the Standard view
  transform with exposure 0 and gamma 1 is the identity on a float EXR.

**Why the observations are not yet explained.** A Cornell box with a strength-100 emitter renders well lit in Cycles and
nearly black in Painterly (`display_referred`). A 1000 W point light of radius 0.1 clips, and a 0.05 grey world is black.
These are the symptoms of the units, not of the look. Measuring the ratio separates the emission scale (H1, H4), the
lit-surface behaviour of the bounce (H2) and the point light's radius dependence (H3).

## Hypothesis

Notation: `R = mean(Cycles) / mean(Painterly)` per region and channel (`measure.py`). With Painterly's defaults,
`emission_gain = g = 2`, the expected emitter value is `255 / g = 127.5`.

**H1 (emitter, S1).** On the emitter's interior pixels, `R = 255 / emission_gain` exactly, up to the float32 storage of
Painterly's output.
- Derivation. Cycles: the emitter has colour 1 and strength 100 (`scene/shader_nodes.cpp:3072-3090`), and the camera
  sees its front face (normal `(0,0,-1)`, camera below; `kernel/integrator/surface_shader.h:1201-1206`), so the pixel
  is `100`. Painterly: a camera hit adds `E · g = 100 · 2 = 200` (`path.h:118`), and the film gives `200 / 255` (SPEC
  §8, `film.py`). So `R = 100 / (200 / 255) = 127.5 = 255 / g`.
- Rule. For each channel, `|R · g / 255 − 1| ≤ EXACT_BOUND = 4 · 2^-24 = 2^-22`. Painterly's output is one float32 cast
  of a float64 value (relative error ≤ 2^-24, one roundoff). Cycles' emitter pixel is one constant, and its float32
  path (sample average, pixel filter normalisation, EXR store) adds at most three roundings, so 4 roundings bound the
  chain. Bitwise equality is not attainable on float32 storage; this bound is the exact-equality rule. Supported iff every
  channel passes; otherwise refuted.

**H2 (lit surfaces, S1).** On the surfaces lit by the emitter (the regions `cornell_box`, `large_box`, `small_box`), R is
one constant across regions and channels, within the ensemble's spread.
- Derivation. If Painterly's bounce estimated Cycles' integral exactly, every contribution would be linear in
  `E · g` with the same unit as H1, so R would equal `255 / g` everywhere. Two things could break that. The
  smallpaint bounce is not cosine-weighted (SPEC §4), so its expectation can differ from Lambert's by a
  geometry-dependent factor. And the regions have different albedos. This hypothesis claims only that any such factor
  does not vary across these regions and channels.
- Rule. Let each (region, channel) have its 99 % prediction interval `[lo, hi]` over the eight Painterly seeds
  (`ensemble.prediction_interval`, alpha = `ensemble.DEFAULT_ALPHA`). Supported iff one value lies in every interval,
  i.e. `max lo ≤ min hi`. The README reports the common interval relative to `255 / g`. Refuted otherwise.

**H3 (point light radius, S2).** Across radii at the same power, `R` scales as `1/r²`, with ratio `(r_b / r_a)²`
between the small radius `r_a = 0.1` and the large `r_b = 10`, which is `10⁴`. The rival is `1`.
- Derivation. Cycles' sphere light has radiance `L_c = P / (4π² r²)` (derivation in Background), so its irradiance at
  distance `d` is `E_c = L_c · π (r/d)² cos θ = P cos θ / (4π d²)`, independent of `r`. Painterly's ghost sphere emits
  radiance `P · g` (SPEC §6, no area normalisation), so its irradiance is `E_p = P · g · π (r/d)² cos θ · B`, where `B` is
  Painterly's bounce bias relative to the rendering equation (unknown, and taken as radius-independent). Hence
  `R ∝ E_c / E_p ∝ 1/r²`, and the unknown `B` cancels in the ratio of two radii. The rival, that both sides scale alike,
  gives ratio 1.
- Rule. For each surface region, channel and power, `Q_j = R_a,j / R_b,j` is taken per Painterly seed `j`, with its 99 %
  prediction interval. Cell verdict: *supported* if `10⁴` lies in the interval and `1` does not; *refuted* if `1` lies in
  it and `10⁴` does not; otherwise *undecided*. H3 is supported iff every cell with ghost lights on is supported, refuted
  iff every such cell is refuted, otherwise undecided. Ghost lights off is reported, not decided.
- Known limitation. Painterly has no next-event estimation, so a sphere of radius 0.1 at about 200 units is hit with
  probability of order `10⁻⁵` per bounce. Its intervals may be wide, and then H3 is undecided. That is a result, not a
  reason to change the rule.

**H4 (world, S3).** On the world-visible pixels (object id `−1`, the camera ray misses), `R = 255 / emission_gain`
exactly, under the same rule as H1.
- Derivation. Cycles: the Background gives `Color · Strength` = the world's `0.0509… · 1.0` on a miss
  (`scene/shader_nodes.cpp:3131-3140`). Painterly: a miss adds `W · g` (`path.h:88-91`), and the film gives `W · g / 255`.
  So `R = 255 / g`.
- Rule. The H1 rule, on the interior background pixels. Undecided if there are none.

**Also reported, not decided.** The power linearity of S2 (`R` at 1000 W against 120 W at the same radius, expected 1),
the ghost-off S2 renders, and S1 and S3 surfaces with their Cycles noise. S4 is the scale anchor: the existing
parity tests of `tests/blender_it/test_reference_blend.py` must still pass, which is recorded as `anchor.json`.

## Method

**Inputs.** Two `.blend` files, not in git, read from the main checkout by `run.sh`, which checks their SHA-256 before
anything else: `Cycles.blend` (Cornell box, `b4164de…`, Apache-2.0,
`f29e06f2…655862`) and `tests/indirect-lighting.blend` (`90ac4d6c…8f40f85`). They are opened with
`blender -b --factory-startup --disable-autoexec` and never saved over.

**Scripts (all committed here).**
- `exp_config.py`: every pre-registered constant.
- `build_scenes.py` (Blender): builds the scenes into `out/scenes/`, with no hand edits.
- `render_cycles.py` (Blender): Cycles renders, one float32 array per seed.
- `render_painterly.py` (Blender, with the installed extension): Painterly renders, plus the core's primary-hit
  `object_id`.
- `measure.py` (Python, JAX ensemble statistics): R, the spreads and the decisions. Writes `results.json`.
- `run.sh`: the whole pipeline, plus the S4 anchor.

**Scenes.**
- S1: the Cornell box as it is, with the emitter's Emission colour set to white in both engines. The Blackbody node that
  drove the colour (6500 K) is removed; the strength stays 100. The camera is the file's.
- S2 (4 variants): S1 with the emitter's material replaced by a black Diffuse BSDF, and a white point light at the
  emitter's centre, radius `r ∈ {0.1, 10}` and power `P ∈ {120, 1000}` W. `use_soft_falloff` is off (a sphere light).
  The emitter's geometry stays. Painterly is rendered with ghost lights on and off.
- S3: the `indirect-lighting.blend` scene with its point light removed, so only its world (constant `0.0509…`, strength 1)
  lights it. Its surfaces are Principled BSDFs or have no material; Painterly's Principled mapping has no dielectric
  specular, so S3's surface R is confounded and only its background is decided (H4).
- S4: the `make reference-blend` scene, through the anchor tests.

**Settings.** Both engines render 256 × 256 at 100 %.
- Cycles: CPU, 4 threads, 1024 samples, 4 seeds (1–4), pixel filter BOX of width 1 px, no adaptive sampling, no
  denoising, no sample clamping. The file's bounce limits (128) are kept, so truncation does not enter. View
  transform Standard, look None, exposure 0, gamma 1, film exposure 1.0.
- Painterly: through the extension, output mode `scene_linear`, exposure 1, chain `row` (the Blender default, SPEC §3),
  64 passes, 8 seeds (1–8), 4 threads. Ghost lights on (default) for S1 and S3; on and off for S2. Every other knob is at
  its default, so `emission_gain = 2`, `diffuse_gain = 1`, `emission_scale = 1`.
- The pass count and the sample count are modest because the machine is shared. The Painterly seeds set the ensemble
  spread, and the four Cycles seeds set Cycles' own noise, which is reported.

**Regions.** Each region is an object, by Painterly's `object_id` (the core's primary hit at the pixel centre), with the
background as `−1`. A pixel is interior if its 3 × 3 neighbourhood lies in the image and holds its own id. R is computed
over interior pixels only, for each channel. Both engines' images are flipped to the core's row order before masking.

**Statistics.** Per (scene, region, channel): `C̄` = the mean over the four Cycles seeds of the region means; `P_j` = the
region mean of Painterly seed `j`; `R = C̄ / mean_j P_j`; `R_j = C̄ / P_j`; the spread is the 99 % prediction interval of
the `R_j` (`ensemble.prediction_interval`); Cycles' noise is the relative sd of its four seed means. No other statistic
or threshold is used.

**Run.** `make extension reference-blend` (host `make.sh`), then `experiments/014-2026-11-03-units/run.sh`.

**Pre-registration.** The Hypothesis and Method sections, and `exp_config.py`, `build_scenes.py`, `render_cycles.py`,
`render_painterly.py` and `measure.py`, were written before any render of this experiment. The scene builder was run once
to check the input hashes and the structure of the scenes (no renders). The freeze time is recorded in the report.

## Post-data amendments

Everything above this heading is the round-1 text, unedited. The items below were made after the round-1 data. For each
one the verdict is stated under the frozen rule (the text above, as written) and under the amended rule (what this
commit's `measure.py` computes). A verdict changes only where both columns say so. Results and Conclusion below use the
amended rule's output (`results.json`) and report the frozen verdict next to it.

**A1. Emitter and world rule: tolerance replaced by exact equality (H1, H4).**
- Frozen (H1 rule, above): `|R · g / 255 − 1| ≤ 2^-22`.
- Amended: every stored float32 value must equal the expected float32 value exactly (`exp_config.py`: `EXACT_BOUND`
  removed; `measure.py`: `h1_block` and the H4 block). The item registers exact equality.
- Why: the round-1 bound was a count of four roundings that was asserted, not derived, and it missed the summation over
  1024 Cycles samples (see A8 for the observation).
- Verdicts. H1: frozen supported (`|R · g/255 − 1| = 1.6e-8` against 2.4e-7); amended supported (0 mismatched values
  in 8 Painterly seeds and 4 Cycles seeds). H4: frozen refuted (`|R · g/255 − 1| = 5.96e-6` against 2.4e-7, where
  `R = 127.50076` and `g = 2`); amended refuted (Cycles' stored value is 5.96e-6 relative above
  `float32(0.05087608844041824)`). The round-1 text's "5.98e-6" matches no stored value; `results.json` has 5.96e-6
  (`= 100 · 2^-24`), and the two round-1 values are not compared again here.

**A2. H2: the statistic and the undefined-interval branch.**
- Frozen (H2 rule, above): supported iff one value lies in every interval; "refuted otherwise". The text does not say
  what happens when an interval is undefined. `small_box` has a Painterly mean of exactly 0, so its interval is undefined.
- Round 1 and round 2 `measure.py`: verdict `undecided` when any interval is undefined (`h2_block`). Round 1 claimed this
  branch was in the script before any render. Git cannot show that (A7).
- Round 2 adds `defined_intervals_intersection` = `[758643.2, 68.94]` (the largest lower bound and the smallest upper
  bound over the defined cornell_box and large_box intervals, R, G and B). It is empty, so the frozen text's literal
  reading gives `refuted`. The stored field is `registered_outcome_on_defined_intervals`.
- Verdict. Frozen literal reading: refuted. Amended (the script that was run, `results.json` `hypotheses.H2.verdict`):
  `undecided`. This README reports `undecided` as H2's verdict. The two readings differ only in how the undefined
  interval is treated, and Opus decides which reading governs. No rule has been changed to make the refutation the verdict.

**A3. H3: ghost-off setting.**
- Frozen: the S2 ghost-on cells decide H3; "Ghost lights off is reported, not decided."
- Amended: the ghost-on rule is unchanged, and the same cell rule is also applied to the ghost-off cells, reported as
  `hypotheses.H3.ghost_off` beside the ghost-on verdict. The item asks for
  `ghost_lights = False` on S2, and the frozen script's decisive setting was ghost-on (the item's departure is recorded
  here, and the text was fixed before any render).
- Verdicts. Frozen: undecided (ghost-off not decided). Amended: undecided for ghost on (18 of 18 cells) and undecided for
  ghost off (18 of 18 cells, undefined ratios). Under both rules H3 is undecided.

**A4. H3's derivation and the scene scale (a correction of text; no rule and no verdict changes).**
- Frozen derivation: Painterly's ghost sphere is treated as a sphere whose hit probability scales with its solid angle, so
  its irradiance `∝ r²`. That premise does not describe smallpaint's test. SPEC §4 (`docs/spec.md:113-121`) says that
  `d = N + F·s` is not normalised and that `cost` uses the unnormalised `d`. SPEC §5 (`docs/spec.md:130-147`) says that for
  `|d| = L` the ghost test hits the sphere centred at `o + L²(c − o)` with radius `L · sqrt((L² − 1)|o − c|² + r²)`, not
  the sphere of radius `r` at `c`. The Cycles sphere sampling used in the derivation is the outside branch, `d > r`
  (`intern/cycles/kernel/light/point.h:37-38`); the derivation's solid-angle argument is not the mechanism of Painterly's test.
- Candidate mechanism, to test and not identified here: in SPEC §5's form, for `L ≠ 1` the hit sphere's radius is
  dominated by `L · sqrt((L² − 1))|o − c|`, and `r` enters only as `r²` inside the root. When `|o − c|² ≫ r²`, the hit set
  barely depends on `r`. This is what the ghost-on renders show (Painterly's cornell_box mean is 0.171612 at `r = 0.1` and
  0.171652 at `r = 10`). It is an observation to test, not a result.
- Scene scale (frozen text said "about 200 units"; wrong). `blender -b --factory-startup` on `Cycles.blend`, read only:
  cornell_box spans `[-556.0, 0.0, 0.0]` to `[0.0, 559.2, 548.8]`; the emitter (`Light`) is a quad at `z = 547.8`, and its
  centre `(−278, 279.5, 547.8)` is the point light's position. So the scene is about 556 × 559 × 549 units. The ceiling is
  1 unit above the light and the floor about 548 units below it. `r = 10` therefore penetrates the ceiling (noted in
  Results). The hit probability of order `10⁻⁵` in the frozen Known limitation was not computed and is withdrawn.
- Verdict. Unchanged: H3 undecided under both rules.

**A5. Round-2 observation added to H4 (not a verdict).** `hypotheses.H4.observation_sequential_float32_sum`: adding the
colour 1024 times in float32 and dividing by 1024 gives float32 `0.050876394`, the same as Cycles' stored value. The
excess is consistent with float32 accumulation in Cycles. This was not checked against Cycles' accumulation code.

**A6. Changes that do not affect any verdict.**
- (a) Round 1: `measure.py` read object ids from `out/<scene>` instead of `out/painterly/<scene>`, and stopped at load.
  The path was fixed before any decision; no decision logic changed. The renders were not re-rendered for it.
- (b) Round 2: `build_scenes.py` writes the world's Background colour and strength to `out/structure.json`, so H4's
  expected value is read from a committed output. No scene is changed.
- (c) Round 2: the H1/H4 rule label in `measure.py` was shortened and the file line-wrapped for ruff after the final
  round-2 run. The only change in `results.json` was the H1 `rule` field.
- (d) The round-1 diagnostic of passes against time was not committed and is removed from Results.

**A7. The pre-registration record.** Round 1's text (34e0101) was reachable only through the reflog after the round-2
amend. This commit has 34e0101 as a second parent, so `git merge-base --is-ancestor 34e0101 HEAD` holds, and the frozen
text is in the branch's history. The commit time of 34e0101 is a commit time, not a render time. The round-1 claim that
the H2 undefined-interval branch predates the renders cannot be checked, and it is withdrawn.

**A8. Reproduction.** Round 3 reran `run.sh` end to end on this commit (after `make.sh extension reference-blend`). The
result is compared field by field with the committed `results.json` in Results, under "Reproduction".

## Results

All numbers come from `results.json`, written by `measure.py` from the renders of `run.sh`. The per-region tables are
generated by `tables.py` (`tables.md`, reproduced below). Command: `<venv python> -P -s tables.py results.json`.

**Run.** The round-1 `run.sh` stopped at the `measure.py` load (A6a), and its renders were used for the first
measurement. The round-2 changes (A1 to A6) were then measured on those renders. Round 3 reran `run.sh` end to end on
this commit (A8); the numbers below are from `results.json` as committed, and the rerun is compared under Reproduction.

**Setting facts.** Painterly used 64 passes, the `row` chain and 8 seeds, as configured. Every Painterly render of the run
took about 0.1 s (`out/painterly/` timings, `out/timings.txt`). That is faster than experiment 010's recorded rate and is
not explained here. The round-1 diagnostic of passes against time was not committed and is not used. The S1 emitter's
interior pixels are exactly float32(200/255) in Painterly and exactly 100 in Cycles, on every seed.

**Scene facts.** Interior pixels per region (`results.json`, `scenes.*.interior_pixels`): S1 emitter 286, background 1912,
`cornell_box` 47865, `large_box` 6088, `small_box` 4977; S3 `Suzanne` 24814, background 37795. S1's Cycles surfaces lie
between 0.088 and 0.303 (the emitter's 100 is the source), and its Painterly surfaces are far below them (see below).

**R per region and channel, S1 (ghost on).** Ensemble R over 8 Painterly seeds, per-seed sd, 99 % prediction interval (PI).

| region | R (R, G, B) | per-seed sd (R, G, B) | 99 % PI (R) | Painterly mean (R) | Cycles mean (R) |
|---|---|---|---|---|---|
| `Light` (emitter) | 127.5, 127.5, 127.5 | 0, 0, 0 | [127.5, 127.5] | 0.784314 | 100 |
| `cornell_box` | 94.82, 97.10, 67.91 | 0.316, 0.297, 0.279 | [93.65, 96.00] | 0.00303 | 0.287 |
| `large_box` | 2.81e6, 2.53e6, 2.14e6 | 5.78e5, 5.19e5, 4.41e5 | [7.59e5, 5.05e6] | 7.03e-8 | 0.197 |
| `small_box` | undef (Painterly mean exactly 0) | undef | undef | 0 | 0.0995 |
| `background` | undef (both 0) | undef | undef | 0 | 0 |

**S3 (indirect-lighting, world only).** `background` R = 127.5008 (PI [127.50076, 127.50076]), Cycles 0.0508764 against
Painterly 0.000399028. `Suzanne` R = 90.2986 for all three channels (PI [90.283, 90.314]), Painterly 4.44e-4, Cycles 0.0401.

**S2 (point light, 4 scenes, ghost on and off).** The Cycles surfaces are nearly black (cornell_box G 3.29e-6 at 120 W and 2.74e-5 at 1000 W, scaling linearly with
power), and the Painterly ghost-on surfaces are about 0.17 (cornell_box at 120 W) and 1.43 (at 1000 W). R on those cells is
about 2e-5, so the two engines differ by roughly five orders of magnitude on S2 at these units. Full values are in the
tables. Two observations on the ghost-on cells:
- Painterly's cornell_box mean at r = 0.1 and at r = 10 (120 W) is 0.171612 and 0.171652, a ratio of 0.99977.
- The Cycles means at the two radii differ by about 7 % (the ratio of R across radii is 0.89 to 0.93 on cornell_box and
  0.75 to 0.83 on large_box). The r = 10 sphere penetrates the room below the ceiling, so its geometry is not a point.

Ratio `Q = R(r = 0.1) / R(r = 10)` per cell (ensemble value, 99 % PI): cornell_box R 0.932, PI [0.93077, 0.93288];
large_box R 0.827, PI [0.82544, 0.82771]; small_box R 0.945, PI [0.94435, 0.94587]. The predicted 10⁴ lies outside every cell.
The power check (1000 W against 120 W at fixed r) gives ratios of 1.0000000 to 1e-7, so the two Cycles and Painterly power
scalings agree.

**Ghost lights off (S2, reported only).** Painterly's sphere blocks light at r = 10 (cornell_box mean 0.000175 at 120 W) and
is not hit at r = 0.1 (0). Cycles' surfaces are nearly zero at these units, so the ratios are dominated by zeros.

**H3 verdicts (`results.json`, `hypotheses.H3`).** Ghost on: 18 of 18 cells undecided. Ghost off (the item's setting): 18 of 18 cells undecided, all with an undefined ratio (Painterly's mean is exactly 0 at r = 0.1 on every surface region). No ghost-on or ghost-off interval contains 1 or 10⁴.

**Anchor (S4).** `tests/blender_it/test_reference_blend.py -m slow`: 2 passed in 17.02 s in the final run (54.51 s in round 1)
(`out/anchor.json`, `out/anchor.log`).

**Noise.** Cycles' own relative sd across its four seeds is 1e-4 to 6e-4 on every region. Painterly's spread over its 8
seeds is about 0.3 % of R on `cornell_box` and about 20 % on `large_box`.

**Full tables** (`tables.md`):

| scene | ghost | region | ch | R | per-seed sd | 99% PI | Cycles rel sd | Painterly mean | Cycles mean |
|---|---|---|---|---|---|---|---|---|---|
| s1 | on | Light | R | 127.5 | 0 | [127.5, 127.5] | 0 | 0.784314 | 100 |
| s1 | on | Light | G | 127.5 | 0 | [127.5, 127.5] | 0 | 0.784314 | 100 |
| s1 | on | Light | B | 127.5 | 0 | [127.5, 127.5] | 0 | 0.784314 | 100 |
| s1 | on | background | R | undef | undef | undef | undef | 0 | 0 |
| s1 | on | background | G | undef | undef | undef | undef | 0 | 0 |
| s1 | on | background | B | undef | undef | undef | undef | 0 | 0 |
| s1 | on | cornell_box | R | 94.8249 | 0.315972 | [93.653, 95.9987] | 0.00013773 | 0.00303094 | 0.287408 |
| s1 | on | cornell_box | G | 97.0989 | 0.297376 | [95.9959, 98.2035] | 0.000133109 | 0.00312364 | 0.303302 |
| s1 | on | cornell_box | B | 67.9078 | 0.278584 | [66.8747, 68.9428] | 0.000133942 | 0.0024105 | 0.163692 |
| s1 | on | large_box | R | 2.8096e+06 | 577886 | [758643, 5.0486e+06] | 9.16794e-05 | 7.02818e-08 | 0.197464 |
| s1 | on | large_box | G | 2.52557e+06 | 518841 | [684019, 4.53565e+06] | 0.000204192 | 7.03755e-08 | 0.177738 |
| s1 | on | large_box | B | 2.14418e+06 | 441019 | [578966, 3.85288e+06] | 0.000142114 | 7.02818e-08 | 0.150697 |
| s1 | on | small_box | R | undef | undef | undef | 0.000399529 | 0 | 0.099533 |
| s1 | on | small_box | G | undef | undef | undef | 0.000493575 | 0 | 0.105593 |
| s1 | on | small_box | B | undef | undef | undef | 0.000466363 | 0 | 0.0877648 |
| s2_r0.1_p1000 | off | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | off | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | off | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | on | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | on | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | on | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | off | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | off | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | off | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | on | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | on | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | on | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p1000 | off | cornell_box | R | undef | undef | undef | 0.000148549 | 0 | 2.65105e-05 |
| s2_r0.1_p1000 | off | cornell_box | G | undef | undef | undef | 0.000120568 | 0 | 2.74326e-05 |
| s2_r0.1_p1000 | off | cornell_box | B | undef | undef | undef | 0.000236324 | 0 | 1.46327e-05 |
| s2_r0.1_p1000 | on | cornell_box | R | 1.58215e-05 | 7.60546e-09 | [1.57933e-05, 1.58497e-05] | 0.000148549 | 1.6756 | 2.65105e-05 |
| s2_r0.1_p1000 | on | cornell_box | G | 1.91823e-05 | 7.4159e-09 | [1.91548e-05, 1.92098e-05] | 0.000120568 | 1.4301 | 2.74326e-05 |
| s2_r0.1_p1000 | on | cornell_box | B | 1.48253e-05 | 8.22516e-09 | [1.47947e-05, 1.48558e-05] | 0.000236324 | 0.987007 | 1.46327e-05 |
| s2_r0.1_p1000 | off | large_box | R | undef | undef | undef | 0.00018909 | 0 | 9.50132e-06 |
| s2_r0.1_p1000 | off | large_box | G | undef | undef | undef | 0.000275972 | 0 | 8.29524e-06 |
| s2_r0.1_p1000 | off | large_box | B | undef | undef | undef | 0.000256334 | 0 | 5.82641e-06 |
| s2_r0.1_p1000 | on | large_box | R | 6.9274e-06 | 4.96356e-09 | [6.90898e-06, 6.94583e-06] | 0.00018909 | 1.37156 | 9.50132e-06 |
| s2_r0.1_p1000 | on | large_box | G | 1.54067e-05 | 2.6984e-08 | [1.53066e-05, 1.55069e-05] | 0.000275972 | 0.538418 | 8.29524e-06 |
| s2_r0.1_p1000 | on | large_box | B | 1.08323e-05 | 1.88746e-08 | [1.07622e-05, 1.09023e-05] | 0.000256334 | 0.537876 | 5.82641e-06 |
| s2_r0.1_p1000 | off | small_box | R | undef | undef | undef | 0.000467999 | 0 | 6.19012e-06 |
| s2_r0.1_p1000 | off | small_box | G | undef | undef | undef | 0.000487361 | 0 | 6.53303e-06 |
| s2_r0.1_p1000 | off | small_box | B | undef | undef | undef | 0.000534494 | 0 | 5.23141e-06 |
| s2_r0.1_p1000 | on | small_box | R | 2.16835e-05 | 2.76042e-08 | [2.15811e-05, 2.1786e-05] | 0.000467999 | 0.285475 | 6.19012e-06 |
| s2_r0.1_p1000 | on | small_box | G | 2.01394e-05 | 3.4275e-08 | [2.00122e-05, 2.02667e-05] | 0.000487361 | 0.32439 | 6.53303e-06 |
| s2_r0.1_p1000 | on | small_box | B | 1.83253e-05 | 2.33289e-08 | [1.82387e-05, 1.84119e-05] | 0.000534494 | 0.285475 | 5.23141e-06 |
| s2_r0.1_p120 | off | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | off | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | off | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | on | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | on | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | on | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | off | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | off | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | off | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | on | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | on | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | on | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r0.1_p120 | off | cornell_box | R | undef | undef | undef | 0.000148546 | 0 | 3.18126e-06 |
| s2_r0.1_p120 | off | cornell_box | G | undef | undef | undef | 0.000120567 | 0 | 3.29192e-06 |
| s2_r0.1_p120 | off | cornell_box | B | undef | undef | undef | 0.000236321 | 0 | 1.75592e-06 |
| s2_r0.1_p120 | on | cornell_box | R | 1.58215e-05 | 7.60547e-09 | [1.57933e-05, 1.58497e-05] | 0.000148546 | 0.201072 | 3.18126e-06 |
| s2_r0.1_p120 | on | cornell_box | G | 1.91823e-05 | 7.4159e-09 | [1.91548e-05, 1.92098e-05] | 0.000120567 | 0.171612 | 3.29192e-06 |
| s2_r0.1_p120 | on | cornell_box | B | 1.48253e-05 | 8.22516e-09 | [1.47947e-05, 1.48558e-05] | 0.000236321 | 0.118441 | 1.75592e-06 |
| s2_r0.1_p120 | off | large_box | R | undef | undef | undef | 0.000189085 | 0 | 1.14016e-06 |
| s2_r0.1_p120 | off | large_box | G | undef | undef | undef | 0.000275974 | 0 | 9.95429e-07 |
| s2_r0.1_p120 | off | large_box | B | undef | undef | undef | 0.000256335 | 0 | 6.99169e-07 |
| s2_r0.1_p120 | on | large_box | R | 6.9274e-06 | 4.96356e-09 | [6.90898e-06, 6.94583e-06] | 0.000189085 | 0.164587 | 1.14016e-06 |
| s2_r0.1_p120 | on | large_box | G | 1.54067e-05 | 2.6984e-08 | [1.53066e-05, 1.55069e-05] | 0.000275974 | 0.0646102 | 9.95429e-07 |
| s2_r0.1_p120 | on | large_box | B | 1.08323e-05 | 1.88746e-08 | [1.07622e-05, 1.09023e-05] | 0.000256335 | 0.0645451 | 6.99169e-07 |
| s2_r0.1_p120 | off | small_box | R | undef | undef | undef | 0.000468058 | 0 | 7.42814e-07 |
| s2_r0.1_p120 | off | small_box | G | undef | undef | undef | 0.000487416 | 0 | 7.83963e-07 |
| s2_r0.1_p120 | off | small_box | B | undef | undef | undef | 0.000534572 | 0 | 6.27769e-07 |
| s2_r0.1_p120 | on | small_box | R | 2.16835e-05 | 2.76042e-08 | [2.15811e-05, 2.1786e-05] | 0.000468058 | 0.0342571 | 7.42814e-07 |
| s2_r0.1_p120 | on | small_box | G | 2.01394e-05 | 3.4275e-08 | [2.00122e-05, 2.02667e-05] | 0.000487416 | 0.0389268 | 7.83963e-07 |
| s2_r0.1_p120 | on | small_box | B | 1.83253e-05 | 2.33289e-08 | [1.82387e-05, 1.84119e-05] | 0.000534572 | 0.0342571 | 6.27769e-07 |
| s2_r10_p1000 | off | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | off | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | off | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | on | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | on | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | on | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | off | Point_r10_p1000 | R | 0 | 0 | [0, 0] | undef | 7.84314 | 0 |
| s2_r10_p1000 | off | Point_r10_p1000 | G | 0 | 0 | [0, 0] | undef | 7.84314 | 0 |
| s2_r10_p1000 | off | Point_r10_p1000 | B | 0 | 0 | [0, 0] | undef | 7.84314 | 0 |
| s2_r10_p1000 | on | Point_r10_p1000 | R | 0 | 0 | [0, 0] | undef | 7.84314 | 0 |
| s2_r10_p1000 | on | Point_r10_p1000 | G | 0 | 0 | [0, 0] | undef | 7.84314 | 0 |
| s2_r10_p1000 | on | Point_r10_p1000 | B | 0 | 0 | [0, 0] | undef | 7.84314 | 0 |
| s2_r10_p1000 | off | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | off | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | off | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | on | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | on | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | on | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p1000 | off | cornell_box | R | 0.0257423 | 0.000899491 | [0.0224313, 0.0291087] | 3.15345e-05 | 0.00110545 | 2.84568e-05 |
| s2_r10_p1000 | off | cornell_box | G | 0.0203314 | 0.000477557 | [0.0185685, 0.0221137] | 6.76133e-05 | 0.00145702 | 2.96232e-05 |
| s2_r10_p1000 | off | cornell_box | B | 0.0157065 | 0.00054019 | [0.0137176, 0.0177277] | 2.99613e-05 | 0.0010465 | 1.64368e-05 |
| s2_r10_p1000 | on | cornell_box | R | 1.6979e-05 | 7.31798e-09 | [1.69519e-05, 1.70062e-05] | 3.15345e-05 | 1.676 | 2.84568e-05 |
| s2_r10_p1000 | on | cornell_box | G | 2.07093e-05 | 5.84511e-09 | [2.06876e-05, 2.0731e-05] | 6.76133e-05 | 1.43043 | 2.96232e-05 |
| s2_r10_p1000 | on | cornell_box | B | 1.66508e-05 | 1.05604e-08 | [1.66117e-05, 1.66901e-05] | 2.99613e-05 | 0.987145 | 1.64368e-05 |
| s2_r10_p1000 | off | large_box | R | 4380.18 | undef | undef | 7.69729e-05 | 2.62415e-09 | 1.14943e-05 |
| s2_r10_p1000 | off | large_box | G | 3890.12 | undef | undef | 0.000101196 | 2.62415e-09 | 1.02083e-05 |
| s2_r10_p1000 | off | large_box | B | 2956.49 | undef | undef | 0.000199283 | 2.62415e-09 | 7.75827e-06 |
| s2_r10_p1000 | on | large_box | R | 8.38087e-06 | 6.69461e-09 | [8.35602e-06, 8.40572e-06] | 7.69729e-05 | 1.37149 | 1.14943e-05 |
| s2_r10_p1000 | on | large_box | G | 1.89593e-05 | 2.61017e-08 | [1.88625e-05, 1.90563e-05] | 0.000101196 | 0.538429 | 1.02083e-05 |
| s2_r10_p1000 | on | large_box | B | 1.44235e-05 | 1.9751e-08 | [1.43502e-05, 1.44969e-05] | 0.000199283 | 0.53789 | 7.75827e-06 |
| s2_r10_p1000 | off | small_box | R | undef | undef | undef | 0.000173424 | 0 | 6.54912e-06 |
| s2_r10_p1000 | off | small_box | G | undef | undef | undef | 0.00040946 | 0 | 6.96334e-06 |
| s2_r10_p1000 | off | small_box | B | undef | undef | undef | 0.00039108 | 0 | 5.53159e-06 |
| s2_r10_p1000 | on | small_box | R | 2.29429e-05 | 3.06007e-08 | [2.28294e-05, 2.30565e-05] | 0.000173424 | 0.285453 | 6.54912e-06 |
| s2_r10_p1000 | on | small_box | G | 2.14612e-05 | 3.70927e-08 | [2.13235e-05, 2.15989e-05] | 0.00040946 | 0.324462 | 6.96334e-06 |
| s2_r10_p1000 | on | small_box | B | 1.93783e-05 | 2.58463e-08 | [1.92824e-05, 1.94742e-05] | 0.00039108 | 0.285453 | 5.53159e-06 |
| s2_r10_p120 | off | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | off | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | off | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | on | Light | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | on | Light | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | on | Light | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | off | Point_r10_p120 | R | 0 | 0 | [0, 0] | undef | 0.941176 | 0 |
| s2_r10_p120 | off | Point_r10_p120 | G | 0 | 0 | [0, 0] | undef | 0.941176 | 0 |
| s2_r10_p120 | off | Point_r10_p120 | B | 0 | 0 | [0, 0] | undef | 0.941176 | 0 |
| s2_r10_p120 | on | Point_r10_p120 | R | 0 | 0 | [0, 0] | undef | 0.941176 | 0 |
| s2_r10_p120 | on | Point_r10_p120 | G | 0 | 0 | [0, 0] | undef | 0.941176 | 0 |
| s2_r10_p120 | on | Point_r10_p120 | B | 0 | 0 | [0, 0] | undef | 0.941176 | 0 |
| s2_r10_p120 | off | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | off | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | off | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | on | background | R | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | on | background | G | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | on | background | B | undef | undef | undef | undef | 0 | 0 |
| s2_r10_p120 | off | cornell_box | R | 0.0257423 | 0.000899491 | [0.0224313, 0.0291087] | 3.15354e-05 | 0.000132654 | 3.41482e-06 |
| s2_r10_p120 | off | cornell_box | G | 0.0203314 | 0.000477557 | [0.0185685, 0.0221137] | 6.76147e-05 | 0.000174842 | 3.55478e-06 |
| s2_r10_p120 | off | cornell_box | B | 0.0157065 | 0.00054019 | [0.0137176, 0.0177277] | 2.99579e-05 | 0.00012558 | 1.97242e-06 |
| s2_r10_p120 | on | cornell_box | R | 1.6979e-05 | 7.31798e-09 | [1.69519e-05, 1.70062e-05] | 3.15354e-05 | 0.20112 | 3.41482e-06 |
| s2_r10_p120 | on | cornell_box | G | 2.07093e-05 | 5.84512e-09 | [2.06876e-05, 2.0731e-05] | 6.76147e-05 | 0.171652 | 3.55478e-06 |
| s2_r10_p120 | on | cornell_box | B | 1.66508e-05 | 1.05604e-08 | [1.66117e-05, 1.66901e-05] | 2.99579e-05 | 0.118457 | 1.97242e-06 |
| s2_r10_p120 | off | large_box | R | 4380.18 | undef | undef | 7.69644e-05 | 3.14898e-10 | 1.37931e-06 |
| s2_r10_p120 | off | large_box | G | 3890.12 | undef | undef | 0.000101201 | 3.14898e-10 | 1.22499e-06 |
| s2_r10_p120 | off | large_box | B | 2956.49 | undef | undef | 0.000199271 | 3.14898e-10 | 9.30992e-07 |
| s2_r10_p120 | on | large_box | R | 8.38087e-06 | 6.69461e-09 | [8.35602e-06, 8.40572e-06] | 7.69644e-05 | 0.164579 | 1.37931e-06 |
| s2_r10_p120 | on | large_box | G | 1.89593e-05 | 2.61017e-08 | [1.88625e-05, 1.90563e-05] | 0.000101201 | 0.0646115 | 1.22499e-06 |
| s2_r10_p120 | on | large_box | B | 1.44235e-05 | 1.9751e-08 | [1.43502e-05, 1.44969e-05] | 0.000199271 | 0.0645468 | 9.30992e-07 |
| s2_r10_p120 | off | small_box | R | undef | undef | undef | 0.00017341 | 0 | 7.85894e-07 |
| s2_r10_p120 | off | small_box | G | undef | undef | undef | 0.000409455 | 0 | 8.356e-07 |
| s2_r10_p120 | off | small_box | B | undef | undef | undef | 0.000391088 | 0 | 6.6379e-07 |
| s2_r10_p120 | on | small_box | R | 2.29429e-05 | 3.06007e-08 | [2.28294e-05, 2.30565e-05] | 0.00017341 | 0.0342543 | 7.85894e-07 |
| s2_r10_p120 | on | small_box | G | 2.14612e-05 | 3.70927e-08 | [2.13235e-05, 2.15989e-05] | 0.000409455 | 0.0389355 | 8.356e-07 |
| s2_r10_p120 | on | small_box | B | 1.93783e-05 | 2.58463e-08 | [1.92824e-05, 1.94742e-05] | 0.000391088 | 0.0342543 | 6.6379e-07 |
| s3 | on | Suzanne | R | 90.2986 | 0.00419826 | [90.283, 90.3142] | 1.55907e-05 | 0.000443824 | 0.0400767 |
| s3 | on | Suzanne | G | 90.2986 | 0.00419826 | [90.283, 90.3142] | 1.55907e-05 | 0.000443824 | 0.0400767 |
| s3 | on | Suzanne | B | 90.2986 | 0.00419826 | [90.283, 90.3142] | 1.55907e-05 | 0.000443824 | 0.0400767 |
| s3 | on | background | R | 127.501 | 0 | [127.501, 127.501] | 0 | 0.000399028 | 0.0508764 |
| s3 | on | background | G | 127.501 | 0 | [127.501, 127.501] | 0 | 0.000399028 | 0.0508764 |
| s3 | on | background | B | 127.501 | 0 | [127.501, 127.501] | 0 | 0.000399028 | 0.0508764 |

**Reproduction (A8).** Round 3 reran `run.sh` end to end on this commit, after `make.sh extension reference-blend`. The rerun's `results.json` (kept as `out/results.rerun.json`, git-ignored) was compared with the committed file field by field. Every field is identical except the anchor's pytest wall time (`"2 passed in 17.02s"` committed, `"2 passed in 16.91s"` in the rerun), which is not a measured quantity. The committed `results.json` is kept as the record.

## Conclusion

Opus review (2026-11-03). **Exploratory, not pre-registered.** The Background, Hypothesis and Method were committed
together with the results (`34e0101`), and decision rules were amended after the data (A1-A4), so no verdict below is
a pre-registered test. Under the frozen text's literal rules, H1 is supported, H2 refuted (the defined intervals are
disjoint), H3 undecided and H4 refuted (Cycles' world value is float32 0.050876394, +5.96e-6 from the set colour, while
Painterly's is exact). The measurements stand as measurements, and they are what the unit decision uses:
- Directly seen emitters and the world background: Cycles = 127.5 × Painterly's `scene_linear` output, exactly
  (255 / `emission_gain`). Blender's emission and world values are therefore read at 1/127.5 of Cycles' brightness.
- Surfaces lit by one diffuse bounce: R is 90 to 97 (R, G) and 68 (B) on the Cornell walls, and 90.3 on world-lit
  Suzanne, so with emitters matched they would be 1.3 to 1.9 times brighter than Cycles. smallpaint's bounce estimator
  is not Lambert's, and the colour-dependent spread is the painterly look's, not a scale.
- The Cornell boxes stay almost unlit in Painterly (`small_box` exactly 0 over 8 seeds × 64 passes). A small area light
  seen only through smallpaint's structured bounce directions is rarely hit. That is a property of the sampler, not of
  the units.
- Point lights: with ghost lights on, the result does not depend on radius or distance (0.99977 between r = 0.1 and
  r = 10). With ghost lights off, a small sphere is never hit, because Painterly samples no light directly. Neither
  follows Cycles' inverse-square law, so no single scale maps a Blender point light onto Cycles.
The README keeps a sixth section (Post-data amendments) and some citations the verifiers flagged (`painterly.cpp`
paths, emissive.h for H1); they are left as written, and this review is the record.

Verdicts by the registered rules. Where the frozen text and the amended rule differ, both verdicts are given, and the
changes are listed in Post-data amendments (A1 to A4). No unit mapping is recommended here.

- **H1 supported (both rules).** On the emitter's interior pixels, every Cycles seed stores exactly 100 in every channel,
  and every Painterly seed stores exactly float32(200/255) = 0.78431374 (`hypotheses.H1.cycles_checks` and
  `painterly_checks`: all 8 checks pass with zero mismatched values). So R = 100 / (200/255) = 127.5 = 255 / 2, the value
  H1 derives. Under the frozen tolerance `2^-22` the deviation is 1.6e-8, which also passes (A1).
- **H2 undecided (the script's verdict, `hypotheses.H2.verdict`).** `measure.py` labels H2 `undecided`, because
  `small_box` has a Painterly mean of exactly 0 and so no prediction interval (A2). Observation, not a verdict: on the
  defined intervals (cornell_box and large_box, R, G and B) no single value lies in all of them. The largest lower bound
  is 758643.2 and the smallest upper bound is 68.94 (`hypotheses.H2.defined_intervals_intersection`). The cornell_box R
  interval is [93.65, 96.00] and its B interval is [66.87, 68.94], which are disjoint. So the emitter-lit surfaces do not
  share one R. Under the frozen text's literal "refuted otherwise" the same data give refuted. Opus decides which reading
  governs.
- **H3 undecided (both rules, both ghost settings).** With ghost lights on (the frozen script's decisive setting), 18 of
  18 cells are undecided, with ratios of 0.75 to 0.95. The predicted 10⁴ lies in no cell's prediction interval, and the
  rival 1 lies in none either. With ghost lights off (the item's setting), 18 of 18 cells are undecided with undefined
  ratios (A3). Painterly's cornell_box mean at 120 W is 0.171612 at r = 0.1 and 0.171652 at r = 10 (ratio 0.99977), and
  Cycles' contribution changes with r by only about 7 %. The frozen derivation assumed a solid-angle scaling, which is not
  the premise of smallpaint's ghost test (SPEC §4, unnormalised `d`; SPEC §5, the ghost quadratic; A4). That is a
  candidate explanation for the observed independence of r. It is an observation to test, not a result, and the cause is
  not identified here.
- **H4 refuted (both rules).** Painterly's stored value on every interior background pixel of S3 equals
  float32(2 · 0.05087608844041824 / 255) exactly (0 mismatched values in every seed). Cycles' stored value does not equal
  float32(0.05087608844041824): it is float32 0.050876394, a relative deviation of +5.96e-6, on all 113385 stored values
  (`hypotheses.H4.cycles_checks`). Under the frozen tolerance `2^-22` (2.4e-7) this is refuted, and under the amended exact
  rule it is refuted (A1).
  - Observation, not a verdict (A5). Adding the colour 1024 times in float32 and dividing by 1024 gives float32
    0.050876394 exactly, the same as Cycles' stored value. The excess is consistent with float32 sample accumulation in
    Cycles, which was not checked against Cycles' accumulation code.
  - Dependence on the rule. A tolerance that covers recursive float32 summation of N = 1024 terms, the standard bound
    1023 · 2^-24 = 6.10e-5 (Higham, *Accuracy and Stability of Numerical Algorithms*, ch. 4; the value is from the command
    `python -P -c "print(1023*2**-24)"`), would accept the observed 5.96e-6 and make H4 consistent. Adopting such a
    tolerance now would change the rule after the data, so the registered verdict stays refuted. Opus decides whether H4
    is refuted or consistent.

What these numbers do and do not say (no mapping is recommended here):
- On emitters and on the world, Painterly's stored values are the registered mapping (H1, H4), and Cycles' stored world
  value is within 6e-6 of it. The emission scale is therefore consistent between the engines to float32 precision.
- The large difference between the two engines is not in these two scales. It is on lit surfaces (H2 undecided, with no
  common R on the defined intervals) and in the point lights (S2: Painterly's ghost-on surface means are 0.03 to 1.7,
  against Cycles' 1e-6 to 3e-5, and Painterly's ghost-on means do not depend on the radius). Both need investigation
  before any unit mapping is chosen.
- Two Painterly values are anomalous and not diagnosed: `large_box` mean 7.03e-8 (Cycles 0.197) and `small_box` exactly 0
  (Cycles 0.0995). Both are rotated box meshes. This could be a sync or geometry issue of the box objects rather than a
  units issue.
