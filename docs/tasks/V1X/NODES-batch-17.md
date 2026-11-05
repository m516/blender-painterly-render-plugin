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

## Results (2026-11-05)

Deviations from the steps above: Vector Rotate has two golden scenes (`AXIS_ANGLE` and `EULER_XYZ`); and
`THIRD_PARTY_NOTICES.md`'s OSL row names `blackbody.h` and `wavelength.h` (both say "Adapted code from Open Shading
Language", BSD-3-Clause), because `tests/core/test_third_party_notices.py` requires it.

Golden scenes (64 px, B9's rule, BAND = 2^-30 = 9.31e-10 in output space, one band unit = BAND):

| scene | max abs(P - C) | band units | Cycles max radiance | P / C per channel (R, G, B) | result |
|---|---|---|---|---|---|
| `vector_rotate_axis` | 7.97e-10 | 0.86 | 0.8460 | 1 within 6.1e-7 | pass, committed |
| `vector_rotate_euler` | 6.91e-10 | 0.74 | 0.8416 | 1 within 6.1e-7 | pass, committed |
| `blackbody` | 3.09e-7 | 331 | 0.4971 | 0.99984, 1.000024, 1.00023, constant over the image | **gap** |
| `wavelength` | 3.51e-7 | 376 | 0.4989 | 0.99984 to 1.00036, 1.00002 to 1.00006, 1.00022 to 1.00024 | **gap** |
| `rgb_to_bw` | 7.50e-8 | 81 | 0.7175 | 0.99980 to 1.00010, the same in all three channels | **gap** |

### Golden gaps

The three misses are not the nodes' evaluation (the doctests show the cases compute exactly what the vendored
functions give with the film rows they are handed). They are the film rows themselves. Blackbody's P / C is one
constant per channel over the whole image, which is a 3x3 colour matrix that is not the identity on Blender's side:
Blender's Cycles derives `rec709_to_*`, `xyz_to_*` and `rgb_to_y` from its OCIO config (`scene/shader.cpp:995-1023`,
`init_xyz_transforms`), while Painterly's shim builds them without OCIO (`src/cycles/shim/scene/shader.cpp`, the
hard-coded sRGB XYZ matrix and identity Rec.709 rows). Wavelength reads `xyz_to_*` and RGB to BW reads `rgb_to_y`, the
same rows. Every earlier golden scene avoids these rows, which is why none missed. The effect on a Blackbody colour is
-1.6e-4 red, +2.4e-5 green, +2.3e-4 blue (relative): invisible, but not band-exact. Cycles' own lever spread on these
three scenes was not measured.

**Proposed for Opus** (outside this card's paths): make the shim's colour rows Blender's, either by reading
Blender 5.2.2's OCIO-derived matrices once (a probe in Blender, recorded with provenance) or by passing them from the
Blender sync per scene. The three scenes are registered in `golden_scenes.py` so the fix can be measured with
`render_golden.py`; their golden tests are not committed (ruling 4 of `NODES-batches-13-15.md`).

### Mutations (in a scratch copy, `tests/blender/test_sync_shader_batch_17.py`)

| mutant | first failing test |
|---|---|
| getter: `"invert": False` | `test_the_invert_parameter` |
| enum: `VECTOR_ROTATE_TYPE_ALIASES = {}` | `test_the_rotate_type_parameter[AXIS_ANGLE-axis]` |
| socket: Blackbody `Temperature` -> `Temp` | `test_the_row_is_the_vendored_node_definition[ShaderNodeBlackbody-...]` |
| socket: Wavelength `Wavelength` -> `Lambda` | `test_the_row_is_the_vendored_node_definition[ShaderNodeWavelength-...]` |
| socket: RGB to BW `Val` -> `Value` | `test_the_row_is_the_vendored_node_definition[ShaderNodeRGBToBW-...]` |
| socket: Vector Rotate `Center` -> `Centre` | `test_the_row_is_the_vendored_node_definition[ShaderNodeVectorRotate-...]` |

Blackbody, Wavelength and RGB to BW have no parameter, so they have no getter or enum mutant. Each socket mutant also
fails its scene's export test.

## Commit

`V1X-N17: node batch 17: Blackbody, Wavelength, RGB to BW and Vector Rotate`.
allowedPaths: batch 16's list with `17` for `16`, plus `src/cycles/shim/scene/shader.h`, `src/cycles/shim/scene/shader.cpp`,
`THIRD_PARTY_NOTICES.md` and this file.
