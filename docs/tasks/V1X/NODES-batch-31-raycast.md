# V1X-NODES batch 31: Raycast

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 3 hours, about 220 lines.

## Scope

`ShaderNodeRaycast` (`RaycastNode`, `scene/shader_nodes.cpp:8206-8340`).

## Prerequisite

Card 30's `scene_intersect_local` and the ray-trace feature flag.

## What Cycles does

- `blender/shader.cpp:1186-1191`: `only_local = custom1`, and `raycast_add_output_attribute_sockets` (the node's
  Attribute outputs). Inputs `Position` (default: P), `Direction` (N), `Length` (1); outputs `Is Hit`, `Self Hit`,
  `Hit Distance`, `Hit Position`, `Hit Normal`, plus one output per attribute the user adds.
- `svm_node_raycast` (`kernel/svm/raycast.h:109-`) traces one ray with `scene_intersect_local` (`:72`) or `scene_intersect`
  (`:82`) and reads attributes at the hit (`NODE_ATTR`-like lookup in `:24-`).

## Steps

1. Preconditions; the Attribute outputs need `meshattr`'s named attributes and an attribute map entry at the hit
   object: do the five fixed outputs first, and warn "Raycast attribute outputs are not synced" for the rest.
2. Vendor `raycast.h`, `NODE_RAYCAST`, the `node_define` and `compile`.
3. Row: the three inputs and five fixed outputs; `only_local` getter; the per-attribute sockets are the
   same Blender sockets as the Attribute node's and out of scope here.

## Tests, goldens, mutations

- Export: row; `only_local`; a Raycast with attribute sockets warns once.
- Doctest: Is Hit, Self Hit, Hit Distance, Hit Position, Hit Normal on two scenes (a plane in front, a miss).
- Goldens: `raycast_hit_distance` (Hit Distance of a ray down onto a ground plane, through a ramp, `Length` 5): the
  result is a smooth function; Is Hit through a Mix. Compare under the band.
- Mutations: swap `only_local`; return `Is Hit` for `Self Hit`; skip the `Length` limit.

## Results (2026-11-17)

Preconditions. At f120c34, `grep -c 'shader_nodes_cpp/[a-z_]*/RaycastNode[".]' third_party/cycles/VENDORED.toml` was 0; it is 7 now (the
RaycastNode fragments in the vendored `scene/shader_nodes.cpp`). `NODE_RAYCAST` was not in `src/cycles/svm_nodes.toml` at f120c34; it is at
`src/cycles/svm_nodes.toml:189`.

Blender probe (bpy 5.2.2). The ShaderNodeRaycast inputs are Position and Direction (both `hide_value`, so unlinked they read P and N), Length
1.0, and the virtual `__extend__`. The outputs are Is Hit, Self Hit, Hit Distance, Hit Position, Hit Normal and `__extend__`. The property is
`only_local`, default False. A sample attribute item adds the string input Value_N and the output Attribute_N.

Prerequisite. Card 30 stopped at its probe (c104550) and landed no code, so this card carries the ray-trace bridge itself: `raytrace_shim.h`
(`src/painterly/kernel/bvh/raytrace_shim.h`, with `ray_length = isect->t` at :263), the RAYTRACE entry in the surface mask,
`bvh_layout = BVH_LAYOUT_EMBREE` set in the device update (`src/painterly/scene/device_scene.cpp:744`, so it survives the globals copy), the
three marker shims (`kernel/bvh/bvh.h`, `kernel/geom/shader_data.h`, `kernel/integrator/path_state.h`), and `raycast_state.h` with the
`svm_raycast` overload for `const PainterlyPathState *`.

Ruling (Opus escalation planner) on the step-4 proposal, which this branch removes: `--unguard MACRO` on `add-fragment` and `extract`, with
`UNGUARDABLE_MACROS = {__SHADER_RAYTRACE__}` (`tools/vendor_sync.py:160`; the macro is defined unconditionally at upstream
`kernel/features.h:131`). The manifest entry records `unguard`, so check and sync re-extract the fragment the same way. `NODE_RAYCAST` is
upstream `kernel/svm/svm.h:575-580`. The default refusal ("lies inside a preprocessor conditional") and its tests are unchanged.

Gaps that are not goldens. A Raycast from an analytic shading point never hits (`kernel/svm/raycast.h:35`). `only_local` never returns
analytic primitives. `scene_intersect` ignores visibility. `scene_intersect_local` returns at most one hit, and the Raycast asks for one
(`raycast.h:72`). Sample attribute outputs are not synced: Blender-side they warn once per reached Raycast
(`src/blender/addon/sync/shader/export.py:431`) and their links are dropped.

Opus's ruling on the golden miss (2026-11-17): Painterly keeps reporting the geometry on an exact shared-edge origin (no self hit),
a known divergence from Cycles' t = 0 self-hit on a measure-zero set (the pixel centres on a shared triangle edge). The goldens avoid that
set by the re-triangulation below; the divergence is not fixed in the engine.

Goldens (Blender 5.2.2, band 2^-30 = 9.313225746154785e-10, golden_rule.max_abs_difference, measured 2026-11-17). The first
run missed the band on both scenes, with the numbers below before the fix. The cause was not a 255 scaling. The harness maps
Cycles' radiance with golden_rule.scene_linear (C / 255, the film's byte scale), and Painterly already equals that mapping on
every pixel. The miss came from 64 pixel centres on the diagonal x - y = 1, where GoldenPlane's own two-triangle diagonal runs
(golden_batch_31_scenes.py, GoldenPlane edge). A ray cast from such a centre starts on that shared edge. Cycles' Raycast reported
a hit at t = 0 there (Hit Distance 0, the ramp's low colour in raycast_hit_distance; Is Hit 1 in raycast_is_hit). Painterly
reports the geometry (no self hit). Every off-diagonal pixel of both scenes met the band before the fix (max 1.16e-10 for
raycast_hit_distance, 0.0 for raycast_is_hit).

The fix is in the scene (test harness, not the engine or a golden): the scene re-triangulates GoldenPlane as a fan of its four
corners and one centre vertex off the pixel grid (PLANE_FAN_CENTRE, PLANE_FAN_TRIANGLES). Nearest pixel centre to any spoke:
4.1e-4 world units. The band and the alpha checks are unchanged.

| scene | before fix | after fix | status |
|---|---|---|---|
| raycast_hit_distance | 0.0027090993826277554 (64 diagonal pixels, 2.908873e+06 band units) | 2.3283064365386963e-10 | PASS |
| raycast_is_hit | 0.0019607843132689595 (24 diagonal pixels, 2.105376e+06 band units) | 0.0 | PASS |

PASSING_SCENES = both scenes in tests/blender_it/test_golden_batch_31.py.

Verified (Blender 5.2.2, commit cd73d67):
- make.sh build lint: exit 0, "All checks passed!" (ruff); clang-format --dry-run silent.
- make.sh extension reference-blend: exit 0.
- BLENDER=... pytest tests/blender_it/test_golden_batch_31.py: "2 passed in 2.42s".
- pytest tests/blender/test_sync_shader_batch_31.py test_sync_shader_node_table.py (unmutated, restored tree): 14 passed.
- Mutants (apply and revert in one command, git checkout plus touch): M1 only_local inverted, 4 tests failed; M2 Is Hit/Self Hit
  swapped, 1 failed; M3 tmax 1e300, painterly_tests 1 test case failed; M4 ray_length = t removed, 2 test cases failed. Restored
  tree: painterly_tests all 444 passed (334067 assertions).

Not run at cd73d67: make.sh check, test-blender, vendor-check, audit, blender-it, gate.sh (reserved for the coordinator).

Mutations (scratch copies, fresh mtime on restore): M1 only_local inverted, killed by 4 tests; M2 Is Hit and Self Hit order
swapped, killed by 1 test; M3 Length limit removed, killed by the batch-31 doctest; M4 ray_length = t removed, killed by 2 of 10
Raycast shim tests. None survived.
