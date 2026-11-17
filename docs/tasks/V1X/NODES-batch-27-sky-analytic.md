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

## Results (2026-11-17, Haiku worker): stopped at step 1, no code landed

Step 1 (preconditions) failed on the vendoring path, so steps 2-7 were not started. No file under `src/`, `tests/` or
`third_party/` changed. Measured at base `f120c34` (pinned Blender `d13f752e`):

1. **Preetham and Hosek-Wilkie are vendored nowhere.** `grep -c -i sky third_party/cycles/VENDORED.toml` is 0;
   `src/cycles/svm_nodes.toml` has no `NODE_TEX_SKY` case; `kernel/svm/sky.h` is not in `third_party/cycles/kernel/svm/`.
2. **The Hosek model is not under the pinned Cycles root.** `scene/shader_nodes.cpp:23` includes `sky_hosek.h` and `:24`
   includes `sky_nishita.h`; the Hosek precompute (`:764-804`) calls `SKY_arhosek_xyz_skymodelstate_alloc_init` and
   `SKY_arhosekskymodelstate_free`. Those are declared in `intern/sky/include/sky_hosek.h` (`:371`, `:380`), and the 9-coefficient
   tables are `datasetXYZ1..3` and `datasetXYZRad1..3` in `intern/sky/source/sky_hosek_data.h` (`:81-3821`, 76687 bytes),
   with `intern/sky/source/sky_hosek.cpp`. These are in Blender's `intern/sky/`, a sibling of `intern/cycles/`. The pinned
   checkout `.cache/vendor/blender-v5.2.2/intern/` holds `cycles/` and `CMakeLists.txt` only, and `git ls-tree HEAD intern/sky`
   lists the files (their blobs read locally).
3. **`tools/vendor_sync.py` cannot reach them.** `CHECKOUT_PREFIX` (`tools/vendor_sync.py:77`) knows `cycles` (root
   `intern/cycles`) and `sse2neon` only, and `_rel_path` refuses `../sky/...`. `add` and `add-fragment` take paths relative to
   the upstream root, so no existing call vendors `intern/sky`.
4. **The static-function question has an answer.** `FRAGMENT_KINDS` (`tools/vendor_sync.py:130`) includes `function`, so
   `sky_texture_precompute_preetham` (`shader_nodes.cpp:700-762`) and `..._hosek` (`:764-804`) can be vendored as `function`
   fragments. The Hosek one cannot compile until point 2 is vendored, so it is blocked by point 2, not by the kind.

### Proposed amendment (for Opus; a tool and manifest change, not a SPEC or CONTRACT change)

- `tools/vendor_sync.py`: add a second Blender upstream, `[upstream.blender_sky]` with `repo` and `tag = "v5.2.2"` and
  `commit = "d13f752e3b9c4f8c261cda552b1021f8bcc0382c"` (the same commit as `[upstream.cycles]`), `root = "intern/sky"`, and
  `CHECKOUT_PREFIX["blender_sky"] = "blender"` (the same checkout directory). Then `add --upstream blender_sky
  include/sky_hosek.h include/sky_nishita.h source/sky_hosek_data.h source/sky_math.h` (card 28 needs the Nishita header;
  card 27 needs the first two).
- The Hosek `.cpp` (`intern/sky/source/sky_hosek.cpp`) must be compiled into the core. That is a build-list change (the
  vendored CMake or `src/cycles/fragment_units.toml`), which needs its own ruling.
- Only then: the `NODE_TEX_SKY` case (`kernel/svm/sky.h`, `svm_case`), the `SkyTextureNode` node define, constructor,
  `simplify_settings`, `compile`, and the two precompute `function` fragments, and the row and tests the card lists.

### Open questions for Opus

- Approve the second upstream root (`blender_sky`) and the build-list change, or move the Hosek half to a card that owns them.
- Whether card 27 may land the Preetham half alone (its precompute and `sky_radiance_preetham` need no sky tables). The
  card does not allow a split and the row must still reject Hosek, so this is Opus's call.
