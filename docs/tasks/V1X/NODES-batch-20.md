# V1X-NODES batch 20: Attribute, UV Map and Color Attribute (Vertex Color), and the attribute sync they need

Written by the batch-20 worker on 2026-11-05, before any code, for Opus to review at landing. It follows
`docs/tasks/V1X/NODES-batches-13-15.md` ("The pattern every batch follows"); line numbers below are Blender
v5.2.2's (`.cache/vendor/blender-v5.2.2/intern/cycles`) and this branch's HEAD (`2904f6b`).

## What Cycles does

Three Blender nodes read mesh attributes:

| Blender idname | Cycles class (type) | Blender → Cycles (`blender/shader.cpp`) | SVM |
|---|---|---|---|
| `ShaderNodeAttribute` | `AttributeNode` (`attribute`) | `:585-590`: `attribute = blender_attribute_name_add_type(attribute_name, attribute_type)`; `:131-143` prefixes OBJECT, INSTANCER and VIEW_LAYER names with `"\x01object:"`, `"\x01instancer:"`, `"\x01layer:"` (`:127-129`); GEOMETRY keeps the name | `NODE_ATTR`, id from `SVMCompiler::attribute_standard` (`scene/svm.cpp:546-550`): a standard name (`Attribute::name_standard`, e.g. `"generated"`, `"uv"`) gives the standard id, any other name `ShaderManager::get_attribute_id(name)` (`scene/shader.cpp:483-497`, `ATTR_STD_NUM + n`) |
| `ShaderNodeUVMap` | `UVMapNode` (`uvmap`) | `:1157-1163`: `attribute = uv_map`, `from_dupli = from_instancer` | `scene/shader_nodes.cpp:4327-4370`: `NODE_TEX_COORD`/`NODE_TEXCO_DUPLI_UV` when `from_dupli`; else `NODE_ATTR` of `ATTR_STD_UV` when the name is empty, else of `attribute(name)` (never the standard lookup) |
| `ShaderNodeVertexColor` | `VertexColorNode` (`vertex_color`) | `:867-872`: `layer_name` | `NODE_VERTEX_COLOR` (`scene/shader_nodes.cpp:5171-5192`) of `ATTR_STD_VERTEX_COLOR` when the name is empty, else of `attribute(name)` |

Cycles' Blender mesh sync exports, for each attribute a shader requests (`Mesh::need_attribute`):
- every UV map (`blender/mesh.cpp:277-318`): the active render map (`default_uv_map_name`) as `ATTR_STD_UV` *and* under its
  name (`attributes.add(ATTR_STD_UV, uv_name)`), every other map under its name, as corner `float2`;
- every generic attribute by name (`blender/mesh.cpp:90-260`): point, face and corner domains, `float`, `float2`, `float3`,
  `float4`/colour, and byte colour as `ATTR_ELEMENT_CORNER_BYTE`; the default colour attribute also gets
  `std = ATTR_STD_VERTEX_COLOR` (`:119-120`, `:143-145`).

## What Painterly has today

- The binding (`src/blender/_painterly.pyi:104-112`, CONTRACT) takes `corner_uvs` (one map, `(T, 3, 2)`) and `generated`
  (`(V, 3)`), and nothing else per mesh.
- The device scene (`src/painterly/scene/device_scene.cpp:288-312`) writes one attribute-map entry for each:
  `ATTR_STD_GENERATED` (vertex `float3`) and `ATTR_STD_UV` (corner `float2`). There is no named entry, no
  `attributes_float`/`attributes_float4`/`attributes_uchar4` array, and no name → id resolution.
- The geometry sync (`src/blender/addon/sync/geometry.py:226-251`, M6b-FIX-SYNCATTR) passes the active render UV map
  and Generated.
- Vendored: `AttributeNode` (node define and five members, `VENDORED.toml:1826`, `:1952`, `:2102`, `:2252-2279`) and
  `NODE_ATTR`/`NODE_ATTR_DERIVATIVE` (`src/cycles/svm_nodes.toml:97-98`). Not vendored: `UVMapNode`, `VertexColorNode`,
  `kernel/svm/vertex_color.h`, `NODE_VERTEX_COLOR`.
- A named attribute the device scene has no entry for is "not found": `svm_node_attr_init` sets the not-found
  descriptor (`third_party/cycles/kernel/svm/attribute.h:30-35`) and the node outputs zero, as Cycles does for an
  attribute a mesh lacks.

## The binding must change for named attributes: this part stops here

Exporting named UV maps and colour attributes "as Cycles attributes" needs per-mesh named arrays in the core and a
name → id resolution at `device_update`. `Scene.add_mesh` has no argument that can carry them, and `_painterly.pyi` is
a CONTRACT file, so per the brief this part is **not implemented**. The proposed amendment, for Opus:

### Proposed amendment A20-1: `Scene.add_mesh(..., attributes=...)`

```python
AttributeDomain = Literal["vertex", "face", "corner"]
AttributeStd = Literal["", "uv", "vertex_color"]


def add_mesh(
    self,
    vertices,
    triangles,
    tri_material,
    corner_normals=None,
    corner_uvs=None,
    generated=None,
    # Named attributes (blender/mesh.cpp:90-318). Each entry: (name, domain, std, data).
    # data is float32 of shape (V, k) for "vertex", (T, k) for "face", (T, 3, k) for "corner",
    # k in {1, 2, 3, 4}; or uint8 (T, 3, 4) for a byte colour on "corner" (ATTR_ELEMENT_CORNER_BYTE).
    # std "uv" marks the active render UV map (also ATTR_STD_UV), "vertex_color" the default colour
    # attribute (also ATTR_STD_VERTEX_COLOR). Names are unique per mesh; ValueError otherwise.
    attributes: Sequence[tuple[str, AttributeDomain, AttributeStd, npt.NDArray]] = (),
) -> int: ...
```

Core (`PainterlyMesh`, `device_scene.cpp`): store the entries; at `device_update` push each into
`attributes_float`/`float2`/`float3`/`float4`/`uchar4` (the kernel arrays Cycles' `geometry_attributes.cpp:144-275`
fills; `float` and `float4`/`uchar4` are new device arrays) and write one map pair per entry with id
`cycles_->shader_manager->get_attribute_id(ustring(name))`, plus a second pair with the standard id when `std` is set.
`corner_uvs` stays as the active render map's fast path (or becomes the `std="uv"` entry). Element offsets follow
upstream's corrections (`-3 * tri_offset` for corner, `-tri_offset` for face).

Sync (`geometry.py`): collect the attribute names the exported shaders request (the `attribute` parameter of each
Attribute, UV Map and Vertex Color node, after `blender_attribute_name_add_type`), and export only those, as
`Mesh::need_attribute` does; byte colours stay bytes (Cycles converts them in the kernel, sRGB → linear).

Vertex Color (`VertexColorNode`) then needs `kernel/svm/vertex_color.h`, the `NODE_VERTEX_COLOR` case and the node's
fragments, vendored with `tools/vendor_sync.py` as N16 did.

Until A20-1 is ruled, the Vertex Color node is **not added**: every one of its lookups would read "not found" on a
mesh that has colour attributes, so the row could never be right where it matters. A material that uses it keeps the
constant-mapping fallback with the existing "not in the node table" warning.

## What this batch lands under the current binding

### Rows (`src/blender/addon/sync/shader/node_table.py`)

- `ShaderNodeAttribute` → `attribute`: no linkable input; outputs `Color`, `Vector`, `Fac`, `Alpha`
  (`AttributeNode.inc`); parameter `attribute` = `blender_attribute_name_add_type(attribute_name, attribute_type)`
  with the three prefixes above (`attribute_type` GEOMETRY, OBJECT, INSTANCER, VIEW_LAYER).
- `ShaderNodeUVMap` → `uvmap` (vendored first, below): parameter `attribute` = `uv_map`; `from dupli` is a
  `SOCKET_IN_BOOLEAN` (a linkable input in Cycles, `shader_nodes.cpp:4295`) that Blender's node has no socket for, so
  it goes in the node's defaults (B6 refuses a linkable input as a parameter, `src/blender/python.cpp:1015-1018`). The
  row gains a getter for such Cycles inputs (`NodeRow.hidden_inputs`), which `export._node_spec` merges into the
  defaults.

### Which lookups Painterly provides

| node, setting | Cycles id | provided? |
|---|---|---|
| UV Map, `uv_map` empty, not `from_instancer` | `ATTR_STD_UV` | yes: the active render map (`corner_uvs`) |
| Attribute, GEOMETRY, `"uv"` | `ATTR_STD_UV` (`name_standard`) | yes |
| Attribute, GEOMETRY, `"generated"` | `ATTR_STD_GENERATED` | yes (`generated`) |
| UV Map, named map; Attribute, GEOMETRY, any other name | `get_attribute_id(name)` | no (A20-1) |
| Attribute, OBJECT / INSTANCER / VIEW_LAYER | prefixed name | no (object attributes are not synced) |
| UV Map, `from_instancer` | `NODE_TEXCO_DUPLI_UV` | only for a non-instanced object: `KernelObject.dupli_uv` is 0 (the zero-initialized `cycles_object{}`, `device_scene.cpp:348`), as Cycles' is for a real object |

A lookup that is not provided is exported as Cycles compiles it (it reads "not found", zero), and the export warns
once per material, naming the node, the attribute and the reason, through `MaterialTable._record` (the N10 tiled-image
pattern). The UV Map node's named map is **not** rewritten to the standard id, even when it names the active render
map: a material is shared by meshes whose render maps differ, so the rewrite would be wrong on some of them.

### Vendoring (`tools/vendor_sync.py add-fragment` only)

`UVMapNode`: node define (`shader_nodes.cpp:4290-4300`), the constructor (`:4302`), `attributes` (`:4304-4320`),
`shader_node_type` (`:4322-4325`), `compile(SVMCompiler)` (`:4327-4370`), `compile(OSLCompiler)` (`:4372-4388`), the same
set `AttributeNode` has. `NODE_TEX_COORD` and `NODE_ATTR` cases are vendored already (`svm_nodes.toml:95-98`).

### Tests

- Guard: the two idnames and Cycles types in `tests/blender/test_sync_shader_node_table.py`.
- Export (`tests/blender/test_sync_shader_batch_20.py`): each row against its vendored definition; every
  `attribute_type` value through the prefix map; `uv_map` and `from_instancer` both ways; the golden scenes' exact
  lists; the warning for each unprovided case and none for each provided one; the geometry fixtures carry two UV maps
  with the render one second.
- Golden scenes (`tests/blender_it/golden_batch_20_scenes.py`, `test_golden_batch_20.py`): B9's plane given two UV maps
  (the render one second, with dyadic corners); a POINT Mapping (batch 6's row) after the node rotates about Y so the
  blue channel varies (a UV has z = 0 and a flat plane's Generated a constant z):
  - `uv_map`: UV Map (empty name) → Mapping → Emission;
  - `attribute_uv`: Attribute `"uv"` Vector → Mapping → Emission;
  - `attribute_generated`: Attribute `"generated"` Color → Mapping → Emission;
  - `attribute_fac`: Attribute `"uv"` Fac → Emission (grey, every channel varies).
  Each bound derived in the module, and kept ≤ 0.9921875.
- Mutation table in the commit message: per node a getter mutant, an enum (prefix) mutant and a socket-name mutant.

## allowedPaths

`docs/tasks/V1X/NODES-batch-20.md`, `src/blender/addon/sync/shader/node_table.py`,
`src/blender/addon/sync/shader/export.py`, `src/blender/addon/sync/material.py`,
`tests/blender/test_sync_shader_node_table.py`, `tests/blender/test_sync_shader_batch_20.py`,
`tests/blender_it/golden_batch_20_scenes.py`, `tests/blender_it/test_golden_batch_20.py`,
`tests/blender_it/golden_scenes.py` (registration only), `third_party/cycles/**` and `VENDORED.toml` (written by
`vendor_sync.py` only), `src/cycles/shim/scene/osl.h` (an `OSLCompiler` stub, if the OSL fragment needs one).

## Open for Opus

1. A20-1 (above): the binding amendment for named attributes, and whether `corner_uvs` folds into it.
2. Vertex Color waits for A20-1. Is that right, or should the row land now with an always-on warning?
3. `geometry.py` is unchanged by this batch: its only missing pieces need A20-1.
