# V1X-VOLUMEPASS: a volume-only material passes through (D6)

Planned 2026-11-16 by Sonnet for a Haiku worker, from part C of `burst/v1x-closures:docs/tasks/V1X/CLOSURES-transmission.md`
and decision D6 option (b): Volume linked and Surface unlinked renders as one transparent lobe of weight 1, with a
warning. Both modes. Estimate: 3 hours, about 200 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md.

## Goal

A material whose Cycles output has Volume linked and Surface unlinked is a volume boundary in Cycles (`SD_HAS_ONLY_VOLUME`,
`scene/shader.cpp:656-658`): the ray passes through. Painterly renders it black today (`material.py`'s `_black()`, and the
zero-weight lobe of `collect.h:205-210` on the SVM path). After this card it is one `transparent` lobe of weight (1, 1, 1),
which draws no K, with one warning that the volume itself is not rendered. A material with neither input linked stays
black. No smallpaint parity scene has such a material.

## Read first

- SPEC §6 "Blender extras" as amended (S6-4, the volume bullet), `docs/decisions/V1X-closures.md` D6.
- Cycles: `scene/shader.cpp:656-658`, `kernel/integrator/surface_shader.h:1048-1050`,
  `kernel/integrator/shade_surface.h:637-648` and `:779`, `kernel/svm/closure.h:1311-1312` (volume closures on a surface
  are ignored).
- `src/blender/addon/sync/material.py:116-170` (`output_surface_node`, `_black`), `:229-260` (`material_lobes`),
  `:298-365` (`MaterialTable`: which path a material takes, node graph or constant mapping),
  `src/blender/addon/sync/shader/export.py` (when a node material is exported; `has_volume_connected` is a Cycles shader
  property: `src/cycles/shim/scene/shader.cpp:50-56`), `src/painterly/kernel/svm/collect.h` (the zero-weight fallback),
  `src/cycles/shim/scene/shader.cpp` (shader flags).

## Create / Modify

- Modify: `src/blender/addon/sync/material.py`, `src/blender/addon/sync/shader/export.py` (if the node path sees such
  materials), `src/painterly/kernel/svm/collect.h` (only if the node path needs the rule, step 3),
  `tests/blender/test_sync_node_materials.py` and `tests/blender/test_sync_lights_materials.py` only where a test pins
  volume-only as black (`grep -rn "Volume" tests/blender`).
- Create: `tests/blender/test_sync_volume_only.py`, `src/test/test_volume_only.cpp` (if step 3 applies; registered in
  `src/test/CMakeLists.txt`), `tests/blender_it/test_volume_only.py` (slow, optional: see step 5).
- Do not touch: `_painterly.pyi`, `types.h`, `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): the Blender identifier of the Material Output's Volume input from a probe
   (`.venv/bin/python -I` with `import bpy`: `bpy.data.materials.new(...)`, `use_nodes`, the Material Output node's
   `inputs` names); `output_surface_node`'s return for an unlinked Surface; the code that routes a material to the node
   path or the constant mapping (quote it).
2. Constant mapping: when `output_surface_node` is `None` and the output's Volume input is linked, return
   `[("transparent", (1.0, 1.0, 1.0), 0.0)]` with emission `(0, 0, 0)` and warn once ("volumes are not rendered; the
   volume's boundary is transparent"). A material with neither linked is unchanged.
3. Node path: decide from step 1's quote whether such a material reaches the SVM. If it does (the shader graph has a linked
   Volume and an unlinked Surface), `collect.h` must produce the transparent lobe when the shader's flags carry
   `SD_HAS_ONLY_VOLUME` (the shim sets it from `has_volume_connected` and the missing surface: quote how). If the node path
   never sees it, say so and add nothing to `collect.h`.
4. Python tests (`test_sync_volume_only.py`): volume-only gives one transparent lobe of weight 1 and one warning; neither
   linked stays black; Surface linked (with a Volume also linked) is unchanged and warns about the volume as today; the
   warning is once per material.
5. Slow test (only if a headless Cycles comparison is cheap, otherwise a doctest): a volume-only plane (a Volume Scatter or
   Principled Volume into the Volume input) in front of a diffuse wall under a constant world: both engines show the wall
   (ratio of eroded means, 8 vs 8 seeds, `compare_ensembles` at alpha 0.01 with the power guard; the plane must not
   darken the wall in Painterly). Cycles' volume-bounds crossing is counted separately from transparent bounces
   (`path_state.h:245-259`); in `bounce = cycles` this card's lobe counts as transparent (V1X-TRANSPDEPTH, if landed).
6. Mutations (scratch copies; each fails): the volume-only rule returning black; the rule applied when Surface is linked;
   the rule applied when neither is linked; the warning removed.
7. `make.sh check test-blender vendor-check audit` (add `blender-it` if step 5's slow test is present).

## Acceptance

1. All targets exit 0; parity unchanged. 2. Python tests (and the doctest, if any) pass; mutants fail. 3. Gate green for
the committed HEAD.

## Prerequisites

`steward: SPEC §6` (S6-4). Order hint: after V1X-TRANSPDEPTH for the transparent budget (not required).

## Commit

`V1X-VOLUMEPASS: a volume-only material is a transparent boundary (SPEC §6, D6)`.
