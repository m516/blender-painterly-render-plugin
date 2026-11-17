# V1X-ATTRS: named attributes, the UV Map node's named maps, and Vertex Color

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 5 hours, about 400 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/tasks/V1X/NODES-batch-20.md` ("What each node
reads", "Which lookups Painterly provides", "Proposed amendment A20-1"); `docs/decisions/V1X-rulings-2026-11-16.md` R10.

## Goal

After V1X-MESHATTR the core holds named attributes. This card makes the nodes that read them correct: Attribute (GEOMETRY,
any name), UV Map with a named map, and the Color Attribute (Vertex Color) node, which batch 20 left unadded because every
lookup would have read "not found". The warnings for "not provided" lookups narrow to the cases that remain unprovided
(OBJECT, INSTANCER and VIEW_LAYER attributes; instanced UV).

## Read first

- `docs/tasks/V1X/NODES-batch-20.md` (the three nodes' Cycles mapping and the provided-lookups table), `docs/tasks/V1X/MESHATTR-mesh-attributes.md`.
- Cycles: `scene/shader_nodes.cpp:5171-5192` (`VertexColorNode::compile`), `kernel/svm/vertex_color.h`, `blender/shader.cpp:867-872`
  (Vertex Color), `:585-590` and `:127-143` (Attribute), `:1157-1163` (UV Map), `scene/svm.cpp:546-550`
  (`attribute_standard`).
- `src/blender/addon/sync/shader/node_table.py` (the Attribute and UV Map rows from batch 20 and the unprovided-lookups
  messages), `src/blender/addon/sync/shader/export.py`, `src/cycles/svm_nodes.toml`, `tests/blender/test_sync_shader_batch_20.py`,
  `tests/blender_it/golden_batch_20_scenes.py`.

## Create / Modify

- Vendor through `tools/vendor_sync.py` only: `kernel/svm/vertex_color.h` (`tools/vendor_sync.py add`), the `NODE_VERTEX_COLOR`
  case (`add-fragment kernel/svm/svm.h svm_case NODE_VERTEX_COLOR`), the `VertexColorNode` fragments of
  `scene/shader_nodes.cpp` (`node_define`, constructor, `attributes`, `compile` SVM and OSL, as batch 20 did for UV Map);
  `src/cycles/svm_nodes.toml` (the include and the case).
- Modify: `src/blender/addon/sync/shader/node_table.py` (a `ShaderNodeVertexColor` row, no linkable input, outputs `Color`,
  `Alpha`, getter `layer_name`; the "named map not provided" messages for UV Map and Attribute removed or narrowed to what
  MESHATTR leaves unprovided), `src/blender/addon/sync/shader/export.py`, `tests/blender/test_sync_shader_node_table.py` (guard
  sets), `tests/blender/test_sync_shader_batch_20.py`, `tests/blender_it/golden_batch_20_scenes.py`,
  `tests/blender_it/test_golden_batch_20.py`, `tests/blender_it/golden_scenes.py` (registration), `src/test/test_cycles_svm_batch_20.cpp`
  (create if absent: `ls src/test`), `src/test/CMakeLists.txt`.
- Do not touch: `_painterly.pyi`, `third_party/` (except through the tool), `docs/spec.md`.

## Steps

1. Preconditions (quote): the vendored count of `VertexColorNode` fragments (expect 0); the bpy identifiers of Color
   Attribute (`ShaderNodeVertexColor`: `layer_name`, outputs); the batch 20 unprovided-lookup messages and tests that pin
   them; that V1X-MESHATTR landed (`git log --grep V1X-MESHATTR`).
2. Vendor (above), then `make.sh vendor-check`.
3. Rows. Vertex Color: `layer_name` (empty means `ATTR_STD_VERTEX_COLOR`). Remove the unprovided messages for a named UV
   Map and a named GEOMETRY Attribute (they are provided when the mesh has the attribute and read "not found" otherwise, as
   Cycles'). Keep: OBJECT, INSTANCER and VIEW_LAYER prefixed names, and UV Map `from_instancer` on an instanced object.
4. Doctests: Vertex Color reads the default colour (std) and a named colour; a byte colour is converted sRGB to linear as
   Cycles' kernel does (exact against the vendored `kernel/svm/vertex_color.h`); a mesh without the attribute reads zero.
5. Golden scenes (batch 20's harness, B9's plane with two UV maps, the render one second): `uv_map_named` (the other map,
   by name, through Mapping into Emission), `attribute_named_uv` (Attribute with the first map's name), `vertex_color`
   (a plane with a float corner colour attribute of dyadic values; Color into Emission, the plane seen directly),
   `vertex_color_named`, `attribute_point_float` (a point-domain float attribute, `Fac` into Emission). Each bound derived
   in the module; a scene that misses goes in a Golden gaps table.
6. Mutations (scratch copies; each fails): the named map rewritten to the standard id; the colour attribute read as bytes
   without conversion; `layer_name` ignored; the vertex colour not requested by the sync (attribute absent).
7. `make.sh check test-blender blender-it vendor-check audit`.

## Acceptance

1. All targets exit 0; parity and earlier goldens unchanged. 2. The new goldens meet the band or are in the Golden gaps
table. 3. Mutants fail. 4. Gate green for the committed HEAD.

## Prerequisites

V1X-MESHATTR (and through it `steward: binding`).

## Commit

`V1X-ATTRS: named attributes, named UV maps and the Vertex Color node (R10, A20-1)`.
