# V1X-NODES batch 28: Sky Texture, Nishita single and multiple scattering

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 4 hours, about 300 lines.

## Scope

`ShaderNodeTexSky` with `sky_type` SINGLE_SCATTERING and MULTIPLE_SCATTERING; the Sun Disc (`sun_disc`, `sun_size`,
`sun_intensity`), `sun_elevation`, `sun_rotation`, `altitude`, `air_density`, `aerosol_density`, `ozone_density`.

## Prerequisite

Card 27 (the row, the `NODE_TEX_SKY` case and the evaluator).

## What Cycles does

- `sky_texture_precompute_nishita` (`scene/shader_nodes.cpp:805-857`) fills `SunSky::nishita_data[11]`: the sun's angular
  diameter, intensity, elevation and rotation, the earth intersection angle, and the pixel bottom/top colours
  (it calls the Nishita model of `intern/sky` for the sun colours and the pixel colours).
- MULTIPLE_SCATTERING also bakes a 2D image: `SkyLoader` (`scene/image_sky.h:11-27`, `scene/image_sky.cpp`) renders the sky
  into an image added by `image_manager->add_image` (`shader_nodes.cpp:1003-1018`), whose slot goes into
  `SVMNodeTexSkyNishitaData.texture_id` (`:1043-1056`). SINGLE_SCATTERING evaluates in the kernel from `nishita_data` alone
  (`kernel/svm/sky.h:102-`, `sky_radiance_nishita`), the sun disc included (`sun_disc`, an extra term at the sun direction).
- It uses `intern/sky` (the Nishita C++ model), not part of the Cycles tree: the worker checks whether it is vendored
  or reachable under `$MAIN/.cache/vendor/blender-v5.2.2/intern/sky`.

## Steps

1. Preconditions; find how Painterly adds images (`add_image` in the binding; images are host pixels from Blender): for
   MULTIPLE_SCATTERING the add-on cannot call the C++ `SkyLoader`, so either (a) vendor `image_sky.cpp` and the sky model through
   `vendor_sync.py` and let the shim's image manager run the loader, or (b) propose a binding that takes a generated image
   (contract change: write it as a proposal and stop that type). Do (a) if the vendoring rules allow; SINGLE_SCATTERING
   needs neither.
2. Do SINGLE_SCATTERING first (all of its numbers are data), then MULTIPLE_SCATTERING.
3. Getters for the Nishita parameters; remove card 27's "needs batch 28" fallback for the types done here.

## Tests, goldens, mutations

- Export: every parameter; both types.
- Doctest: `svm_node_tex_sky` for each type against the vendored functions on the precomputed data, 5 directions, with the sun
  disc on and off.
- Goldens: world Sky Texture, each type, camera at the horizon with the sun at 15 degrees, and a plane's Color via a
  direction input. MULTIPLE_SCATTERING bakes a float image, so its result follows the image sampler (batch 10): a miss is a
  gap with its numbers.
- Mutations: drop the sun disc term; swap `air_density` and `aerosol_density`; use elevation as rotation.

## Results (2026-11-17, task/nb28)

### Golden scenes

Band: 2^-30 = 9.313225746154785e-10 (golden_rule.BAND). Cycles' radiance is capped at SKY_CLAMP = 0.5, inside
DOMAIN_MAX. Measured by `pytest tests/blender_it/test_golden_batch_28.py` with `BLENDER` set (the two committed
scenes ran in 3.4 s; the two gaps in 4.8 s, each in the foreground).

| scene | committed or gap | max\|P-C\| | ratio to 2^-30 | cycles_max |
|---|---|---|---|---|
| sky_single_scattering_plane | committed | 0.0 | 0.0 | 0.5 |
| sky_multiple_scattering_plane | committed | 0.0 | 0.0 | 0.5 |
| sky_single_scattering_world | gap (misses the band; radiance in domain) | 2.7939677238464355e-09 | 3.0 | 0.5 |
| sky_multiple_scattering_world | gap (misses the band; radiance in domain) | 3.3760443329811096e-09 | 3.625 | 0.5 |

The world scenes' gap is a few float32 ulps at radiance near 0.03 (Painterly's camera rays are double precision,
Cycles' are float). The band is not widened.

### Mutations

Each mutant was applied, its test run, and the file restored with `git checkout` and `touch` in one shell command. The
C++ mutants were rebuilt with `make build` after the mutation and again after the restore. The three card mutants (M1-M3)
and the three enum and getter mutants (M4-M6) are Python mutants of `src/blender/addon/sync/shader/node_table.py`; M7 and
M8 are C++ mutants. No test was strengthened: every mutant was caught by the first test named below.

| mutant | change | failing test | restored, test passes again |
|---|---|---|---|
| M1 (card) | export `sun_disc` as the constant `False` | `test_a_fresh_node_exports_blenders_defaults` | yes |
| M2 (card) | `air_density` reads `aerosol_density`, and `aerosol_density` reads `air_density` | `test_each_nishita_type_exports_every_member[SINGLE_SCATTERING]` | yes |
| M3 (card) | `sun_rotation` reads `sun_elevation` | `test_a_fresh_node_exports_blenders_defaults` | yes |
| M4 (enum) | `sky_type` is the constant `'multiple_scattering'` | `test_each_nishita_type_exports_every_member[SINGLE_SCATTERING]` | yes |
| M5 (socket name) | the row's outputs become `("Colour",)` | `test_the_row_is_the_vendored_node_definition` | yes |
| M6 (getter) | `sun_size` reads `sun_intensity` | `test_a_fresh_node_exports_blenders_defaults` | yes |
| M7 (shim conform) | the first `data[i * 4 + 3] = 1.0f;` in `src/cycles/shim/scene/image.cpp` (the RGB-to-RGBA loop) becomes `0.0f` | `cycles svm batch 28: the sky texture is SkyLoader's texels, RGB with alpha 1` (131072 mismatches) | yes, rebuilt |
| M8 (device update order) | `src/painterly/scene/device_scene.cpp` replaced by its f120c34 version (copy before compile) | `painterly svm world sky: the device update holds the texture that compile adds` (`REQUIRE(ds.cycles_image_textures.size() == 1)`, got 0) | yes, rebuilt |

### What landed

Card 27 runs in wave 2, after this card, and both cards need the same foundation (one `SkyTextureNode::compile` serves all
four sky types), so this card built it:

- the vendor_sync `add-upstream` command and the `sky` upstream (the `blender-v5.2.2` checkout, root `intern/sky`);
- `intern/sky` as the `cycles_sky` library, with its seven files and the licence rows and LICENSES texts they need;
- `kernel/svm/sky.h` and `scene/image_sky` (the vendored `SkyLoader`);
- `NODE_TEX_SKY`, the `SkyTextureNode` fragments and the `ShaderNodeTexSky` row, getters and export;
- the Sky Texture doctests and golden scenes for single and multiple scattering.

### Deviations and open questions

Deviations from the card:

1. SINGLE_SCATTERING bakes a texture too in v5.2.2 (`kernel/svm/sky.h:177-178` samples `texture_id` for every Nishita
   type; `scene/image_sky.cpp:44-70` bakes either model into a 512x256 texture). The card said it needs no image. Both
   types use the loader path.
2. The shim ImageManager gained a loader path (`add_image` takes a loader), `ImageHandle::clear()` and `conform_pixels()`,
   and a shim `util/image_metadata.h`, because the upstream one needs OpenImageIO. `SkyTextureNode`'s OSL compile throws, as
   the image nodes' do.
3. `PainterlyScene::device_update` copied the host image arrays before the shader manager compiles the shaders, so an image
   that compile adds never reached the kernel. The copy now comes after the compile, with a doctest that fails without the
   move (mutant M8).

Open questions for Opus:

- `third_party/cycles/README.md`'s licence section should name `sky/` (not hand-edited here).
- `Scene.add_image` returns the image's index in the kernel `image_textures` array (the `.pyi`). A Sky node compiled during
  `device_update` also adds an image, so an `add_image` call after a `device_update` without `clear()` no longer returns
  the kernel index. Binding steward to decide.
- Card 27 should merge `task/nb28` first and then add only the Preetham and Hosek-Wilkie tests.
- nb22's planned test must use `ShaderNodeTexIES` (not Sky) as its unknown-node example. This card already switched
  `test_sync_shader_export.py` and `test_sync_node_materials.py` to IES.
