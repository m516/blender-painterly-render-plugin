# V1X-NORMALMAP: tangent-space Normal Map with the UV tangents of V1X-MESHATTR

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 4 hours, about 300 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/tasks/V1X/NODES-batch-19.md` (Normal Map and Tangent
in tangent space, "Proposed SPEC amendments" 3, Golden gaps); `docs/decisions/V1X-rulings-2026-11-16.md` R10 and M1.

## Goal

Normal Map in tangent space and Tangent in UV Map mode read `ATTR_STD_UV_TANGENT` and `ATTR_STD_UV_TANGENT_SIGN` (or the
`<map>.tangent` named twins). After V1X-MESHATTR the sync can export them; this card makes the node rows use them, removes
the "tangent space is lost" warnings, and checks the two nodes against Cycles on golden scenes. With V1X-LOBENORMAL the
mapped normal affects lighting in both modes (M1).

## Read first

- `docs/tasks/V1X/NODES-batch-19.md` ("How Cycles evaluates them", "Outcome", the Golden gaps of Tangent radial and the six
  Normal Map scenes: 5.4-7.6 band units, cause undiagnosed), `docs/tasks/V1X/MESHATTR-mesh-attributes.md`.
- Cycles: `scene/shader_nodes.cpp:7737-7860` (`NormalMapNode::attributes`, `compile`), `kernel/svm/tex_coord.h`
  (`svm_node_normal_map`, `svm_node_tangent`), `blender/mesh.cpp:666-690`, `blender/shader.cpp:1134-1142`.
- `src/blender/addon/sync/shader/export.py:371-430` (the warnings for tangent-space Normal Map and UV-map Tangent),
  `src/blender/addon/sync/shader/node_table.py:1038-1060` (the getters), `tests/blender/test_sync_shader_batch_19.py`,
  `tests/blender_it/golden_batch_19_scenes.py`.

## Create / Modify

- Modify: `src/blender/addon/sync/shader/export.py` (drop the two warnings when the mesh has the tangent: the export does
  not know the mesh; so drop them unconditionally after step 1 shows the sync exports the tangent whenever a shader needs
  it), `src/blender/addon/sync/shader/node_table.py` (only if the Tangent row's attribute name or the Normal Map's `attribute`
  parameter needs the `<map>.tangent` form: quote `scene/shader_nodes.cpp:7737-7799` and the getter),
  `src/blender/addon/sync/geometry.py` and `sync/material.py` only if V1X-MESHATTR left a hook, `tests/blender/test_sync_shader_batch_19.py`,
  `tests/blender_it/golden_batch_19_scenes.py`, `tests/blender_it/test_golden_batch_19.py`, `src/test/test_cycles_svm_batch_19.cpp`
  (create if it does not exist; check `ls src/test`).
- Create: `tests/blender_it/test_normal_map_it.py` (slow).
- Do not touch: `_painterly.pyi`, `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): that `geometry.py` exports `uv_tangent` and `uv_tangent_sign` on a mesh whose shader has a
   tangent-space Normal Map (run the V1X-MESHATTR test); the two warnings' conditions; the 2026-11-05 batch 19 golden gap
   numbers.
2. Re-measure the batch-19 golden gaps (Tangent radial; Normal Map in the four non-tangent spaces plus tangent) on a
   mesh with real tangents: the tangent-space scenes are now computable. Report each scene's max |P - C| in band units. Do
   not widen the band; scenes that miss go in a Golden gaps table with numbers (the batch-19 cause is undiagnosed: if one
   shows a systematic difference, say what it correlates with: the sign, the bitangent, the base).
3. Add golden scenes: `normal_map_tangent` (a flat-shaded plane with a known tangent basis and a Normal Map image of constant
   dyadic colour, the result read as a value: Normal Map's output dotted with a fixed vector), `normal_map_tangent_strength`
   (Strength 0.5), `normal_map_tangent_dx` (DirectX convention), `tangent_uv_map` (Tangent in UV Map mode), each in the
   band's domain. The expected bound is derived in the module as the other golden modules do.
4. Remove the two warnings (their messages and the tests that pin them); the Displacement-method warnings stay.
5. Slow test (`test_normal_map_it.py`): a plane with a tangent-space normal map of a tilted constant colour lit by a point
   light, `bounce = cycles` (needs V1X-LOBENORMAL), n = 8 seeds at 256 passes vs Cycles 8 at 512 (Clamp 0), keys = the
   plane's eroded mean, `compare_ensembles` at alpha 0.01 with the power guard; and a flat-normal control that must differ.
6. Mutations (scratch copies; each fails): the tangent sign ignored; `<map>.tangent` replaced by the render-map tangent;
   the warning left in; DirectX convention not inverting green.
7. `make.sh check test-blender blender-it vendor-check audit`.

## Acceptance

1. All targets exit 0; parity and earlier goldens unchanged. 2. The new goldens meet the band, or are in the Golden gaps
table with numbers. 3. The slow test passes. 4. Gate green for the committed HEAD.

## Prerequisites

V1X-MESHATTR (tangent export); V1X-LOBENORMAL (lighting); `steward: binding` (through MESHATTR).

## Commit

`V1X-NORMALMAP: tangent-space Normal Map and UV-map Tangent read the UV tangents (R10, M1)`.
