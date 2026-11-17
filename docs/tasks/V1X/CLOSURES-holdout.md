# V1X-HOLDOUT: Holdout renders black, EEVEE-only nodes as Cycles treats them (D7)

Planned 2026-11-16 by Sonnet for a Haiku worker, from decision D7 option (c): Holdout renders black for now (film alpha
comes with the passes work later); EEVEE-only nodes as Cycles does. Estimate: 4 hours, about 300 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md.

## Goal

- A Holdout shader has no lobe, and a surface made only of holdout ends the path with its emission (black), as Cycles
  renders it with Film > Transparent off (`kernel/svm/closure.h:1453-1473` sets `SD_HOLDOUT` and allocates no BSDF).
  Painterly draws no K at such a vertex.
- EEVEE-only nodes that Cycles does not sync (EEVEE's Specular BSDF `ShaderNodeEeveeSpecular`, Shader to RGB
  `ShaderNodeShaderToRGB`) are absent in Cycles and their links are dropped (`blender/shader.cpp:1449-1452`). Cycles
  measured (R1/special, headless probe): an unlinked Surface renders 0.0, EEVEE Specular 0.0, Shader to RGB into an
  Emission colour 1.0 (link dropped, default white). Painterly renders 0.8 grey for both today (the constant-mapping
  fallback). After this card each such node warns once and renders as Cycles does.

`bounce = smallpaint` parity unchanged: no reference material uses these.

## Read first

- SPEC §6 "Blender extras" as amended (S6-4, the Holdout bullet), `docs/decisions/V1X-closures.md` D7 and its Cycles
  citations; `$MAIN/.cache/research/R1-shader-analogs/special/REPORT.md` (Holdout, EEVEE-only nodes) and its
  `blender/eevee_nodes_under_cycles.py` probe.
- Cycles: `scene/shader_nodes.cpp` (`HoldoutNode`: `node_define`, constructor, `compile` SVM and OSL),
  `kernel/svm/closure.h:1453-1473`, `kernel/integrator/shade_surface.h:98-118` (`integrate_surface_holdout`).
- `src/blender/addon/sync/shader/export.py` (how a node without a row sends the material to the constant fallback, and
  the `fallback_message` path), `src/blender/addon/sync/shader/node_table.py` (rows; `UNPROVIDED_OUTPUTS`),
  `src/blender/addon/sync/material.py:208-260` (`_shader`), `src/cycles/svm_nodes.toml` (`NODE_CLOSURE_HOLDOUT` is not a
  case today; check `unsupported`), `src/painterly/kernel/svm/collect.h`, `src/painterly/kernel/svm/hit_material.h`,
  `src/painterly/kernel/integrator/path.h`, `third_party/cycles/VENDORED.toml` (grep `HoldoutNode`).

## Create / Modify

- Vendor through `tools/vendor_sync.py` only: the `HoldoutNode` fragments of `scene/shader_nodes.cpp` (`node_define`,
  constructor, the two `compile`s) and the `NODE_CLOSURE_HOLDOUT` case of `kernel/svm/svm.h` if absent; add the case to
  `src/cycles/svm_nodes.toml` (and remove it from `unsupported` if listed there).
- Modify: `src/painterly/kernel/svm/collect.h` (`PainterlySvmMaterial::holdout`, set when `sd->flag & SD_HOLDOUT`),
  `src/painterly/kernel/svm/hit_material.h` (`PainterlyHitMaterial::holdout`), `src/painterly/kernel/integrator/path.h` (a
  hit with `holdout` and no collected lobe ends the path: `VERTEX_END` with the hit's emission, no K), 
  `src/blender/addon/sync/shader/node_table.py` (a `ShaderNodeHoldout` row, input `Weight`, output `Holdout`; the EEVEE
  node idnames in a new `EEVEE_ONLY_NODES` set with their messages), `src/blender/addon/sync/shader/export.py`,
  `src/blender/addon/sync/shader/flatten.py` if it decides which nodes exist (drop an EEVEE-only node and the links
  leaving it; one warning per node), `src/blender/addon/sync/material.py` (a Holdout in the constant mapping: black, with
  one warning), tests `tests/blender/test_sync_shader_node_table.py` (guard sets), `tests/blender/test_sync_node_materials.py`
  and `tests/blender/test_sync_lights_materials.py` only where a test pins the old grey fallback for these nodes.
- Create: `tests/blender/test_sync_shader_holdout.py`, `src/test/test_holdout.cpp` (registered in `src/test/CMakeLists.txt`),
  `tests/blender_it/test_holdout.py` (slow).
- Do not touch: `_painterly.pyi`, `types.h`, `third_party/` (except through the tool), `docs/spec.md`.

## Steps

1. Preconditions (quote): bpy identifiers of `ShaderNodeHoldout` (inputs, outputs) and of the two EEVEE nodes from a probe;
   the vendored count of `HoldoutNode` fragments (expect 0); how `export_graph` treats a node with no row.
2. Vendor, add the case, run `make.sh vendor-check`.
3. Core. `holdout` is true when `SD_HOLDOUT` is set. A hit where no closure became a lobe and `holdout` is set ends the path
   (`VERTEX_END`, emission only, K untouched). A hit with other closures plus holdout (Mix Shader of Holdout and Diffuse)
   keeps the other lobes: the holdout fraction is black, as in Cycles (it has no BSDF). A hit with no closure and no
   `SD_HOLDOUT` (an unlinked or black material) keeps today's zero-weight diffuse lobe (bit-identical).
4. Sync. EEVEE-only nodes: remove the node and drop its output links before export, so the consumer's socket default
   applies (Shader to RGB into Emission Color then reads the default white) and an EEVEE Specular linked to Surface leaves
   Surface unlinked (black). One warning per node ("EEVEE-only: Cycles does not sync it; its links are dropped").
5. Doctests: a holdout-only hit ends the path with its emission and `k_consumed` 0; Holdout + Diffuse (Mix 0.5) keeps the
   diffuse lobe; unlinked surface unchanged (stored table from `main`).
6. Python tests: the rows and messages; Shader to RGB's link dropped and the Emission colour default used; EEVEE Specular
   gives Surface unlinked; each warns once per node.
7. Slow test: three planes in front of a lit wall, each a separate material (Holdout; EEVEE Specular; Emission with
   Shader to RGB linked into its Color): Painterly vs Cycles, 8 vs 8 seeds, keys = each plane's eroded mask mean,
   `compare_ensembles` at alpha 0.01 with the power guard; no key rejected. Fix the scene first.
8. Mutations (scratch copies; each fails): holdout drawing K; holdout ending the path when other lobes exist; the EEVEE
   link kept; the warning removed; `SD_HOLDOUT` ignored (grey fallback).
9. `make.sh check test-blender blender-it vendor-check audit`.

## Acceptance

1. All targets exit 0; oracle, T5.4, goldens unchanged. 2. Tests pass; mutants fail. 3. The slow test passes.
4. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §6` (S6-4).

## Commit

`V1X-HOLDOUT: Holdout renders black and EEVEE-only nodes are dropped as Cycles drops them (SPEC §6, D7)`.
