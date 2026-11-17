# V1X verification of N13, N14, N15

Scope: the three worker commits merged on `v1x` (c87c2e2), checked by reading only. No suite, mutation run or
Blender probe was re-run here, as the lane instructed. Each batch is checked against its card
(`docs/tasks/V1X/NODES-batches-13-15.md`, with the Opus rulings of 2026-11-04), its BACKLOG item (`allowedPaths`),
and its commit message. Blender 5.2.2 citations were checked against `.cache/vendor/blender-v5.2.2`; the vendored
`third_party/` node definitions were checked against both the batch's comments and Blender's
`intern/cycles/scene/shader_nodes.cpp`.

Known and ruled items, taken as given: identical author dates (WIP-rescue flow); N14's message table inconsistent
with its code (listed below only for its specific rows); N15's quarter-pixel `ENV_SHIFT_PIXELS` (accepted as the
edge rule).

Severity: **minor** = a citation, comment, or message defect with no effect on rendered output or on a test's
strength; **moderate** = a defect that could hide a behaviour difference; **major** = a ruling or acceptance item
not met.

| Batch | Commit | Verdict |
|---|---|---|
| N13 Noise, White Noise, Voronoi | `302cb0c` | PASS-with-minors |
| N14 Gradient, Checker, Brick, Magic, Wave | `8c9006f` | PASS-with-minors |
| N15 Geometry, Environment Texture | `600b655` | PASS-with-minors |

---

## Checks common to all three

- **(1) Allowed paths.** `git diff --stat <sha>~1 <sha>` for each commit lists only files named in that batch's
  BACKLOG `allowedPaths` (`BACKLOG.md`, V1X-N13 at line 3914 onward, V1X-N14 at 3921, V1X-N15 at 3928). No
  `third_party/`, `_painterly.pyi`, `docs/spec.md` or `tests/*.blend` path is touched. Result: PASS for all three.
- **Guard sets.** N13 and N14 extend `tests/blender/test_sync_shader_node_table.py`; N13 updates its count docstring
  (24 idnames, 23 rows). Result: PASS.
- **Golden registry.** Each batch registers its builders by `_batch_builder` in `tests/blender_it/golden_scenes.py`.
  No test iterates `GOLDEN_SCENES`, so the registered-but-uncommitted gap scenes cannot turn a committed test red
  (checked with `git grep GOLDEN_SCENES`).
- **Earlier tests that used these nodes as "unsupported" examples.** `git grep` over `tests/` and `src/` at `600b655`
  finds the batch idnames only in the batch files and `node_table.py`. No earlier test is affected.

---

## N13 (302cb0c): PASS-with-minors

**(2) Enum and parameter export tests.** Every value is covered:
- Noise and Voronoi `dimensions` 1D to 4D, and White Noise `dimensions`: `ENUM_VALUE_EXPORTS` in
  `tests/blender/test_sync_shader_batch_13.py` (parametrised, `test_every_enum_value_exports_its_cycles_name`), and
  the getter loop in `test_the_dimensions_are_the_cycles_node_enum_of_all_three_nodes` (lines 172-198).
- Noise `type`: all five values, lines 201-234 and the export list at 536-541. `FBM` maps to `fBM` (the one
  alias), checked against `NoiseTextureNode.inc:16`.
- Voronoi `distance` (all four) and `feature` (all five), lines 250-276 and the export list at 543-563.
- Non-default `normalize`: Noise false (`noise_unnormalized` export, EXPORTS) and Voronoi true (`voronoi_normalized`).
- Voronoi `dimensions` 1D (`voronoi_1d`) and Noise 1D (`noise_1d`), both in EXPORTS.

Result: PASS.

**(3) Citations.** Spot-checks, all against `.cache/vendor/blender-v5.2.2`:
1. `node_table.py` ladder citations `shader.cpp:1212-1281` and `:1283-1323`: line 1212 is `node_find_input_by_name`,
   1281 closes it, 1283 opens `node_find_output_by_name`, 1323 closes it. Correct.
2. `shader.cpp:1451-1453` (single graph output): lines 1451-1453 are `if (b_node == output_node) { node =
   graph->output(); }`. Correct.
3. `NoiseTextureNode.inc:7-22` and `:16`: the vendored file's lines 7-22 are the dimensions, type (`fBM` at :16) and
   `use_normalize` (:22), identical to Blender's `shader_nodes.cpp:1171-1195`. Correct.
4. `VoronoiTextureNode.inc:7-29` and `:1-45`: lines 7-29 are the enums and `use_normalize` (:29); the node spans to
   :45 (outputs at :41-45). Correct.
5. `WhiteNoiseTextureNode.inc:3-16`: correct (Blender `shader_nodes.cpp:1492-1505`).

No socket rename in this batch, so no `shader.cpp` cite is required by the card.

**(4) Golden scenes and rulings.**
- Ruling 1 (hash inputs): White Noise and every Voronoi scene drive their texture from `_quantized` (`FLOOR(64 *
  Generated + 0.25)`, `golden_batch_13_scenes.py` lines 91-117). The offset is derived in the comment (quarter cell,
  2^-8 of Generated, 2^15 float32 ulps). I re-derived the nearest-centre distance: centres are (2i+1)/128, so
  `k * centre + 0.25` stays 0.25 from every integer. Correct.
- Ruling 2 (steep nodes): Noise is not committed (`tests/blender_it/test_golden_batch_13.py` has seven tests, none for
  Noise). The Noise gap table in the commit lists the defaults, `noise_1d`, `noise_ridged_multifractal`,
  `noise_unnormalized` and `noise_small_scale` (2^-10, the smallest scale that varies every channel). Correct.
- The committed set (white_noise, white_noise_4d, voronoi, voronoi_manhattan, voronoi_smooth_f1, voronoi_1d,
  voronoi_normalized) matches the commit table and the test file. Radiance is bounded by Emission 0.5 (Cycles max
  at most 0.5). Per-channel variation holds (voronoi_1d is 64/64/64 distinct).
- Ruling 4 (no committed red): no committed test misses the band. `voronoi_distance_scaled` is in the gaps table
  only. Correct.
- Geometry rule: not applicable.

**Findings (N13)**
1. **minor**. `src/blender/addon/sync/shader/node_table.py:622`. The comment cites `WhiteNoiseTextureNode.inc:7-10` for
   the `dimensions` parameter. The enum insertions start at `:6` and `SOCKET_ENUM` is at `:10`. The range misses
   `:5` and `:6`. The substance is right, the range is off.
2. **minor**. The card's step "Check with `painterly_svm_has_case`, and quote it" has no evidence in the commit. No
   doctest was added and the check is not quoted. The three nodes' SVM cases are reached by
   `src/test/test_cycles_svm_textures.cpp` (Noise is used at lines 660-1078), so no doctest is needed, but the
   commit should say so as the card requires.

---

## N14 (8c9006f): PASS-with-minors

**(2) Enum and parameter export tests.**
- Gradient `gradient_type`: all seven values, `test_the_gradient_type_exports_each_enum_value` (parametrised over
  `GRADIENT_TYPES`, lines 53-60 and 286-294).
- Wave `wave_type` (BANDS, RINGS), `bands_direction` (4), `rings_direction` (4), `wave_profile` (3):
  `test_the_wave_enums_export_each_value` (lines 296-327), all thirteen values.
- Brick non-default `offset`, `offset_frequency`, `squash`, `squash_frequency`:
  `test_the_brick_parameters_export_each_non_default_value` (lines 340-357).
- Magic `turbulence_depth` at 0 and 7 (non-default): `test_the_magic_depth_exports_each_value` (lines 361-367).
- Checker has no parameter; `test_the_checker_row_has_no_parameter` (line 278).
- Each row's Blender socket names are guarded against the row in
  `test_the_blender_sockets_are_the_row_names` (lines 146-158).

Result: PASS.

**(3) Citations.** Spot-checks against `.cache/vendor/blender-v5.2.2/intern/cycles/blender/shader.cpp`:
1. `shader.cpp:1010-1013`: the Gradient branch reads `storage.gradient_type`. Correct.
2. `shader.cpp:1029-1035`: the Magic branch sets `magic->set_depth(storage.depth)`. Correct.
3. `shader.cpp:1037-1046`: the Wave branch sets `wave_type`, `bands_direction`, `rings_direction` and `profile`. Correct.
4. `shader.cpp:1055-1061`: the Brick branch sets `offset`, `offset_freq`, `squash` and `squash_freq`. Correct.
5. `shader.cpp:1212-1281` and `:1283-1323`: the same ladders as N13. Correct.

Renames: the card requires each socket rename to be cited to `shader.cpp`. Two renames are cited elsewhere (see
findings 2 and 3).

**(4) Golden scenes and rulings.**
- Ruling 1: Gradient, Checker and Brick do not use a hash, so no quantization is needed. Checker's edge rule is
  derived in `golden_batch_14_scenes.py` (lines 13-22). I re-derived the nearest-centre distance: Checker at Scale 3
  has centres at (2i+1)/128 and edges at n/3, so the minimum of |3(2i+1) - 128n| is 1, giving 1/384 of Generated.
  Correct and well above the float32 ulp.
- Ruling 2: `golden_scenes.py` registers gradient, checker and brick only. Magic and Wave have no `GOLDEN_SCENES`
  entry and no committed test (`test_golden_batch_14.py` has `scene` parametrised over the three). Correct.
- Radiance: `EMISSION_STRENGTH = 0.5` (`golden_batch_14_scenes.py:33`). Correct.

**Findings (N14)**
1. **minor (message only, known and ruled)**. Commit `8c9006f`, golden table. The rows `Magic (Depth 3, Scale 4)` and
   `Wave Bands/Diagonal/Triangle (Scale 1)` are marked `Committed: yes`, with band ratios 26.06 and 4.125. Neither is
   committed: `golden_scenes.py` has no magic or wave entry, and `golden_batch_14_scenes.py:1-5` says so. Both
   rows would fail the band if committed, so the code is right and the table column is wrong.
2. **minor**. The Gradient row's `Factor` to `Fac` rename is cited only to the probe. `node_table.py:587-588` says
   "Blender's `Factor` output is the socket `Fac` (N14 probe)" and cites no `shader.cpp` line. The card requires
   every socket rename to cite `intern/cycles/blender/shader.cpp`. The Cycles-side Gradient output is not in
   `shader.cpp` either, so the citation would be to the probe or the `.inc`; either way the card's rule is unmet.
3. **minor**. The Wave profile rename `SIN` to `sine` (plus `SAW` and `TRI`) is cited to `WaveTextureNode.inc:28-31`
   (`node_table.py:346-349`, `_WAVE_PROFILE_NAMES`). The card's rule is `shader.cpp`; `shader.cpp:1037-1046` sets
   `wave->set_profile((NodeWaveProfile)storage.wave_profile)`, the cast that makes the mapping necessary. Minor, since
   the export test pins each value.
4. **minor**. `tests/blender/test_sync_shader_batch_14.py:174` asserts `_WAVE_PROFILE_NAMES == {"SIN": "sine", ...}`,
   a literal copy of the table under test. It proves nothing about Cycles. The export test
   (`test_the_wave_enums_export_each_value`, lines 296-327) does check the names through the export, so the coverage
   holds.

---

## N15 (600b655): PASS-with-minors

**(2) Enum and parameter export tests.**
- Environment `projection` (`EQUIRECTANGULAR`, `MIRROR_BALL`) and `interpolation` (`Closest`, `Linear`, `Cubic`,
  `Smart`): `test_the_environment_texture_enums_are_cycles_node_enum_names`, and the export lists in
  `test_the_environment_texture_export_lists_by_projection_and_interpolation` (parametrised over five projection and
  interpolation pairs, line 362 on).
- Environment non-default members: `image` present and absent, `colorspace` and `alpha_type` from the image class,
  both tested.
- Geometry has no parameter and no enum, so the card's getter and enum mutants do not apply (the commit says so).
  Each provided output (Position, Normal, Tangent, Incoming, Parametric) exports its link
  (`test_a_provided_geometry_output_exports_its_link`), and each unprovided output drops its link
  (`test_an_unprovided_geometry_output_drops_its_link`). Both are parametrised over every output.

Result: PASS.

**(3) Citations.**
1. `shader.cpp:972-1009` (Environment branch). The range is correct, but see finding 1: the range sets `animated`
   from `is_image_animated` at `:987`, which does not support the row's claim that `animated` is always `False`.
2. `shader.cpp:972` (mapping read). Correct.
3. `device_scene.cpp:296-312`: sync pushes only `ATTR_STD_GENERATED` and `ATTR_STD_UV` (lines 298-309). Correct.
4. `svm_nodes.toml:126-127`: `NODE_LIGHT_PATH`, unsupported, for Backfacing. Correct.
5. `EnvironmentTextureNode.image_params.inc:7` (`params.extension = EXTENSION_REPEAT`). Correct. Note that
   `image_params.inc:4` forwards `animated`, which bears on finding 1.
6. `shader_data.h:58` (`dPdu = 0` on the analytic branch) and `:83`, `:95` (`Ng = N`). Correct.

**(4) Golden scenes and rulings.**
- Ruling 3 (geometry on smooth surfaces): the Geometry scenes use a smooth-shaded UV sphere of radius 1.5 covering the
  ortho frame (`golden_batch_15_scenes.py` header and `SPHERE_RADIUS`, `SPHERE_SEGMENTS`, `SPHERE_RINGS`). Correct.
- Committed: `geometry_position` and `geometry_incoming`, plus Environment equirectangular and mirror ball. The
  committed list matches the commit table and `test_golden_batch_15.py`. Radiance is bounded (`0.5 + 0.125 * 1.5`
  and `0.25 * 1 + 0.5` are below 1). Per-channel variation holds.
- Gaps: `geometry_normal` and `geometry_tangent` are registered and not committed; `Parametric` is export only. The
  gaps table gives max |P-C|, band ratio, Cycles max and min, and distinct values. Correct for ruling 4.
- Environment: Closest interpolation with its reason cited (N10 ruling 3). `ENV_SHIFT_PIXELS` is the accepted
  quarter-pixel edge rule (known and ruled).

**Findings (N15)**
1. **minor**. `src/blender/addon/sync/shader/node_table.py:357-358` and `:377`. The Environment row hard-codes
   `"animated": False` and says "a still image (`shader.cpp:972-1009`)". That range sets `env->set_animated(
   is_image_animated(...))` at `shader.cpp:987`, and Cycles forwards it through `image_params.inc:4`. An image
   sequence or movie is therefore exported as still. The same choice in N10 (`node_table.py:322`) cites
   `shader.cpp:915`, which is `set_alpha_type`; the animated line is `shader.cpp:914`. The N10 cite is off by one
   and belongs to a prior batch. The N15 comment cites a range that does not establish "still".
2. **minor**. `src/blender/addon/sync/shader/node_table.py:616-619`. The comment says Blender's node "has only `Color`
   ... so `Alpha` has no socket to name", yet the row at `:618-619` lists `("Color", "Alpha")` as outputs. The row
   follows the card's rule (transcribe the vendored definition), and the test at
   `test_sync_shader_batch_15.py:295-305` explains it. The comment and the row disagree, and the test is the only
   place that says why. The probe result itself (outputs `['Color']`) is not re-checked here: the vendored tree
   has no node UI definitions.
3. **minor**. `src/blender/addon/sync/shader/node_table.py:470-471`. The reason for `("ShaderNodeNewGeometry", "True
   Normal")` quotes `ShaderData.Ng = N`. That field exists, so the output is provided in the wrong value rather than
   missing. The card asks for "the ShaderData field that is missing". The drop is the conservative choice, and the
   text is accurate, but it does not match the card's wording.
4. **minor**. Commit `600b655`, golden gaps. The `geometry_normal` and `geometry_tangent` rows do not report Cycles'
   own lever spread (the commit says "not measured"). Ruling 4 does not require it for geometry, but the same
   question as N13 and N14 applies: without it, the gap cannot be assigned to a B9 domain effect or to an evaluation
   difference. Measure with `measure_levers.py` before experiment 016 relies on the table.
5. **minor**. No `painterly_svm_has_case` quote for `NODE_GEOMETRY` or `NODE_TEX_ENVIRONMENT`, and no doctest added. The
   card requires the quote when the check is made. Not evidenced in the commit.

**Not verified here.** The bpy 5.2.2 probes behind N15's socket claims (Geometry's nine outputs, Environment's
`['Color']`) and the Blender-side Environment enum items. They are recorded in the test file's comments (lines 51-70
of `test_sync_shader_batch_15.py`) and were not re-run.

---

## Open questions for Opus

1. N15 `animated`: keep the N10 choice (documented as a still image), or read `is_image_animated` in both rows? If the
   choice stands, the comment should cite `shader.cpp:914` for N10 and say the flag is fixed false on purpose.
2. N13 and N15 gap rows: should Cycles' lever spread be measured before experiment 016 uses them?
3. N14 message table: amend the commit message, or record the correction in the EXP-016 notes. The code is correct.
