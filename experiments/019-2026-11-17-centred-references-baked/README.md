# Experiment 019: with Painterly's baked geometry, do centred Cycles references bring the Generated-driven scenes within the band, and does the corrected rule say to switch? (EXP-019)

Status: pre-registered (2026-11-17). Background, Hypothesis, Method and the decision rule were committed before any render
of this experiment; the Results and Conclusion are pending. Paths without a prefix are this repository's; `cycles/` is
Blender v5.2.2's `intern/cycles` (`.cache/vendor/blender-v5.2.2/intern/cycles`).

## Background

Experiment 018 (`experiments/018-2026-11-16-centred-references/README.md`, on branch `v1x`) rendered 15 scenes with Cycles on
the default sample and on the exact pixel centre (`C` and `C_centre`), and Painterly on 46ea3d6, where every object is an
Embree instance of its object-space mesh (`src/painterly/bvh/embree.cpp:223-260` on that tree). It pre-registered a rule
(D1) with four conditions. Three held. Condition (b) failed: every non-lever and stand-in must differ from its centred
reference by more than the centred band, and the box-filter lever N5 changed 0 centred values. That condition was ill-posed
rather than false. `override_pixel_jitter_sample` replaces the raster offset from the filter table
(`intern/cycles/kernel/camera/camera.h:466-467`), so at this filter width the filter type no longer reaches the sample.
N5 was a non-lever only because the default sample depends on the filter. 018 did not switch, as its rule required.

On 2026-11-16 Opus ruled to honour 018's rule (no switch on 018's numbers) and to run a new experiment with a corrected
rule, stated before any render. The corrected rule is in Method. The changed condition is the one above; nothing else in
018's rule changes.

Since 018, task `meshbake` (commit 670df8f, V1X-GEOM-2, ruling R9 (2)) changed Painterly's geometry. A single-user mesh is now
intersected as world-space triangles, its vertices written in binary32 in Cycles' `transform_point` order
(`src/painterly/bvh/embree.cpp`), as Cycles writes them (`scene/mesh.cpp:552-562`). A shared mesh stays an instance. The
golden scenes' planes are single-user, so on 670df8f Painterly's unbaked scenes get the same geometry as their baked variants
(`baked = True` in `golden_scenes.build`). 018's `P` was rendered before this change, so its `gen`, `magic` and `noise` values
are the instance path's, not the current engine's. This experiment is the same measurement with the current geometry:
Painterly's baked geometry instead of 018's instance path, and the same Cycles references.

The commit message of 670df8f records, on this tree and with experiment 017's harness, the values for three scenes: `gen`
`P` vs `C_centre` 0 values (0 band units, from 0.251), `gen_baked` 0 (0.125), `magic` 0 (from 11.55), and `pos` (a 017 scene,
not in this experiment) 1.004. These numbers are background, not results of this experiment: they are the reason for H2.

The golden band `BAND = 2^-30` (`tests/blender_it/golden_rule.py`) is the largest per-pixel spread of Cycles' own float32
levers (experiment 012, L1-L10). It is never widened (B9 rulings). Each scene is rendered with
`tests/blender_it/render_golden.py`'s `PAINTERLY_KNOBS` in smallpaint units and with the SSE4.2 Cycles kernel (experiment 016).

## Hypothesis

Each hypothesis states its derivation. Numbers are band units (`max |difference| / 2^-30`, after `golden_rule.scene_linear`)
unless stated otherwise; "values" counts pixel x channel out of 4096 per RGB channel. Where a prediction repeats a number
already recorded (018's Results, 670df8f's commit message), it is labelled as such. "Within the band" means at most 1 band unit.
Every hypothesis was written before any render of this experiment.

- **H1 (Cycles references reproduce 018).** The `C` and `C_centre` renders of the same 15 scenes give the same
  `C` vs `C_centre` counts as 018's table: 14 scenes change, `voronoi` changes 0 values. Derived from 018's Results. The Cycles
  build, kernel and scene builders are unchanged, and the renders are deterministic (H8). Confidence: high.
- **H2 (unbaked scenes now match their baked variants).** On 670df8f, `P` vs `C_centre` is 0 values (0 band units) on `gen`,
  and 0 on `magic`, as recorded in 670df8f's commit message on this tree. `gen_baked` and `magic_baked` stay at 0. Derived from
  that commit's "after" column and from Painterly's now-baked geometry for single-user meshes. Confidence: high for `gen`
  (already measured on this tree), medium for `magic` (measured with 017's harness, not this one).
- **H3 (the instance residue is gone for the unbaked noise and Voronoi scenes).** `noise` and `voronoi_distance_scaled` are within
  the band (at most 1 band unit) on `C_centre`, where 018 had them at 1.625 and 0.5625. Their baked variants, 0.1875 in 018,
  are predicted to stay within the band. The exact values are not predicted. Derived from H2's mechanism: a single-user mesh
  now gets the baked geometry. Confidence: medium, since the baked variants' 0.1875 came from an identity transform in 018's
  Painterly, and the bake here is Painterly's own.
- **H4 (Wave stays outside).** All four Wave scenes (`wave_bands`, `wave_bands_baked`, `wave_rings`, `wave_rings_baked`) are at
  least 1.004 band units on `C_centre`. Derived from 017's addendum item 2: Cycles multiplies by a binary32 reciprocal of `M_2PI`
  where Painterly divides (`cycles/kernel/svm/wave.h:71,75`), a difference that neither centring nor baking touches. The
  `pos` scene's 1.004 in 670df8f's commit, unchanged by baking, is the same kind of residual. Confidence: high.
- **H5 (the committed Voronoi golden holds).** `voronoi` (the default-variant scene, whose committed golden is 0 under the default
  sample) stays at or below 1 band unit on `C_centre`. Derived from 018's H5 result (0) and the quantization argument (018
  Background: a sample offset changes a quantized Generated only at an edge). Confidence: medium. Painterly's `voronoi` is
  unbaked, so H2's change applies to it too; the prediction is 0, the bound is 1.
- **H6 (the band is unchanged on centred references).** The lever set (L1-L10) measured on `C_centre` gives `band = 2^-30`
  exactly, with 8779 values with a spread (018's centred value), and the default mode reproduces 018's 2^-30 with 8881 values.
  Derived from 018's Results, which measured this with the same Cycles references. Confidence: high. This is a measurement of
  Cycles renders only, so Painterly's geometry does not enter it.
- **H7 (HSV and HSL stay outside).** `separate_combine_color_hsv` and `separate_combine_color_hsl` stay above 1 band unit on
  `C_centre`. 018 had 1.875 and 1.5. Derived from 018's H7 (their gap is the colour-mode arithmetic at Generated values, which
  this change does not touch). Confidence: low-to-medium, because these planes are single-user and so now baked in `P`.
- **H8 (determinism).** Each Cycles render and each Painterly render, repeated twice in its own process, is bit-identical.
  Derived from 017 and 018 (repetition 2 equals repetition 1 for every render). Confidence: high.
- **H9 (N5 is a no-op under centring, by construction).** The box-filter lever N5 changes 0 values on `C_centre` (against
  its centred reference). Derived from 018's measurement (0 values, 0 band units) and from `camera.h:466-467`, which
  replaces the filter-table raster offset. This is a check of the sampling mode, reported in Results; it does not enter D1 (see
  Method). Confidence: high.
- **H10 (decision).** Under the rule in Method, D1 holds, so golden references switch to centred sampling, every scene uses
  `golden_rule.BAND` (2^-30), and the golden gaps are the scenes above 1 band unit. The prediction follows H1-H6: (a) band
  unchanged (H6), (c) `gen` within the band (H2), (d) determinism (H8), and (b) N1-N4 and C1-C4 outside the band (018's
  Results: N1-N4 329 band each, C1-C4 2.07e6 to 4.18e6). Confidence: medium-to-high.

## Method

**Scenes** (15; the same as 018, from the committed builders; no scene is defined here):
`gen` and `gen_baked` (`golden_scenes.build()` with `baked` off and on); `noise` and `noise_baked` (`golden_batch_13_scenes.noise_scene()`);
`voronoi` (`voronoi_scene()`, the committed control of H5), `voronoi_distance_scaled` and `voronoi_distance_scaled_baked`;
`magic` and `magic_baked` (`golden_batch_14_scenes.magic_scene()`); `wave_bands` and `wave_bands_baked`
(`wave_scene()`); `wave_rings` and `wave_rings_baked` (`wave_rings_scene()`); `hsv` and `hsl`
(`golden_batch_16_scenes.separate_combine_color_hsv_scene()` and `..._hsl_scene()`, unbaked only).

**Cycles references.** Two variants per scene: `C` (the default sample, as the golden harness renders it) and `C_centre`
(`scene.cycles.use_pixel_jitter = True`, custom property `override_pixel_jitter_sample = (-0.5, -0.5)`). Each is rendered by
`render_golden.render_cycles_sse42` (SSE4.2 kernel, checked in the log), twice, each in its own Blender process, one process at
a time.

**Painterly.** The extension zip built by `make.sh extension` in this worktree (670df8f, so single-user meshes are baked), installed
by `extension install-file -r user_default -e` into a fresh profile under `out/profile`. Each scene is rendered with
`render_golden.painterly_configure` (`PAINTERLY_KNOBS`, smallpaint units), twice, each in its own process.

**Lever band on centred references** (`measure_centred_levers.py`, Blender). It renders the reference and the 21 variants of
experiment 012 (L1-L10, N1-N5, F1, C1-C4) in two modes: `default` (no centring; reproduces 012's band, the script's
validation) and `centred` (every render, the reference included, with `C_centre`'s sample). Each mode is run twice and must be
bit-identical. The band is the largest per-pixel spread over L1-L10, in float64, as in `measure_levers.py`.

**Per-pixel measurement** (`analyse.py`, host, numpy; `golden_rule`'s functions): for each scene and each pair `P` vs `C`,
`P` vs `C_centre`, `C` vs `C_centre`: the differing values per channel, `max |difference|` and its band units.

**Decision rule, stated in advance (corrected from 018's).**
- **The lever set in centred mode.** The band is measured on the ten levers L1-L10 in both modes, as before. The non-levers
  and stand-ins that enter condition (b) are N1-N4 (camera moved by `filter_width / 2`) and C1-C4 (constant grey, UV, Object,
  camera moved by one pixel). **N5 (filter type BOX) is excluded from condition (b) in centred mode.** Reason: with
  `override_pixel_jitter_sample` the raster is `(x, y) - pixel_jitter` (`camera.h:466-467`), so the filter type no longer
  reaches the sample at all. N5's effect on the centred sample is zero by construction, not because the rule separates levers
  from non-levers. An exclusion made after the 018 result would be post hoc, so it is stated here before the render: N5 is
  rendered and reported (H9), but it is not a condition. N1-N4 and C1-C4 still change the sample or the input under centring
  (018: 329 band units each for N1-N4), so they test the rule's separation without any filter-type effect.
- **D1 (switch).** Golden references switch to centred sampling iff all four hold:
  (a) the centred band equals `2^-30` exactly, so `golden_rule.BAND` is unchanged;
  (b) every N1-N4 and every C1-C4 differs from its centred reference by more than the centred band;
  (c) `gen`'s `P` vs `C_centre` is at most the centred band, on both repetitions;
  (d) H8 holds for every render used.
  If all hold, Opus may adopt centred sampling (017's card step 1); this experiment changes no harness code. If any fails, the
  golden references stay on the default sample, and the failing item is reported.
- **D2 (band per scene).** Whatever D1 decides, every scene uses the single band `golden_rule.BAND` (2^-30), against the reference
  D1 selects (`C_centre` if D1 holds, otherwise `C`). No scene is re-banded. A scene above 1 band unit against its reference is
  listed in the golden-gaps table with its numbers. The centred band is reported as a measurement even if (a) fails.
- **D3 (per hypothesis).** H1-H10 are supported or refuted by the stated number against its threshold: H1 by the counts; H2,
  H3 and H5 by `<= 1` band unit (with the stated values where predicted); H4 and H7 by `>= 1.004` and `> 1` band unit; H6 by
  `band == 2^-30`; H8 by bit identity; H9 by the count (0); H10 by D1's four conditions. A prediction with a qualifier
  ("medium confidence", "low-to-medium") is judged on the same terms.

**Scripts** (in this directory, copied from 018 on `v1x` with the rule above changed in `analyse.py` only, and nothing else):
`render.py` (host and Blender halves: `install`, `prepare`, `cycles`, `painterly`); `measure_centred_levers.py` (Blender);
`analyse.py` (host, reads `out/`, writes `results.json`). Outputs: `out/` (git-ignored), `results.json`. The renders run through
the host script, which starts Blender with the same arguments as the golden harness.

## Results

Pending. The renders and the analysis have not been run.

## Conclusion

Pending.
