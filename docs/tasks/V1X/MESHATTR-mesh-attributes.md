# V1X-MESHATTR: named mesh attributes, UV maps and UV tangents (R10, A20-1)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 6 hours, about 500 lines changed (core 200, add-on 120,
tests 180). Split at step 4 if the core part alone takes more than four hours: commit the core with `attributes`
accepted and stored, then the sync.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R10;
`docs/tasks/V1X/NODES-batch-20.md` ("Proposed amendment A20-1"); `docs/proposals/binding-revision-1.md`.

## Goal

`Scene.add_mesh(..., attributes=[(name, domain, std, data), ...])` stores named per-mesh attributes in the kernel arrays
Cycles' `geometry_attributes.cpp` fills, resolves each name to the id the SVM looks up, and the Blender sync exports the
attributes the exported shaders request: every UV map by name, generic attributes and the default colour attribute, and the
active render UV map's tangent and tangent sign. After this card the Attribute node, the UV Map node with a named map,
and (with V1X-ATTRS) Vertex Color read the data Cycles reads. This card adds no node.

## Read first

- `docs/proposals/binding-revision-1.md` (the diff and the choices), `docs/tasks/V1X/NODES-batch-20.md` (what Cycles
  exports, what Painterly has).
- Cycles: `blender/mesh.cpp:90-318` (attribute export), `:666-690` (tangents), `scene/geometry_attributes.cpp:144-275`
  and `:417-421` (device arrays, element offsets), `scene/shader.cpp:483-497` (`get_attribute_id`),
  `scene/shader_nodes.cpp:7737-7799` (`NormalMapNode::attributes` and `compile`: which names a tangent lookup uses),
  `scene/attribute.cpp:700-716`, `:820-845`.
- Painterly: `src/painterly/scene/device_scene.cpp:288-312` (the two entries written today), `src/painterly/scene/mesh.{h,cpp}`,
  `src/painterly/scene/scene.{h,cpp}`, `src/cycles/shim/scene/attribute.{h,cpp}`, `src/blender/python.cpp:1336-1410`
  (`add_mesh`), `src/blender/addon/sync/geometry.py:226-251`, `src/blender/addon/sync/material.py`,
  `src/blender/addon/sync/shader/export.py`.

## Create / Modify

- Modify: `src/painterly/scene/mesh.{h,cpp}` (store entries), `src/painterly/scene/device_scene.{h,cpp}` (new device arrays
  `attributes_float`, `attributes_float4`, `attributes_uchar4`, and the map pairs), `src/painterly/scene/scene.{h,cpp}`,
  `src/blender/python.cpp` (`add_mesh`'s `attributes`), `src/cycles/shim/scene/attribute.{h,cpp}` and
  `src/cycles/shim/scene/shader.cpp` if a name -> id lookup is missing (`get_attribute_id` exists),
  `src/blender/addon/sync/geometry.py`, `src/blender/addon/sync/material.py` and `src/blender/addon/sync/shader/export.py`
  (collect requested attribute names), `tests/blender/test_sync_geometry.py`, `src/test/test_scene.cpp`,
  `src/test/test_svm_tex_coord_hits.cpp`, `src/test/CMakeLists.txt`.
- Create: `src/test/test_mesh_attributes.cpp`, `tests/blender/test_sync_attributes.py`.
- Do not touch: `_painterly.pyi` (the steward commit has the signature), `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): the `attributes` stub's behaviour in `python.cpp`; the existing attribute-map code at
   `device_scene.cpp:288-312`; the kernel arrays that exist for attributes (`grep -n "attributes_" src/painterly/kernel/globals.h src/cycles/shim -r`).
2. Core storage. Per entry: validate (name unique; `std` unique; `std` implies domain, `k` and dtype: `uv` corner float
   k=2, `vertex_color` corner float k=4 or uint8 (T,3,4), `uv_tangent` corner float k=3, `uv_tangent_sign` corner float
   k=1; shapes `(V,k)`, `(T,k)`, `(T,3,k)`); `uv` together with `corner_uvs` is a ValueError. Copy the data into the mesh.
3. Device update. Push each entry into the Cycles arrays at `geometry_attributes.cpp`'s offsets (corner `-3 * tri_offset`,
   face `-tri_offset`, as upstream's corrections), write one map pair under `get_attribute_id(ustring(name))`, and a
   second pair under the standard id when `std` is set (`ATTR_STD_UV`, `ATTR_STD_VERTEX_COLOR`, `ATTR_STD_UV_TANGENT`
   and `ATTR_STD_UV_TANGENT_UNDISPLACED`, `ATTR_STD_UV_TANGENT_SIGN` and its undisplaced twin). For a named entry whose
   name ends `.tangent` or `.tangent_sign`, also register the `.undisplaced_tangent` and `.undisplaced_tangent_sign`
   names (same data). Check what the undisplaced Normal Map base reads as its normal (`kernel/svm/tangent.h` or
   `normal.h`, `use_original_base`; `ATTR_STD_NORMAL_UNDISPLACED`, a vertex-normal element) and register it from the
   mesh's corner normals if the kernel needs it; quote what you find. `corner_uvs` keeps its current path.
4. Doctests (`test_mesh_attributes.cpp`): each domain and component count is read back by `svm_node_attr` through the
   SVM (use the scene builders of `test_svm_tex_coord_hits.cpp`) exactly; a byte colour reads as the sRGB-to-linear of
   `bytes / 255` (Cycles' conversion); a name no mesh has reads "not found" (zero); two meshes with different attribute
   sets in one scene read their own; the validation errors of step 2.
5. Add-on. `geometry.py`: export, for each evaluated mesh, only the attributes that the scene's shaders request
   (`Mesh::need_attribute`): collect the `attribute` parameters of every Attribute, UV Map and Vertex Color node
   (after `blender_attribute_name_add_type`, as `node_table.py` exports them), the UV map of every Normal Map in tangent
   space and every Tangent in UV Map mode (`<map>.tangent`, `<map>.tangent_sign`), and the default tangent when the
   active render map is needed. UV maps other than the render map go in by name; the render map stays `corner_uvs`.
   Tangents: `Mesh.calc_tangents(uvmap=...)` then `loop.tangent` and `loop.bitangent_sign` gathered by the loop-triangle
   corners (Cycles uses MikkTSpace through the same Blender call; quote `blender/mesh.cpp:666-690` for the ordering).
   Generic attributes: point, face and corner domains, `float`, `float2`, `float3`, `float4`/colour (byte colour stays
   bytes). Do not export an attribute no shader asks for.
6. Add-on tests (`test_sync_attributes.py`): a two-UV-map mesh exports the second map by name and the render map as
   `corner_uvs`; a Normal Map in tangent space makes the tangent and sign appear with Cycles' names; an unrequested
   attribute is not exported; a point-domain and a face-domain float attribute are exported with the right shapes.
7. Mutations (scratch copies; each fails): the corner offset `-3 * tri_offset` replaced by `-tri_offset`; the std id not
   registered; a byte colour read without the sRGB conversion; the render map exported under its name instead of
   `corner_uvs`; the tangent sign omitted.
8. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance

1. All targets exit 0; oracle, T5.4 and all goldens unchanged (existing scenes request no new attribute).
2. The doctests and Python tests pass; every mutant fails one.
3. Gate green for the committed HEAD.

## Prerequisites

`steward: binding`. Followed by V1X-ATTRS (Attribute/UV Map/Vertex Color goldens) and V1X-NORMALMAP.

## Commit

`V1X-MESHATTR: named mesh attributes, UV maps and UV tangents (R10, A20-1)`, with the mutant table.
