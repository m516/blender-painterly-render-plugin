# Experiment 012: the golden scene against Cycles, with a band measured from Cycles alone

## Background

The golden test of `docs/plan.md:305` renders a generated `.blend` with an emission plane driven by a node, once in
Cycles at 1 sample (pixel centre, Raw view transform, EXR) and once in Painterly with `max_depth=1` and
`emission_gain=1`, with no debug code paths, and requires the two to be equal within Cycles' own float32 spread. The
band of that spread is not known in advance, so it is measured from Cycles renders alone, before any Painterly render
of the scene exists (BRIEF.md:247-252).

The scene drives the emission from Texture Coordinate's Generated output rather than from a constant. Blender's
`ShaderGraph::finalize` folds a graph of constants (`T6.5:163-168`), which would leave no node in the render to test
(BRIEF.md:245-246).

## Hypothesis

X-golden: for the golden scene `texcoord_generated`, Painterly's render `P` and Cycles' render `C`, both in Painterly's
output space (`film.scene_linear`), satisfy `max |P - C| <= BAND` over every pixel and colour channel, with
`BAND = 2.0**-30 = 9.313225746154785e-10`.

The band is `lever_set.json`'s `rule.band`, the largest per-pixel spread (max minus min) of Cycles' values over the ten
registered levers (L1-L10), which are float32-level changes of geometry, camera and seed. The three non-levers and the
filter type that the rule must reject, and the four stand-ins, are registered in the same JSON with their own
measurements. The derivation is from the drafted card (`docs/tasks/M6b/B9-golden-harness.md`, step 4) and the
measurement it names; the lever set was fixed before any Painterly render of the scene.

**Frozen at approval.** This section and `## Method` are not edited after the run starts.

## Method

The scene, the variants and the rule live in `tests/blender_it/` and are loaded by path, so this experiment adds no
definition of its own.

1. The lever set. `measure_levers.py` renders Cycles 17 times (the reference, L1-L10, N1-N5 and F1) and writes
   `lever_set.json`:

   ```
   $BLENDER -b --factory-startup --python-exit-code 1 \
     --python experiments/012-2026-11-03-golden/measure_levers.py -- --out experiments/012-2026-11-03-golden/lever_set.json
   ```

   The levers are `build()`'s keyword variants in `golden_scenes.py`: `baked`; `seed` 1, 2, 3; vertex x and camera x or
   y moved by ±1 float32 ulp. The non-levers move the camera by ±`filter_width/2` in world units on x and y, and set the
   filter type to BOX. The filter control sets GAUSSIAN. The stand-ins are a constant 0.5 grey Emission colour, the
   UV and Object outputs, and the camera moved by one pixel.
2. The Painterly render. `render_golden.py texcoord_generated <out>` renders Cycles, writes `cycles.npy` and
   `golden.json`, installs and enables the extension, re-opens the saved `.blend`, sets the integrator sockets to
   `PAINTERLY_KNOBS` (`chain=row`, `passes=1`, `max_depth=1`, `emission_gain=1.0`, `jitter=0.0`,
   `output_mode=scene_linear`, `exposure=1.0`, and the rest of the golden values of BRIEF.md:242-244), and renders
   Painterly (`painterly.npy`).
3. The decision. `golden_rule.meets_rule(painterly, cycles)`: true iff `max |P - C| <= BAND`, where `cycles` is Cycles'
   raw radiance and is mapped by `scene_linear` (`/ 1 / 255 * 1.0` in float64, then one float32 cast).
4. The slow test, `tests/blender_it/test_golden.py::test_texcoord_generated_meets_the_rule`, runs steps 2 and 3 through
   the installed zip (`make blender-it`). The fast tests in `tests/blender_it/test_golden_rule.py` check the rule and the
   committed `lever_set.json`.

The decision rule, verbatim:

    the scene meets X-golden's rule   iff   max |P - C| <= BAND

## Results

Cycles side (`lever_set.json`, Blender 5.2.2, reproduced byte for byte by a second run):

- Scene: 64 px, 1 sample, `BLACKMAN_HARRIS`, `filter_width` 0.009999999776482582 (= its hard minimum), Raw,
  `ortho_scale` 2.0, 0.03125 world units per pixel.
- Reference render: min 3.063748590648174e-05, max 0.0038909316062927246; RGB means
  0.001960784501102708, 0.0019607845605627006, 0.001960784421100925; distinct values per channel 146, 113, 2; zeros 0,
  nans 0, alpha 1.0.
- Levers (each against the reference, 12288 colour values): L1 baked 1537 changed, max 2.3283064365386963e-10; L2-L4
  seeds 1-3, 0 changed; L5/L6 vertex x +1/-1 ulp, 5190/4993 changed, max 4.656612873077393e-10; L7/L8 camera x
  +1/-1 ulp, 2540/3455 changed, max 4.656612873077393e-10; L9 camera y +1 ulp, 3567 changed, max 4.656612873077393e-10;
  L10 camera y -1 ulp, 4865 changed, max 5.820766091346741e-10.
- Non-levers: N1 camera x +filter_width/2, 5759 changed, max 3.066379576921463e-07; N2 camera x -filter_width/2, 4592
  changed, max 3.066379576921463e-07; N3 camera y +filter_width/2, 5845 changed, max 3.0687078833580017e-07; N4 camera
  y -filter_width/2, 6276 changed, max 3.066379576921463e-07; N5 filter BOX, 8343 changed, max 2.9802322387695312e-08.
- Filter control: F1 GAUSSIAN, 0 changed, max 0.0.
- `rule`: `band` 9.313225746154785e-10 (`band_is_a_power_of_two` true), 8881 of 12288 values with a spread above zero,
  `band_over_max` 2.3935722054565785e-07, `float32_spacing_at_max` 2.3283064365386963e-10
  (`band_in_float32_ulps_at_max` 4.0), `float32_spacing_at_min` 3.637978807091713e-12
  (`band_in_float32_ulps_at_min` 256.0).
- Stand-ins (`band_units` = max / band): C1 constant 0.5 grey, max 0.0019301471766084433 (2072479.75 band units);
  C2 TexCoord UV, max 0.0038909316062927246 (4177856.0); C3 TexCoord Object, max 0.003890931147907395
  (4177855.5078125); C4 camera +1 px, max 0.0038909316062927246 (4177856.0).
- Pixel centre: Cycles' sample sits at `sample_offset_x_px` 2.4413748178631067e-06 and `sample_offset_y_px`
  3.415567334741354e-06 from the pixel centre; the exact pixel-centre ramp differs from the reference by at most
  5.820766091346741e-10 (0.625 band units).

Painterly side (the slow test, `make blender-it` on this host, after M6b-FIX-SYNCATTR `e17636c` passed Generated
to `add_mesh`):

- `golden.json`: `size` 64, `cycles_engine` CYCLES, `painterly_engine` PAINTERLY, `cycles_filter_width` equal to
  `cycles_filter_width_hard_min`, `alpha_values` [1.0]; `cycles.npy` and `painterly.npy` are (64, 64, 4) float32.
- Cycles' colour channels have 146, 113 and 2 distinct values (the slow test's non-degeneracy check).
- `max |P - C|` = 8.149072527885437e-10 against `BAND` = 9.313225746154785e-10: 0.875 of the band, 0.875 band units.
  The decision holds (`meets_rule` true).
- Before the fix, the same test measured `max |P - C|` = 0.003890932071954012 (4177856 band units), because Painterly's
  Generated coordinate was the vertex position, not the Generated ramp. That run is recorded in commit `50282f6`.

## Conclusion

DRAFT (Claude Haiku) — pending Opus review.
