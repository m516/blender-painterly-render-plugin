# V1X-NODES batch 27: Sky Texture, Preetham and Hosek-Wilkie

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 3 hours, about 280 lines.

## Scope

`ShaderNodeTexSky` with `sky_type` PREETHAM or HOSEK_WILKIE (`SkyTextureNode`, `scene/shader_nodes.cpp:908-1100`).
Card 28 takes the two Nishita types; this card's row must reject them with a warning and the sky's default
colour so the node does not appear half-supported (the row exists after this card).

## What Cycles does

- Blender to Cycles: `blender/shader.cpp:1094-1113`: `sky_model` to `sky_type`, `sun_direction` normalized, `turbidity`,
  `ground_albedo`, plus the Nishita settings, and the texture mapping (`get_tex_mapping`).
- `SkyTextureNode::compile` (`:977-1058`): for PREETHAM and HOSEK, `sky_texture_precompute_preetham` (`:699-763`) and
  `sky_texture_precompute_hosek` (`:764-804`) fill a `SunSky` (phi, theta, radiance, three configs of 9, from the
  Hosek-Wilkie coefficient tables, which `sky_texture_precompute_hosek` includes) and `add_node_data`
  (`SVMNodeTexSkyPreethamData`). `svm_node_tex_sky` (`kernel/svm/sky.h:185-`; `sky_radiance_preetham` `:47-`,
  `sky_radiance_hosek` `:83-`) evaluates a direction.
- The Preetham/Hosek path reads no image and no light, so it is a plain SVM node: the host precompute is the only new code.

## Steps

1. Preconditions, plus: where Cycles' `SunSky` struct and `sky_texture_precompute_*` live (`scene/shader_nodes.cpp` statics;
   the Hosek tables `third_party/sky` or `util/sky_*`); whether `vendor_sync.py add-fragment ... member` can take a
   static function (it takes members; if not, propose the vendor_sync extension and stop, do not hand-edit).
2. Vendor `kernel/svm/sky.h` and its tables, `NODE_TEX_SKY` case, `SkyTextureNode` `node_define`, constructor,
   `simplify_settings`, `compile`, and the two precompute statics.
3. Row `ShaderNodeTexSky`: inputs `Vector`, outputs `Color`, getters for `sky_type`, `sun_direction` (from
   `sun_rotation` and `sun_elevation` in Blender 5.2, where `sun_direction` is derived: probe the property and
   follow `shader.cpp:1096-1099`), `turbidity`, `ground_albedo`, and the texture mapping parameters as the other
   texture rows (batch 13). For a Nishita type (card 28) export warns "needs batch 28" and the material
   takes the constant fallback.
4. World use: a Sky Texture in the world feeds Background Color (the common case). It is the world's `Color`, so the
   world's background evaluation must call the node with the camera ray direction (the same SVM entry as other world
   textures; check `export_world`).

## Tests, goldens, mutations

- Export: row; Preetham and Hosek export with their parameters; Nishita falls back with the warning.
- Doctest: both models against `svm_node_tex_sky` called on the precomputed `SunSky` of a fixed sun, 5 directions.
- Goldens: a world Sky Texture (Preetham, turbidity 3; Hosek-Wilkie, turbidity 3, albedo 0.3) viewed by a camera at the
  horizon, and the same texture on a plane's Color via Generated. Compare under the band; the Hosek tables are
  float tables, so band misses are likely only from the sin/cos approximations: record them.
- Mutations: swap turbidity and albedo; flip the model; drop the sun direction normalization.

## Results (2026-11-17, Haiku worker): landed

The card stopped at step 1 on 2026-11-17 (commit `756757b`, no code). This is the result of steps 1 to 7 on branch
`task/nb27`, squashed into one commit on top of `756757b`.

### Preconditions (step 1, quoted at base `f120c34`)

- `grep -c 'shader_nodes_cpp/[a-z_]*/SkyTextureNode[".]' third_party/cycles/VENDORED.toml`: 0.
- `NODE_TEX_SKY` cases in `src/cycles/svm_nodes.toml`: none (the count of `NODE_TEX_SKY` lines is 0).
- The Hosek model is outside the pinned Cycles root: `scene/shader_nodes.cpp:23` includes `sky_hosek.h`; the sources
  are `intern/sky/include/sky_hosek.h`, `intern/sky/source/sky_hosek_data.h` (76687 bytes) and
  `intern/sky/source/sky_hosek.cpp` (18383 bytes) in the pinned checkout (`d13f752e`).
- `tools/vendor_sync.py` `CHECKOUT_PREFIX` (`:77`) knew `cycles` and `sse2neon` only.

### What landed

- Second vendor upstream `blender_sky` (commit `3369335`): `CHECKOUT_PREFIX["blender_sky"] = "blender"` in
  `tools/vendor_sync.py:77`, and `[upstream.blender_sky]` (repo, tag `v5.2.2`, commit `d13f752e3b9c4f8c261cda552b1021f8bcc0382c`,
  root `intern/sky`) written by `render_manifest`. `tests/core/test_vendored.py` checks the round trip and the shared checkout.
- Hosek sources vendored flat into `third_party/cycles/sky/` (commit `1009204`): `sky_hosek.h`, `sky_hosek_data.h` and
  `sky_hosek.cpp`, with `sky_hosek.cpp` added to the explicit source list of `src/cycles/CMakeLists.txt`. Nishita
  (`sky_nishita.h`, `sky_math.h`) is not vendored (card 28). `THIRD_PARTY_NOTICES.md` has the BSD-3-Clause row for
  `third_party/cycles/sky/`.
- `tools/gen_fragment_units.py` gained the per-unit `tail_includes` key (commit `280ffd2`): paths relative to `src/`, emitted
  after the last fragment and the node registry, inside `CCL_NAMESPACE`. A unit without the key generates byte-identical
  text (the five units were regenerated and compared). `src/cycles/fragment_units.toml` uses it for the shim below. A
  `tail_includes` path may end in `.h`, `.cpp` or `.inc`. `tests/core/test_gen_fragment_units.py` passes.
- Vendored fragments (commit `86f7f6b`, `third_party/cycles/VENDORED.toml`): `kernel/svm/sky.h`, the `NODE_TEX_SKY` svm case,
  the `SunSky` span, `sky_spherical_coordinates`, `sky_perez_function`, `sky_texture_precompute_preetham`,
  `sky_texture_precompute_hosek`, and the `SkyTextureNode` node define, constructor and `simplify_settings`.
  `ImageHandle::clear()` (`src/cycles/shim/scene/image.h`) is the upstream method that `simplify_settings` calls.
- Shim compile, Preetham and Hosek-Wilkie only (`src/cycles/shim/scene/sky_texture_compile.inc`, appended through
  `tail_includes`, because the precompute helpers are file-static in `shader_nodes.cpp`): `SkyTextureNode::compile(SVMCompiler &)`
  is the upstream body (`scene/shader_nodes.cpp:977-1058`) without the Nishita branch. It throws `std::invalid_argument` for the
  Nishita types before the compiler is touched. `compile(OSLCompiler &)` throws `std::logic_error`, as `image_slot_nodes.cpp` does.
  Nishita is rejected, not vendored: the Nishita branch of `SkyTextureNode::compile` (`:983-1019`, `SkyLoader` and
  `ImageLoader`) belongs to card V1X-N28.
- Doctest `src/test/test_cycles_svm_batch_27.cpp`: one `SkyTextureNode` per direction through `PainterlySvmTestShaderManager`,
  the words read back from the stream, and the `svm_eval_nodes` colour equals a direct `svm_node_tex_sky` call, exact, for five
  directions. The colours vary across the directions. A Nishita type throws.
- Python row (commit `9d97dbf`): `ShaderNodeTexSky` is `NodeRow("sky_texture", ("Vector",), ("Color",), _sky_texture_parameters)`
  in `src/blender/addon/sync/shader/node_table.py`. `sun_direction` is normalized as `shader.cpp:1096-1099` does (a zero vector
  is returned unchanged). The texture mapping is not read, as in the batch 13 rows. The Nishita types
  (`SKY_BATCH_28_TYPES`) are left out of the export like the EEVEE-only nodes: no node, the links are dropped, and the consumer
  keeps its default. `batch_28_sky_messages` warns "needs batch 28" for each reached node, and `material.py` and `world.py`
  record it. `export_world` needed no change.
- Tests: `tests/blender/test_sync_shader_batch_27.py` (19 tests) and `tests/blender/test_sync_shader_node_table.py` (the guard
  gains `ShaderNodeTexSky` and `sky_texture`).
- Goldens (commit `ad79e7c`): `tests/blender_it/golden_batch_27_scenes.py`, registered in `golden_scenes.py`, and
  `tests/blender_it/test_golden_batch_27.py`. Four scenes: `sky_preetham_world`, `sky_hosek_world` (world Sky Texture, camera at
  the horizon looking +Y), `sky_preetham_plane` and `sky_hosek_plane` (Sky Texture Color on Emission, Generated Vector).
  Only `sky_hosek_world` is parametrised (`PASSING_SCENES`); the other three are in the golden-gap table below.
  `golden_rule.py` and the band are unchanged.

### bpy 5.2.2 probe (step 5, `.venv/bin/python -I`, a fresh `ShaderNodeTexSky` in a new world tree)

```
idname ShaderNodeTexSky bl_label Sky Texture
sky_type default MULTIPLE_SCATTERING
sky_type items ['SINGLE_SCATTERING', 'MULTIPLE_SCATTERING', 'PREETHAM', 'HOSEK_WILKIE']
sun_direction type FLOAT readonly False value (0.0, 0.0, 1.0)
sun_rotation type FLOAT readonly False value 0.0
sun_elevation type FLOAT readonly False value 0.2617993950843811
turbidity type FLOAT readonly False value 2.200000047683716
ground_albedo type FLOAT readonly False value 0.30000001192092896
inputs [('Vector', 'Vector', 'VECTOR')]
outputs [('Color', 'Color', 'RGBA')]
```

Setting `sun_elevation` or `sun_rotation` in background mode leaves `sun_direction` at (0, 0, 1); setting `sun_direction` to
(0, 2, 0) reads back (0, 2, 0). So `sun_direction` is a stored vector that the export reads and normalizes.

### Mutations (step 7)

Each mutant was applied to `src/blender/addon/sync/shader/node_table.py` in place, the test file was run, and the file was
restored with `cat` and `touch`. Baseline: `tests/blender/test_sync_shader_batch_27.py`, 19 passed.

| # | mutant | result | failing tests |
|---|---|---|---|
| 1 | turbidity and ground_albedo getters swapped | 4 failed, 15 passed | `test_the_preetham_sky_exports_these_lists`, `test_the_hosek_wilkie_sky_exports_these_lists`, `test_each_parameter_changes_the_exported_value[turbidity-changed1]`, `test_each_parameter_changes_the_exported_value[ground_albedo-changed2]` |
| 2 | hosek_wilkie exported as preetham (the code has no separate map; the mutant is a conditional on the `sky_type` line) | 3 failed, 16 passed | `test_the_sky_type_parameter[HOSEK_WILKIE-hosek_wilkie]`, `test_the_hosek_wilkie_sky_exports_these_lists`, `test_each_parameter_changes_the_exported_value[sky_type-changed0]` |
| 3 | sun_direction normalization dropped (`if length != 0.0:` replaced by `if False:`) | 3 failed, 16 passed | `test_the_preetham_sky_exports_these_lists`, `test_the_hosek_wilkie_sky_exports_these_lists`, `test_the_direction_is_normalized_not_dropped` |

After each revert `git status --short` was clean and the file was byte-identical to its committed form.

### Golden gaps (step 6, host run of `make.sh extension reference-blend`, then `test_golden_batch_27.py`)

| scene | max abs P-C | band | Cycles max radiance | reason |
|---|---|---|---|---|
| `sky_preetham_world` | 1.1641532182693481e-09 | 9.313225746154785e-10 | 0.5779320001602173 | misses the band; not parametrised |
| `sky_preetham_plane` | 0.0 | 9.313225746154785e-10 | 0.5759713053703308 | meets the band, but Cycles' colour image is spatially constant (3 distinct values, one per channel); not parametrised |
| `sky_hosek_plane` | 0.0 | 9.313225746154785e-10 | 0.07631658762693405 | meets the band, but spatially constant (3 distinct values); not parametrised |

`sky_hosek_world` meets the band and is parametrised.

### Inventory

`docs/tasks/V1X/NODES-inventory-2026-11-17.md`, the `ShaderNodeTexSky` cell: card 27 landed (Preetham and Hosek-Wilkie);
card 28 remains (Nishita single and multiple scattering).
