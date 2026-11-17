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
