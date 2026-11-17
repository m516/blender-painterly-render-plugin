# V1X-LIGHTPATH: the Light Path node and the path state a node graph sees (R2)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 5 to 6 hours, about 450 lines changed (kernel 150, vendoring
via the tool, tests 300). This is the largest card of the wave; if the shim's integrator state needs more than 60 lines,
stop after step 3 and report what the state type needs.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R2;
`docs/tasks/V1X/NODES-batch-18.md` ("Light Path", blockers 1 and 2).

## Goal

A node graph sees the path state of the ray that made the hit (SPEC §6, proposed "Path state", S6-3): a camera ray at depth
0 (Is Camera Ray = 1); after that, the ray-type flags of the lobe that was sampled (diffuse; mirror gives glossy and
singular; glass gives transmission or reflection; transparent), Ray Depth, Diffuse, Glossy, Transmission and Transparent
Depth, and Ray Length. Is Shadow Ray is always 0. Both `bounce` modes. Light Path becomes a node row; Geometry's
Backfacing output (which compiles to `NODE_LIGHT_PATH`) becomes provided.

## Read first

- SPEC §6 (proposed S6-3 "Path state"), `docs/tasks/V1X/NODES-batch-18.md` "Light Path" (the 15-output table).
- Cycles: `kernel/svm/light_path.h` (`svm_node_light_path`, a template over the integrator state), `kernel/integrator/path_state.h`
  (`path_state_init`, `path_state_next`: how labels become `PATH_RAY_*` flags and which counter each lobe increments),
  `kernel/closure/bsdf.h` (the labels each closure type returns), `kernel/types.h` (`PATH_RAY_*`, `LABEL_*`).
- Painterly: `src/painterly/kernel/svm/hit_material.h` (`painterly_hit_material`: the call passes `nullptr`, visibility 0,
  flag 0), `src/painterly/kernel/svm/collect.h` (the two feature masks), `src/painterly/kernel/integrator/path.h`,
  `src/cycles/svm_nodes.toml` (the `unsupported` list), `src/cycles/shim/` (what `IntegratorState` is in the shim:
  `grep -rn "IntegratorState" src/cycles third_party/cycles/kernel/svm/light_path.h`).
- Tests that name Light Path as the "node with no row": `tests/blender/test_sync_shader_node_table.py:305-318`,
  `tests/blender/test_sync_node_materials.py` (lines 138, 237, 347, 360-362, 385-391, 543),
  `tests/blender/test_sync_lights_materials.py` (595-604, 976, 992).

## Create / Modify

- Vendor through `tools/vendor_sync.py` only (never edit `third_party/`): `kernel/svm/light_path.h`; the `NODE_LIGHT_PATH`
  and (if listed) `NODE_LIGHT_FALLOFF` cases of `kernel/svm/svm.h` if not yet present; the `LightPathNode` fragments of
  `scene/shader_nodes.cpp` (`node_define`, constructor, `constant_fold` if any, `compile` for SVM and OSL, as the other
  classes of batch 18 did). `src/cycles/svm_nodes.toml`: the include, the case, and remove `NODE_LIGHT_PATH` from
  `unsupported`. (Batch 21 already vendors `light_path.h` for Light Falloff: check `VENDORED.toml` first, and add only
  what is missing.)
- Modify: `src/painterly/kernel/svm/hit_material.h` (take a path state), `src/painterly/kernel/svm/collect.h` (the feature
  masks keep the Light Path feature), `src/painterly/kernel/integrator/path.h` (maintain the state), a new
  `src/painterly/kernel/integrator/path_state.h` (create), `src/blender/addon/sync/shader/node_table.py` (a `LightPath`
  row `ShaderNodeLightPath` -> `light_path` with its 15 outputs; remove the Backfacing entry of `UNPROVIDED_OUTPUTS`),
  the tests listed above (replace `ShaderNodeLightPath` by `ShaderNodeScript`, an OSL node Painterly can never export,
  changing only the node name in each expected message, as batch 11's ruling did).
- Create: `src/test/test_light_path.cpp` (registered in `src/test/CMakeLists.txt`), `tests/blender/test_sync_shader_light_path.py`,
  `tests/blender_it/golden_light_path_scenes.py`, `tests/blender_it/test_golden_light_path.py`, a registry entry in
  `tests/blender_it/golden_scenes.py`.
- Do not touch: `_painterly.pyi`, `types.h`, `third_party/` (except through the tool), `docs/spec.md`.

## Steps

1. Preconditions (quote): the type of the `state` argument of `svm_eval_nodes` in the shim and which `INTEGRATOR_STATE`
   reads `svm_node_light_path` makes; the `LABEL_*` each closure type's sampler returns for reflection, transmission and
   singular cases.
2. Vendor (above). Run `make.sh vendor-check` after.
3. Path state. `path_state.h` defines `PainterlyPathState { uint32_t flag; int bounce, diffuse_bounce, glossy_bounce,
   transmission_bounce, transparent_bounce; }` initialised for a camera ray (`flag = PATH_RAY_CAMERA | PATH_RAY_TRANSPARENT_BACKGROUND`
   as `path_state_init` sets it) and an update function applying `path_state_next`'s rules to the sampled lobe: diffuse
   `DIFFUSE|REFLECT` and `diffuse_bounce++`; mirror `GLOSSY|SINGULAR|REFLECT` and `glossy_bounce++`; glass `TRANSMIT` or
   `REFLECT` (and `SINGULAR` for the smooth lobe) with `transmission_bounce++` on refraction and `glossy_bounce++` on
   reflection, as the labels say; transparent adds `TRANSPARENT` and `transparent_bounce++` without incrementing `bounce`.
   `bounce` counts every non-transparent bounce. Counters and flags are Cycles' in both `bounce` modes. Map each
   `PainterlyPathState` field to what `svm_node_light_path` reads, building the shim's state object (a minimal
   `IntegratorStateCPU` on the stack) in `painterly_hit_material`. Ray Length reads `sd->ray_length` (already set).
4. In `painterly_trace_pixel`, keep one `PainterlyPathState` per call, pass it to `painterly_hit_material` and update it
   after the lobe is chosen and before the next iteration. Constant materials ignore it. Check by diff that the
   smallpaint branch's arithmetic is untouched.
5. Row and Geometry Backfacing: add the row, drop the `UNPROVIDED_OUTPUTS` Backfacing entry (V1X-BACKFACE supplies
   `SD_BACKFACING`; if it has not landed, keep the entry and say so in the commit).
6. Doctests (`test_light_path.cpp`): for each of the 15 outputs at depth 0 and after each lobe kind, the node's value
   equals Cycles' for the same flags and counters (compute the expectation in the test from `path_state_next`'s table);
   Is Shadow Ray and Is Volume Scatter Ray are 0 everywhere; a two-bounce path (camera -> diffuse -> diffuse) gives Ray
   Depth 1 then 2; a transparent hop does not change Ray Depth but changes Transparent Depth.
7. Golden scenes (the harness of batch 18): Is Camera Ray as a mix factor between two Emission colours on a plane seen
   directly (all 1); Ray Length on the perspective plane (use a Math node to scale into the band); and one two-bounce
   scene: a diffuse plane facing a mirror, where the plane's Is Glossy Ray (seen in the mirror) switches its colour. Each
   scene's expected bound is derived in the module, as the other golden modules do; a scene that misses the band goes
   in a Golden gaps table in the commit message (not a red test).
8. Mutations (scratch copies; each fails a test): Is Camera Ray always 1; the glossy flag missing on a mirror bounce;
   `bounce` incremented by a transparent hop; Is Shadow Ray 1; counters swapped (diffuse and glossy).
9. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance

1. All five targets exit 0; oracle, T5.4 and every earlier golden unchanged (the path state is invisible to materials
   that do not read Light Path).
2. The doctests, Python tests and goldens pass; every mutant fails.
3. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §6` (S6-3). Order hint: after V1X-BACKFACE (Geometry Backfacing) and V1X-CAMCLIP (Ray Length at depth 0).
Both are soft: the card says what to skip if they have not landed.

## Commit

`V1X-LIGHTPATH: the Light Path node and the path state of a node graph (SPEC §6, R2)`, with the mutant table and any
Golden gaps.
