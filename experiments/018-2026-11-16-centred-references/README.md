# Experiment 018: do centred Cycles references bring the Generated-driven scenes within the band? (EXP-018)

Status: pre-registered (2026-11-16). Background, Hypothesis and Method are committed before any render of this
experiment; Results and Conclusion are pending. Paths without a prefix are this repository's; `cycles/` is Blender v5.2.2's
`intern/cycles` (`.cache/vendor/blender-v5.2.2/intern/cycles`).

## Background

Experiment 017 (`experiments/017-2026-11-05-generated-coords/README.md`) found that Cycles' one-sample render does not
sample the pixel centre: the filter table moves the sample by about `(2.4e-6, 3.4e-6)` px (012 Results, "Pixel centre"),
which is up to 0.753 band units of Generated on B9's `texcoord_generated`. Painterly samples the exact centre
(`src/painterly/kernel/camera/camera.h:113-118`). Cycles can be made to sample the centre with
`scene.cycles.use_pixel_jitter = True` and the custom property `override_pixel_jitter_sample = (-0.5, -0.5)`
(`intern/cycles/kernel/camera/camera.h:466-467`; `experiments/017-2026-11-05-generated-coords/render.py`, `C_centre`).
017's Conclusion proposes that golden references switch to this (its card section, step 1), and says the band must then be
re-measured, not reused.

The golden band `BAND = 2^-30` (`tests/blender_it/golden_rule.py`) was measured in experiment 012 from Cycles' own float32
spread over ten levers (L1-L10: baked, seeds, one-ulp moves of vertices and camera), with the default sample position. The
rule says a scene meets it iff `max |P - C| <= BAND` over every pixel and channel. The band is never widened (B9 rulings).
Both sides are rendered with `tests/blender_it/render_golden.py`'s `PAINTERLY_KNOBS` and the SSE4.2 Cycles kernel
(experiment 016).

Experiment 017's numbers, which this experiment's hypotheses are derived from (band units = `max |difference| / 2^-30` after
the `/255` of `scene_linear`; "values" = pixel x channel out of 4096 per channel; 017 Results and its "Added after the
results" table, both on Painterly 46ea3d6):
- `gen` (B9, instance): `C` vs `C_centre` 3976/4096/151 values, 0.753 band; `P` vs `C` 0.878; `P` vs `C_centre`
  1226/1773/530 values, 0.251 band.
- `gen_baked` (identity instance): `P` vs `C_centre` 0/10/0 values, 0.125 band.
- `magic` (batch 14, instance): `P` vs `C_centre` 11.55 band; `magic_baked`: 0 values. Where Generated agrees bit for bit
  the two agree everywhere, so Magic's residual is the Generated (instance) difference, not the evaluation.
- `noise` (batch 13, instance): `P` vs `C_centre` 1380/0/0 values, 1.631 band; `noise_baked`: 7/0/0 values, 0.188 band.
- `wave_bands` 3.012 and `wave_rings` 1.506 band (instance); `wave_bands_baked` 1.004 and `wave_rings_baked` 1.004 (baked).
  On identical Generated, 346 (bands) and 373 (rings) pixels still differ, because Cycles' Wave effectively multiplies by a
  binary32 reciprocal of `M_2PI` where Painterly divides (017 Results, addendum item 2; `cycles/kernel/svm/wave.h:71,75`).
- Not measured by 017: Voronoi, the batch 16 HSV and HSL colour modes, and the band itself on centred references.
  Voronoi's `voronoi_distance_scaled` misses the default band by 1.312 (experiment 016), and the committed Voronoi
  goldens are at 0 under the default sample (016, "Voronoi's committed five 0"). The HSV and HSL gaps are 2.125 and 2.625
  band units on the default sample (`golden_scenes`'s gap note, V1X-N16: 1.979e-9 and 2.445e-9 against `2^-30`).
- Voronoi is quantized (`golden_batch_13_scenes.py`, `_texture_scene(..., quantize=True)`), so its Color is a step function of
  Generated: a sample offset changes it only where a quantization edge lies between the two sample positions.

## Hypothesis

Each hypothesis is derived from the 017 numbers above, or from the code cited, and was written before any render of this
experiment. "Within the band" means `max |P - C_centre| <= 2^-30` (band units `<= 1`) with the default band; H6 concerns the
band itself.
- **H1 (the reference moves).** On every scene, `C_centre` differs from `C` on at least one value. Derived from 017's
  `gen` (3976/4096/151) and `gen_baked` (3991/4096/151) and from the offset's size (`~3e-6` px, 1/64 of Generated per pixel).
- **H2 (texcoord_generated).** `P` vs `C_centre` on `gen` is within the band, at or below 0.251 band units (017's value),
  and on `gen_baked` at or below 0.125. Derived from 017's table; the centred reference removes the 0.753 sample offset,
  which was the larger part of `gen`'s 0.878.
- **H3 (the instance is the remaining difference on unbaked scenes).** The baked variant of each steep scene is within the
  band where the unbaked one is not: `noise_baked` (0.188) within and `noise` (1.631) outside; `magic_baked` (0) within and
  `magic` (11.55) outside. Derived from 017's Results (H3 supported; "Magic and Noise are explained by Generated alone").
  `voronoi_distance_scaled_baked` within and `voronoi_distance_scaled` outside is predicted with lower confidence, since
  Voronoi is not measured in 017.
- **H4 (Wave stays outside).** All four Wave scenes stay outside the band under centring: `P` vs `C_centre` at least 1.004
  band units on `wave_bands`, `wave_rings` and their baked variants. Derived from 017's addendum item 2: the residual on
  identical Generated is the division-versus-reciprocal choice, which centring does not change.
- **H5 (the committed Voronoi goldens hold).** `voronoi` (the default-variant scene, which has a committed golden at 0 under
  the default sample) stays at or below 1 band unit under centring. Derived from 016's Voronoi zero result and from the
  quantization edge argument (Background); predicted with lower confidence.
- **H6 (the band is unchanged on centred references).** The lever set re-measured with centred references (L1-L10 against a
  centred reference) gives `band = 2^-30`, as on the default sample. Derived from 012's Results: the band's largest spread is 4
  binary32 ulps at the ramp's maximum, and the levers are the same float32 moves, so the spread is likely unchanged. Predicted
  with low confidence; measured here.
- **H7 (batch 16 HSV and HSL stay outside).** `separate_combine_color_hsv` and `separate_combine_color_hsl` stay above 1 band
  unit under centring (default: 2.125 and 2.625). Their gap is the colour-mode arithmetic at Generated values that the centred
  reference does not change; predicted with low confidence.
- **H8 (determinism).** Each Cycles render, and each Painterly render, repeated twice in its own process, is bit-identical.
  Derived from 017 (repetition 2 equals 1 for every scene and render).

## Method

**Scenes** (16, built by `experiments/018-2026-11-16-centred-references/render.py`'s `scene_builders()` from the committed
builders; no scene is defined here):
- `gen`, `gen_baked`: B9's `golden_scenes.build()` with `baked` off and on.
- `noise`, `noise_baked`: `golden_batch_13_scenes.noise_scene()` with `baked` off and on.
- `voronoi`: `voronoi_scene()` (the committed control of H5); `voronoi_distance_scaled`, `voronoi_distance_scaled_baked`.
- `magic`, `magic_baked`: `golden_batch_14_scenes.magic_scene()` at its default Scale.
- `wave_bands`, `wave_bands_baked`, `wave_rings`, `wave_rings_baked`: `golden_batch_14_scenes.wave_scene()` and
  `wave_rings_scene()` with `baked` off and on.
- `hsv`, `hsl`: `golden_batch_16_scenes.separate_combine_color_hsv_scene()` and `..._hsl_scene()` (unbaked only; their
  builders take no variant).

**Cycles references.** Two variants per scene: `C` (default sample position, as the golden harness renders it) and `C_centre`
(`use_pixel_jitter = True`, `override_pixel_jitter_sample = (-0.5, -0.5)`). Each is rendered by
`render_golden.render_cycles_sse42` (SSE4.2 kernel, checked from Cycles' log line), twice, in its own Blender process, one
process at a time.

**Painterly.** The extension zip built by `make.sh extension` in this worktree, installed by
`extension install-file -r user_default -e` into a fresh profile under `out/profile` (as `run_reference`'s tests do). Each
scene is rendered with `render_golden.painterly_configure` (`PAINTERLY_KNOBS`, units `smallpaint`, the golden harness's
definition), twice, in its own process.

**Per-pixel measurement** (`analyse.py`, the golden rule module): for each scene and each pair (`P` vs `C`, `P` vs
`C_centre`, `C` vs `C_centre`): the differing values per channel, `max |difference|` with `golden_rule.max_abs_difference`
(which maps Cycles by `scene_linear`), and the value in band units `max / 2^-30`. Determinism: repetition 2 equals
repetition 1 bit for bit for every render (H8).

**Lever band on centred references** (`measure_centred_levers.py`, a Blender script). It renders 012's 21 variants (the
reference, L1-L10, N1-N5, F1, C1-C4) with `render_golden`'s SSE4.2 kernel, in two modes: `default` (no centring, which must
reproduce 012's `rule.band` = `2^-30`, the validation of the script) and `centred` (every render, the reference included,
with the centring of `C_centre`). For each mode it computes the band exactly as `measure_levers.py` does (the largest
per-pixel spread over L1-L10 of the mapped values, in float64), the counts, and the stand-ins' band units. Each mode is run
twice and must be bit-identical.

**Decision rule, stated in advance.**
- **D1 (switch).** Golden references switch to centred sampling iff all four hold:
  (a) the centred band `B_c` equals `2^-30` exactly (so `golden_rule.BAND` is unchanged); (b) every non-lever (N1-N5) and
  stand-in (C1-C4) differs from its centred reference by more than `B_c`, so the rule still separates levers from
  non-levers; (c) `gen` on centred references is within `B_c` (`P` vs `C_centre` at most `B_c`), on both repetitions; (d) H8
  holds for every render used.
  If all hold, Opus may adopt centred sampling (017's card step 1); this experiment changes no harness code. If any fails,
  the golden references stay on the default sample, and the failing item is reported.
- **D2 (band per scene).** Whatever D1 decides, every scene uses the single band `B_c`. No per-scene band is introduced
  because a scene misses: a scene with `P` vs `C` (or `C_centre`) above `B_c` is recorded in a golden-gaps table with its
  numbers, not re-banded (B9 rulings; the band is never widened). Each scene's own lever spread, if measured, is reported as
  exploratory only.
- **D3 (per-hypothesis).** H1-H8 are supported or refuted by the stated number against its threshold: H2 and H5 by `<= 1`
  band unit; H3 by the baked/unbaked comparison; H4 and H7 by `>= 1.004` and `> 1` band unit; H6 by `B_c == 2^-30`; H1 and H8
  by the counts. A prediction with a qualifier ("lower confidence") is reported on the same terms.

**Scripts** (in this directory): `render.py` (host and Blender halves: `prepare`, `install`, `cycles`, `painterly`),
`measure_centred_levers.py` (Blender), `analyse.py` (host, reads `out/`, writes `results.json`). Outputs: `out/` (git-ignored),
`results.json`.

## Results

Pending.

## Conclusion

Pending.
