# V1X-NODES batch 17: Blackbody, Wavelength, RGB to BW and Vector Rotate

Requested by Opus on 2026-11-05 (burst brief): the user's Cornell box uses a Blackbody node. The batch follows the
pattern section of `docs/tasks/V1X/NODES-batches-13-15.md` and batch 16's "Vendoring first" rules exactly; this file
records only what is specific to batch 17.

## Scope, after checking `node_table.py` at 2904f6b

| node | Blender idname | Cycles class (`type`) | row today | in this batch |
|---|---|---|---|---|
| Blackbody | `ShaderNodeBlackbody` | `BlackbodyNode` (`blackbody`) | none | yes |
| Wavelength | `ShaderNodeWavelength` | `WavelengthNode` (`wavelength`) | none | yes |
| RGB to BW | `ShaderNodeRGBToBW` | `RGBToBWNode` (`rgb_to_bw`) | none | yes |
| Vector Rotate | `ShaderNodeVectorRotate` | `VectorRotateNode` (`vector_rotate`) | none | yes |
| Mapping | `ShaderNodeMapping` | `MappingNode` | `node_table.py:459-466` (N6) | no: already supported |
| Vector Transform | `ShaderNodeVectorTransform` | `VectorTransformNode` | none | **no**, see below |

Blender → Cycles sync, `intern/cycles/blender/shader.cpp` (v5.2.2): RGB to BW `:515-517`, Vector Rotate `:549-554`
(`rotate_type` from `custom1`, `invert` from `custom2`), Wavelength `:840-842`, Blackbody `:843-845`. No socket is
renamed for these four nodes.

**Vector Transform is deferred.** `NODE_VECTOR_TRANSFORM` is the refusal example of two committed doctests outside
this batch's paths (`src/test/test_cycles_svm_unsupported.cpp:115`, `:241`; `src/test/test_cycles_shader_manager.cpp:664`)
and is listed in `src/cycles/svm_nodes.toml:128`'s `unsupported`. Giving it a case breaks those tests (the N11/N12
lesson in the pattern section), so the node needs a ruling on which node replaces it as the refusal example. Its
class fragments are already vendored (four entries in `VENDORED.toml`); its kernel needs `kernel/svm/vector_transform.h`.

## Step 1: preconditions (quoted at 2904f6b)

- `VENDORED.toml` entries naming each class: `BlackbodyNode` 0, `WavelengthNode` 0, `RGBToBWNode` 0,
  `VectorRotateNode` 0.
- `painterly_svm_has_case`: `NODE_CONVERT` (RGB to BW's case, `CONVERT_CF`) is a case (`svm_nodes.toml:53`).
  `NODE_BLACKBODY`, `NODE_WAVELENGTH` and `NODE_VECTOR_ROTATE` are neither cases nor `unsupported`, and their
  evaluator headers (`kernel/svm/blackbody.h`, `wavelength.h`, `vector_rotate.h`) are not vendored.
- The tables these evaluators read are already vendored: `blackbody_table_r/g/b` and `cie_color_match` in
  `kernel/tables.h` (`VENDORED.toml:787-788`), read by `svm_math_blackbody_color_rec709` and
  `svm_math_wavelength_color_xyz` in `kernel/svm/math_util.h:211-290`. The colour-space rows they need
  (`kernel_data.film.rec709_to_*`, `is_rec709`, `xyz_to_*`, `kernel/util/colorspace.h:13-32`) are written by the
  shim `ShaderManager` (`src/cycles/shim/scene/shader.cpp`, card B2) and checked by
  `src/test/test_cycles_shader_manager.cpp:612-629`. So Blackbody needs no new scene data on the kernel side.

## Step 2: vendoring, through `tools/vendor_sync.py` only

```
tools/vendor_sync.py add kernel/svm/blackbody.h kernel/svm/wavelength.h kernel/svm/vector_rotate.h
tools/vendor_sync.py add-fragment kernel/svm/svm.h svm_case NODE_VECTOR_ROTATE NODE_WAVELENGTH NODE_BLACKBODY
tools/vendor_sync.py add-fragment scene/shader_nodes.cpp node_define RGBToBWNode WavelengthNode BlackbodyNode VectorRotateNode
tools/vendor_sync.py add-fragment scene/shader_nodes.cpp member RGBToBWNode::RGBToBWNode RGBToBWNode::constant_fold \
    WavelengthNode::WavelengthNode BlackbodyNode::BlackbodyNode BlackbodyNode::constant_fold VectorRotateNode::VectorRotateNode
tools/vendor_sync.py add-fragment scene/shader_nodes.cpp member RGBToBWNode::compile WavelengthNode::compile \
    BlackbodyNode::compile VectorRotateNode::compile --params SVMCompiler
tools/vendor_sync.py add-fragment scene/shader_nodes.cpp member RGBToBWNode::compile WavelengthNode::compile \
    BlackbodyNode::compile VectorRotateNode::compile --params OSLCompiler
```

The three cases go into `src/cycles/svm_nodes.toml`'s `cases`, and the three headers into its `includes`, in
`kernel/svm/svm.h`'s order, as N10 did.

**One shim member (proposed; Opus to confirm).** `BlackbodyNode::constant_fold` (`scene/shader_nodes.cpp:6533-6540`)
calls `ShaderManager::rec709_to_scene_linear`, which the shim lacks. A Blackbody with a constant Temperature (the
Cornell box's case) is folded through it, so the node cannot work without it. The member is added to
`src/cycles/shim/scene/shader.{h,cpp}` as a byte-for-byte copy of `scene/shader.cpp:899-902` and its declaration
`scene/shader.h:220`, beside the other copied members (`linear_rgb_to_gray`). This is a shim change beyond batch 16's
standing ruling (headers in `[unit.shader_nodes]` and `OSLCompiler` stubs only), so it is listed here for review.

## Steps 3-6

- **Rows** in `node_table.py`: four rows. Vector Rotate's getter returns `rotate_type` through `enum_name` and `invert`.
  Blender's `rotation_type` identifiers are `AXIS_ANGLE`, `X_AXIS`, `Y_AXIS`, `Z_AXIS`, `EULER_XYZ` (bpy 5.2.2 probe);
  Cycles' names are `axis`, `x_axis`, `y_axis`, `z_axis`, `euler_xyz` (`VectorRotateNode.inc`), so `AXIS_ANGLE` needs
  an alias to `axis`. The integer values agree (`custom1` is cast to `NodeVectorRotateType`, `shader.cpp:551`).
- **Guard**, **export tests** (`tests/blender/test_sync_shader_batch_17.py`): one test per node's row, one per
  `rotate_type` value, one for `invert`, and one per golden scene's exported lists.
- **Doctests** (`src/test/test_cycles_svm_batch_17.cpp`): the three new cases are reached by no doctest, so each gets
  one: Blackbody and Wavelength against `svm_math_*` composed with the film rows, Vector Rotate against
  `rotate_around_axis`, and Blackbody's constant fold against `rec709_to_scene_linear`.
- **Golden scenes** (`tests/blender_it/golden_batch_17_scenes.py`): Blackbody with Temperature from Generated through a
  Math `MULTIPLY_ADD`; Wavelength likewise; RGB to BW of Generated as the Emission's Strength; Vector Rotate of
  Generated about a centre, then a Mapping into [0, 1]. Each bound is derived in the module.
- **Mutations**: per node, a getter or enum mutant (Vector Rotate only; the other three have no parameter) and a
  socket-name mutant.

## Commit

`V1X-N17: node batch 17: Blackbody, Wavelength, RGB to BW and Vector Rotate`.
allowedPaths: batch 16's list with `17` for `16`, plus `src/cycles/shim/scene/shader.h`, `src/cycles/shim/scene/shader.cpp`
and this file.
