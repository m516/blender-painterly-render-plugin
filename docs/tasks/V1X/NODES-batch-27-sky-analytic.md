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
