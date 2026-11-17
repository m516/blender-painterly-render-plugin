# V1X-NODES batch 18: Fresnel, Layer Weight, Object Info, Camera Data (Light Path mapped, deferred)

Written by the batch-18 worker on 2026-11-05 from the coordinator's task. Not yet approved by Opus. It follows
`docs/tasks/V1X/NODES-batches-13-15.md` ("The pattern every batch follows" and its Opus rulings) and batch 16's
vendoring rules (same file, "Batch 16": `tools/vendor_sync.py` only; a `[unit.shader_nodes]` include or an
`OSLCompiler` stub may be added with a comment naming its caller, nothing else in those files).

## Scope

The Input-category shader nodes of bpy 5.2.2 that `src/blender/addon/sync/shader/node_table.py` has no row for, and
whose kernel needs nothing Painterly lacks:

| Blender idname | Cycles class (type name) | SVM case | This batch |
|---|---|---|---|
| `ShaderNodeFresnel` | `FresnelNode` (`fresnel`) | `NODE_FRESNEL` (`kernel/svm/fresnel.h`) | row, goldens |
| `ShaderNodeLayerWeight` | `LayerWeightNode` (`layer_weight`) | `NODE_LAYER_WEIGHT` (`fresnel.h`) | row, goldens |
| `ShaderNodeObjectInfo` | `ObjectInfoNode` (`object_info`) | `NODE_OBJECT_INFO` (`kernel/svm/geometry.h`, vendored) | row (Location only), golden |
| `ShaderNodeCameraData` | `CameraNode` (`camera_info`) | `NODE_CAMERA` (`kernel/svm/camera.h`) | row (View Distance only), golden |
| `ShaderNodeLightPath` | `LightPathNode` (`light_path`) | `NODE_LIGHT_PATH` (`kernel/svm/light_path.h`) | mapped below; **deferred** |

Value and RGB already have rows (N1). The other Input nodes are not in this batch: Attribute, Color Attribute, UV Map
and Tangent need attributes the geometry sync does not pass (M6b-FIX-SYNCATTR, batches 13-15 "Batch 15"); Geometry is
batch 15's; Ambient Occlusion and Bevel are ray-traced nodes (`KERNEL_FEATURE_NODE_RAYTRACE`, masked out by
`collect.h:39-40`); Particle Info, Point Info, Curves Info and Volume Info read geometry Painterly does not have;
Wireframe needs its own card (it reads the triangle's vertices and, with Pixel Size, ray differentials, which
Painterly does not have: `shader_data.h:46-49`).

## Step 1: preconditions (quoted at the branch start, 2904f6b)

- `VENDORED.toml` entries naming each class (`grep -c 'shader_nodes_cpp/[a-z_]*/<Class>[".]'`): FresnelNode 0,
  LayerWeightNode 0, LightPathNode 0, ObjectInfoNode 0, CameraNode 0.
- `painterly_svm_has_case` (the `cases` of `src/cycles/svm_nodes.toml`): `NODE_FRESNEL`, `NODE_LAYER_WEIGHT`,
  `NODE_OBJECT_INFO`, `NODE_CAMERA` absent; `NODE_LIGHT_PATH` absent and listed in `unsupported` ("GeometryNode::compile,
  for the Backfacing output").
- Kernel headers: `kernel/svm/geometry.h` and `kernel/camera/camera.h` are vendored; `kernel/svm/fresnel.h`,
  `kernel/svm/camera.h` and `kernel/svm/light_path.h` are not. `vendor_sync.py closure kernel/svm/fresnel.h
  kernel/svm/camera.h` needs no header beyond those two and the ones already vendored or shimmed.
- bpy 5.2.2 probe (`.venv/bin/python` with `import bpy`; quoted in the commit): Fresnel inputs `IOR` (1.5), `Normal`
  (hide_value), output identifier `Fac`; Layer Weight inputs `Blend` (0.5), `Normal`, outputs `Fresnel`, `Facing`;
  Object Info outputs `Location`, `Color`, `Alpha`, `Object Index`, `Material Index`, `Random`; Camera Data outputs
  `View Vector`, `View Z Depth`, `View Distance`; Light Path has the 15 outputs of `LightPathNode`'s NODE_DEFINE, with
  identical identifiers. None of the five has an RNA property of its own, so no row has a parameter getter or an enum.

## Step 2: vendoring (through `tools/vendor_sync.py` only)

```
vendor_sync.py add kernel/svm/fresnel.h kernel/svm/camera.h
vendor_sync.py add-fragment kernel/svm/svm.h svm_case NODE_FRESNEL NODE_LAYER_WEIGHT NODE_OBJECT_INFO NODE_CAMERA
vendor_sync.py add-fragment scene/shader_nodes.cpp node_define FresnelNode LayerWeightNode ObjectInfoNode CameraNode
vendor_sync.py add-fragment scene/shader_nodes.cpp member FresnelNode::FresnelNode LayerWeightNode::LayerWeightNode \
    ObjectInfoNode::ObjectInfoNode CameraNode::CameraNode
vendor_sync.py add-fragment scene/shader_nodes.cpp member FresnelNode::compile LayerWeightNode::compile \
    ObjectInfoNode::compile CameraNode::compile --params SVMCompiler
vendor_sync.py add-fragment scene/shader_nodes.cpp member FresnelNode::compile LayerWeightNode::compile \
    ObjectInfoNode::compile CameraNode::compile --params OSLCompiler
```

Then `src/cycles/svm_nodes.toml` gains the two includes and the four cases. The OSL members call
`OSLCompiler::add(ShaderNode *, const char *)`, which the shim already has (`src/cycles/shim/scene/osl.h:29`).
Expected counts after: 4 fragments per class (node_define, ctor, two compiles).

## Step 3: outputs Painterly provides, and the ones it does not

Painterly evaluates a node material once per hit, with `state = nullptr`, `path_visibility 0`, `path_flag 0`
(`hit_material.h:62-63`), on a ShaderData whose `N` is the authored normal and whose `SD_BACKFACING` is never set
(`shader_data.h:79-85`), and whose `ray_length` is `t·|d|` (`shader_data.h:66`). The Cycles KernelObject of a mesh
object carries `tfm`/`itfm` only (`device_scene.cpp:348-351`): `color`, `alpha`, `pass_id` and `random_number` stay
zero, and `Scene.add_object` / `Scene.add_shader` (`_painterly.pyi:73-77`, `:130-135`, CONTRACT) take no colour, pass
index or random id. The Cycles camera matrices are filled from Blender's `matrix_world` unflipped
(`camera.cpp:111-125`), whereas Cycles uses `matrix_world · scale(1, 1, -1)` (`intern/cycles/blender/camera.cpp:393`),
so Painterly's camera space has z pointing back towards the viewer.

| Node | Output | Provided exactly? | Why (field) |
|---|---|---|---|
| Fresnel | Fac | yes on front faces | reads `sd->N`, `sd->wi`, `SD_BACKFACING`; on a back face Cycles flips `N` and sets `SD_BACKFACING` (eta → 1/eta), Painterly does not (open question 3) |
| Layer Weight | Fresnel | yes on front faces | as Fresnel |
| Layer Weight | Facing | yes | `|dot(wi, N)|` does not depend on the flip |
| Object Info | Location | yes | `object_location` reads `KernelObject.tfm` |
| Object Info | Color, Alpha, Object Index, Random | no | `KernelObject.color/alpha/pass_id/random_number` are zero; filling them needs `add_object` arguments (CONTRACT) |
| Object Info | Material Index | no | `KernelShader.pass_id` is zero; `add_shader` takes no pass index (CONTRACT) |
| Camera Data | View Distance | yes | `len(worldtocamera · P)` is unchanged by the z flip |
| Camera Data | View Vector, View Z Depth | no | z has the opposite sign (camera-space convention above) |
| Light Path | all 15 | see "Light Path" | |

A row lists only the outputs that are provided exactly (on front faces for the two Fresnel outputs). A link from any
other output of these nodes is dropped by `export_graph` (its socket has no name in the row), so `LightPathNode`'s
own rule of compiling only linked outputs means no SVM node is emitted for it. The export then warns once per material
and per (node, output), naming the node, the output and the field it lacks:
`sync/shader/node_table.py` holds `UNPROVIDED_OUTPUTS` (idname → output identifier → reason), and
`sync/shader/export.py`'s `unprovided_output_messages(tree)` returns the messages; `sync/material.py` and
`sync/world.py` record them the way they record `tiled_image_messages` (once per material, since a material is
exported once per sync).

## Light Path (deferred: two blockers)

The mapping the task asks for, against what the SVM sees in Painterly (no integrator state; `path_visibility` and
`path_flag` 0; the `LIGHT_PATH` node feature would have to be masked out of `painterly_svm_surface_feature_mask` and
`painterly_svm_background_feature_mask`, as upstream's bake does with no state, `kernel/bake/bake.h:89`, `:131`):

| Output | Painterly value | Cycles at depth 0 (camera hit) | Cycles at depth ≥ 1 |
|---|---|---|---|
| Is Camera Ray | 0 | 1 | 0 |
| Is Shadow Ray | 0 | 0 | 0 (Painterly traces no shadow rays, SPEC §6) |
| Is Diffuse / Glossy / Singular / Reflection / Transmission Ray | 0 | 0 | by the sampled closure |
| Is Volume Scatter Ray | 0 | 0 | 0 without volumes |
| Backfacing | 0 | 1 on back faces | 1 on back faces |
| Ray Length | `t·|d|` | `t` (unit D) | segment length; equal |
| Ray / Diffuse / Glossy / Transparent / Transmission / Portal Depth | 0 | 0 | bounce counters |

Only Ray Length is exact at every depth. Is Shadow Ray and Is Volume Scatter Ray are 0 in every evaluation Painterly
makes, which is Cycles' value for those evaluations. Every other output equals Cycles' only at depth 0, or not even
there (Is Camera Ray, Backfacing).

**Blocker 1: SPEC.** SPEC §6 does not say what path state a node graph sees ("M6 evaluates Blender node graphs per hit
into the same lobe list"). Proposed amendment to §6, for Opus and Micah, after "M6 evaluates Blender node graphs per
hit":
> The node graph at depth d sees the path state Cycles would give the ray that made the hit: the camera ray at depth 0
> (`PATH_RAY_CAMERA`), and after a bounce the flags of the lobe that made it (diffuse: `DIFFUSE|REFLECT`; mirror:
> `GLOSSY|SINGULAR|REFLECT`; glass: `GLOSSY|SINGULAR` with `REFLECT` or `TRANSMIT`; transparent: the previous flags
> plus `TRANSPARENT`), with Cycles' bounce counters. Back faces set `SD_BACKFACING` and flip `N` as Cycles does, except
> for the glass lobe's normal (unchanged).

This changes `hit_material.h` and `path.h` (a path-state argument instead of `0, 0`) and the glass-lobe contract of
`collect.h:17-23`; it does not touch K. The alternative "every hit sees a depth-0 camera ray" is simpler but makes
camera-ray tricks (Is Camera Ray as a mix factor) apply to every bounce.

**Blocker 2: earlier tests.** `ShaderNodeLightPath` is the "node with no row" of batch 11's Opus ruling 3:
`tests/blender/test_sync_node_materials.py:136, :235, :341, :353-355, :377-383`,
`tests/blender/test_sync_lights_materials.py:595-603` and `tests/blender/test_sync_shader_node_table.py:205-218`.
A Light Path row breaks the first two files, which are outside this batch's paths, so the pattern's rule ("stop and
report") applies. Proposed replacement: `ShaderNodeScript` (OSL Script), which Painterly can never export (no OSL), with
only the node name in each expected message changed, as N11's ruling did.

When both are ruled, Light Path is: vendor `light_path.h`, the `NODE_LIGHT_PATH` case and `LightPathNode`'s four
fragments; drop it from `unsupported`; mask `LIGHT_PATH` out of both feature masks (or pass a state); a row with the
outputs the ruling makes exact; the warnings for the rest.

## Step 4: rows, guard, export tests

- Rows (Cycles order of each NODE_DEFINE): `fresnel` inputs `Normal`, `IOR`, output `Fac`; `layer_weight` inputs
  `Normal`, `Blend`, outputs `Fresnel`, `Facing`; `object_info` no input, output `Location`; `camera_info` no input,
  output `View Distance`. No parameter getter (no RNA property).
- Guard: the four idnames and four Cycles types join `test_the_table_has_only_the_rows_this_card_adds`; its docstring
  counts 25 idnames and 24 Cycles rows on this branch (batches 13-16's rows are not on 2904f6b).
- `tests/blender/test_sync_shader_batch_18.py`: each row against its vendored NODE_DEFINE (the dropped outputs named);
  each golden scene's exported lists; a non-default IOR and Blend exported; each unprovided output's link dropped and
  its one message; the message once per material when two links use the same output.

## Step 5: golden scenes (`tests/blender_it/golden_batch_18_scenes.py`, `test_golden_batch_18.py`)

- **Smooth sphere, measured first** (ruling 3 of batches 13-15): the plane's mesh replaced by a smooth-shaded UV
  sphere of radius 2 (64 × 32 segments), which fills B9's ortho frame. It misses the band for all three Fresnel-type
  scenes (Fresnel 13.2, Layer Weight Fresnel 12.7, Facing 109.7 band units; the commit's gaps table). The implied
  `N·wi` differs by up to 3.8e-5 between the engines, growing towards the frame's corners. Cause: Cycles stores a
  smooth mesh's vertex normals as `packed_normal`, an octahedral encoding with 16 bits per axis
  (`intern/cycles/util/types_normal.h:26-40`, written at `blender/mesh.cpp:667-674`), and Painterly interpolates
  Blender's float32 corner normals (`painterly/kernel/geom/triangle.h:40-57`). Every node that reads `N` on a smooth
  mesh differs this way (open question 5). The sphere scenes are not committed.
- **Perspective plane** (committed for Fresnel and Layer Weight): B9's plane scaled 4 × in x and y, and B9's camera
  made perspective with a 30 mm lens. The image spans 6.6 world units at the plane, inside its 8, so alpha is 1
  everywhere. The plane is flat-shaded, so `N` is the face normal in both engines, and `N·wi` runs from 1 to 0.7625
  over the frame.
  - `fresnel`: Fac at IOR 1.45 (non-default); in [0.0337, 0.0393].
  - `layer_weight_fresnel` and `layer_weight_facing`: Blend 0.3 (`powf` branch of `fresnel.h`, blend ≠ 0.5); in
    [0.0311, 0.0365] and [0, 0.1502].
- **Plane** (B9's): `object_info_location`: Object coordinates through a POINT Mapping whose Location input is
  Object Info's Location, then a Vector Math ADD that keeps every channel positive; Strength 0.5.
  `camera_view_distance`: View Distance × 1/8 (Math MULTIPLY); the distance runs over [5.5, √(5.5² + 2)].
- Measured and not committed: View Vector and View Z Depth on the sphere, with the two outputs added to the row for
  the measurement only. View Vector's x and y match and its z has the opposite sign; |View Z Depth| matches
  (0.25 band units), so the camera-space finding is the sign alone.
- **Doctests** (`src/test/test_cycles_svm_batch_18.cpp`): the four cases are reached by no earlier doctest, so one case
  per node, with the conventions of `test_cycles_svm_textures.cpp`, including Fresnel on a back face (eta → 1/eta).

## Mutations

No row has a getter or an enum, so each node gets: a socket-name mutant (an input or output renamed in the row) and
an output-list mutant (an unprovided output added to the row, or a provided one removed). Each must fail an export test
or the golden test; the commit reports the first failing check.

## Acceptance

As batches 13-15's "Acceptance": `make.sh check test-blender blender-it vendor-check audit`; each golden scene's
max |P − C|, band ratio, Cycles' maximum and distinct values per channel; the mutation table; `git diff --stat`
within the paths below, `third_party/` only as `vendor_sync.py` wrote it.

## Paths

Create: `docs/tasks/V1X/NODES-batch-18.md`, `tests/blender/test_sync_shader_batch_18.py`,
`tests/blender_it/golden_batch_18_scenes.py`, `tests/blender_it/test_golden_batch_18.py`,
`src/test/test_cycles_svm_batch_18.cpp`, the vendored files.
Modify: `src/cycles/svm_nodes.toml`, `third_party/cycles/VENDORED.toml` (tool), `src/blender/addon/sync/shader/node_table.py`,
`src/blender/addon/sync/shader/export.py`, `src/blender/addon/sync/material.py`, `src/blender/addon/sync/world.py`,
`tests/blender/test_sync_shader_node_table.py`, `tests/blender_it/golden_scenes.py` (registry entries only),
`src/test/CMakeLists.txt` (one `target_sources` line).

## Open for Opus

1. Light Path: the SPEC §6 amendment above, and the replacement "no row" node (`ShaderNodeScript`).
2. Camera space: Painterly's Cycles camera matrices omit Cycles' z flip (`blender/camera.cpp:393`). This also gives
   Texture Coordinate's **Camera** output (B8's landed row, `tex_coord.h:83`) the opposite z sign to Cycles. The fix is
   in `src/painterly/scene/camera.cpp` (`device_update_cycles`: flip z in `cameratoworld`, keep `worldtondc`'s chain on
   the unflipped matrix) and the doctests that pin the unflipped values (`test_svm_shader_data.cpp:405-409`, `:533-534`);
   then View Vector and View Z Depth join the Camera Data row.
3. Back faces: Fresnel and Layer Weight's Fresnel differ from Cycles on back faces (no `SD_BACKFACING`, unflipped `N`),
   as every node reading `N` or `SD_BACKFACING` does. This batch documents it and does not warn; the §6 amendment above
   would cover it.
4. Object Info's Color, Alpha, Object Index, Random and Material Index need CONTRACT arguments (`add_object`:
   colour, pass index, random id; `add_shader` or `add_node_material`: pass index). Material Index alone could be done
   with no contract change, by exporting a Value node of `material.pass_index` in its place; this batch does not, as
   that is a new export mechanism.
5. Smooth normals: Cycles quantizes a smooth mesh's vertex normals (`packed_normal`, 16 bits per axis); Painterly uses
   float32 corner normals. Matching Cycles would mean encoding and decoding each corner normal through
   `packed_normal` at device update (a core change outside this batch). Cycles packs both paths: vertex normals
   (`blender/mesh.cpp:667-674`) and corner normals (`:755-767`), so the encoding applies to every smooth mesh. Until then, Fresnel-type
   goldens use flat surfaces; the coordinator's "smooth sphere" instruction was measured and could not be met.
