# V1X-NODES batch 21: the unclaimed SVM nodes (curves, legacy Mix, Normal, Radial Tiling, Light Falloff, Gabor, and the three Info nodes)

Written by the batch-21 worker on 2026-11-05, before any code, for Opus to review at landing. It follows the pattern
of `docs/tasks/V1X/NODES-batches-13-15.md` ("The pattern every batch follows" and its Opus rulings) and batch 16's
vendoring rules (same file, "Batch 16"). The scope is what `docs/tasks/V1X/NODES-inventory.md` marks **21**: the SVM
nodes no other batch (13-20, 16b) claims. Line numbers under `upstream/` are Blender v5.2.2's `intern/cycles/`.

## Scope

| Blender idname | Cycles class (type) | Blender → Cycles (`upstream/blender/shader.cpp`) | SVM case | case today |
|---|---|---|---|---|
| `ShaderNodeFloatCurve` | `FloatCurveNode` (`float_curve`) | `:397-408`: `curvemapping_float_to_array` (`blender/util.h:192-218`), `min_x`/`max_x` of curve 0, `extrapolate` | `NODE_FLOAT_CURVE` | yes |
| `ShaderNodeVectorCurve` | `VectorCurvesNode` (`vector_curves`) | `:383-395`: `curvemapping_color_to_array(..., false)` (three curves, no combined curve), `min_x`/`max_x` of curves 0-2 | `NODE_CURVES` | yes |
| `ShaderNodeMixRGB` (Mix (Legacy)) | `MixNode` (`mix`) | `:461-466`: `mix_type = custom1` (`blend_type`), `use_clamp` | `NODE_MIX` | yes |
| `ShaderNodeNormal` | `NormalNode` (`normal`) | `:563-567`: `direction` = the `Normal` output's default | `NODE_NORMAL` (`kernel/svm/normal.h`) | no |
| `ShaderNodeRadialTiling` | `RadialTilingNode` (`radial_tiling`) | `:1144-1149`: `use_normalize = normalize` | `NODE_RADIAL_TILING` (`kernel/svm/radial_tiling.h`) | no |
| `ShaderNodeLightFalloff` | `LightFalloffNode` (`light_falloff`) | `:849-851`: no parameter | `NODE_LIGHT_FALLOFF` (`kernel/svm/light_path.h:110-140`) | no |
| `ShaderNodeTexGabor` | `GaborTextureNode` (`gabor_texture`) | `:1077-1083`: `type`; the texture mapping is the identity, as batch 13's rows | `NODE_TEX_GABOR` (`kernel/svm/gabor.h`) | no |
| `ShaderNodeHairInfo` (Curves Info) | `HairInfoNode` (`hair_info`) | `:858-860`: no parameter | `NODE_HAIR_INFO` (vendored `kernel/svm/geometry.h:187-225`), `NODE_ATTR` | no / yes |
| `ShaderNodePointInfo` | `PointInfoNode` (`point_info`) | `:861-863`: no parameter | `NODE_POINT_INFO` (`geometry.h:227-247`), `NODE_ATTR` | no / yes |
| `ShaderNodeVolumeInfo` | `VolumeInfoNode` (`volume_info`) | `:864-866`: no parameter | none: `expand` relinks to `AttributeNode`s (`scene/shader_nodes.cpp:5105-5134`), `NODE_ATTR` | yes |

Not in this batch (inventory's "kernel" rows): Sky Texture, IES Texture, Ambient Occlusion, Bevel, Raycast, Wireframe,
Particle Info, Scene Time, Vector Displacement, AOV Output, Light Output; and Vector Transform (batch 17 defers it) and
Light Path (batch 18 defers it).

## What each node reads on a Painterly mesh hit

- Float Curve, Vector Curves, Mix (Legacy), Normal, Radial Tiling and Gabor read only the SVM stack and their node data.
- Light Falloff reads `sd->ray_length` (`light_path.h:116-137`), which `painterly_svm_shader_setup` sets to
  `isect.t * len(ray.d)` (`src/painterly/kernel/svm/shader_data.h:66`); Cycles sets it to `isect->t` with a unit
  direction. (Written before the run, this predicted agreement up to float32 round-off; the measurement found that
  Cycles measures from the near clip plane: "Golden gaps".)
- Curves Info and Point Info: `__HAIR__` and `__POINTCLOUD__` are defined (`third_party/cycles/kernel/features.h:129`,
  `:142`). On a triangle `sd->type` has no `PRIMITIVE_CURVE`/`PRIMITIVE_POINT` bit, so Is Strand is 0, and Thickness,
  Tangent Normal, Position and Radius go through `curve_thickness`, `curve_tangent_normal`, `point_position` and
  `point_radius` (vendored `kernel/geom/curve.h`, `point.h`), which return zero for another primitive type. Intercept,
  Length, Random (both nodes) are `NODE_ATTR` of curve or point attributes a mesh does not have: zero (the not-found
  descriptor, `kernel/svm/attribute.h:30-35`). Every output is a constant on a mesh, as in Cycles.
- Volume Info: its four outputs become `AttributeNode`s of `color`, `density`, `flame`, `temperature`. On a mesh
  surface none is found: zero, as in Cycles.

A constant output fails the golden rule's non-degeneracy, so the three Info nodes are tested by export and by doctest
only (the batches 13-15 ruling 3 for Parametric).

## Step 1: preconditions (quoted at `6b9e6c7`)

- `VENDORED.toml` entries naming each class (`grep -c 'shader_nodes_cpp/[a-z_]*/<Class>[".]'`): all ten are 0.
- `src/cycles/svm_nodes.toml` cases: `NODE_FLOAT_CURVE`, `NODE_CURVES`, `NODE_MIX`, `NODE_ATTR` are 1;
  `NODE_NORMAL`, `NODE_RADIAL_TILING`, `NODE_LIGHT_FALLOFF`, `NODE_TEX_GABOR`, `NODE_HAIR_INFO`, `NODE_POINT_INFO` are 0.
- The ten class declarations are vendored with `scene/shader_nodes.h` (`:281`, `:1071`, `:1098`, `:1113`, `:1128`,
  `:1234`, `:1526`, `:1642`, `:1648`, `:1762`).
- Kernel headers to add: `kernel/svm/normal.h`, `radial_tiling.h` (+ `radial_tiling_shared.h`), `light_path.h`,
  `gabor.h` (`vendor_sync.py closure` names no other new header; `kernel/osl/*`, `kernel/util/profiler.h`,
  `util/guiding.h` and `util/profiling.h` are reached only through upstream `kernel/globals.h`, which the shim replaces).
  `light_path.h` also defines `svm_node_light_path`, a template, which stays uninstantiated: `NODE_LIGHT_PATH` remains
  in `unsupported`.
- bpy 5.2.2 probe (`.venv/bin/python -I`, `import bpy`): Float Curve inputs `Factor`, `Value`, output `Value`, extend
  `EXTRAPOLATED`, points (0, 0), (1, 1); Vector Curves inputs `Fac`, `Vector`, output `Vector`, 3 curves; Mix (Legacy)
  inputs `Fac`, `Color1`, `Color2`, output `Color`, `blend_type` items `MIX DARKEN MULTIPLY BURN LIGHTEN SCREEN DODGE ADD
  OVERLAY SOFT_LIGHT LINEAR_LIGHT DIFFERENCE EXCLUSION SUBTRACT DIVIDE HUE SATURATION COLOR VALUE`; Normal input
  `Normal`, outputs `Normal` (default (0, 0, 1)), `Dot`; Radial Tiling inputs `Vector`, `Sides` (5), `Roundness` (0),
  outputs `Segment Coordinates`, `Segment ID`, `Segment Width`, `Segment Rotation`, property `normalize`; Light Falloff
  inputs `Strength` (100), `Smooth` (0), outputs `Quadratic`, `Linear`, `Constant`; Gabor inputs `Vector`, `Scale`,
  `Frequency`, `Anisotropy`, `Orientation 2D`, `Orientation 3D`, outputs `Value`, `Phase`, `Intensity`, `gabor_type`
  `2D`; Curves Info outputs `Is Strand`, `Intercept`, `Length`, `Thickness`, `Tangent Normal`, `Random`; Point Info
  outputs `Position`, `Radius`, `Random`; Volume Info outputs `Color`, `Density`, `Flame`, `Temperature`.

## Step 2: vendoring, through `tools/vendor_sync.py` only

```
tools/vendor_sync.py add kernel/svm/normal.h kernel/svm/radial_tiling.h kernel/svm/radial_tiling_shared.h \
    kernel/svm/light_path.h kernel/svm/gabor.h
tools/vendor_sync.py add-fragment kernel/svm/svm.h svm_case NODE_HAIR_INFO NODE_POINT_INFO NODE_TEX_GABOR \
    NODE_NORMAL NODE_LIGHT_FALLOFF NODE_RADIAL_TILING
tools/vendor_sync.py add-fragment scene/shader_nodes.cpp node_define <the ten classes>
tools/vendor_sync.py add-fragment scene/shader_nodes.cpp member <Class>::<Class>, constant_fold, attributes, expand,
    is_linear_operation (each where the class defines it)
tools/vendor_sync.py add-fragment scene/shader_nodes.cpp member <Class>::compile --params SVMCompiler / OSLCompiler
```

The six cases go into `src/cycles/svm_nodes.toml`'s `cases` and the four evaluator headers into its `includes`, in
`kernel/svm/svm.h`'s order. A `[unit.shader_nodes]` include or an `OSLCompiler` stub is added only if the build needs
it, with a comment naming the caller (batch 16's standing ruling).

## Steps 3-6

- **Rows** in `node_table.py`: ten rows. Getters: Float Curve (`curve` sampled at 257 positions of curve 0 over
  [`min_x`, `max_x`], `min_x`, `max_x`, `extrapolate`), Vector Curves (`curves` as three per-channel curves, no combined
  curve), Mix (Legacy) (`mix_type`, `use_clamp`), Normal (`direction`), Radial Tiling (`use_normalize`), Gabor (`type`).
  Mix's `blend_type` identifiers lowercase onto `MixNode`'s enum names except where the vendored `NODE_DEFINE` differs;
  the differing ones get a private alias table, cited.
- **Guard**, **export tests** (`tests/blender/test_sync_shader_batch_21.py`): one per row against the vendored
  definition, one per enum value and per non-default parameter, one per golden scene's exported lists.
- **Doctests** (`src/test/test_cycles_svm_batch_21.cpp`): the six new cases, each against the vendored function on the
  same float inputs (exact), and the three Info nodes' constant outputs on a triangle hit.
- **Golden scenes** (`tests/blender_it/golden_batch_21_scenes.py`): Float Curve, Vector Curves, Mix (Legacy) (a few blend
  types), Normal (Dot of Generated), Radial Tiling, Light Falloff (Linear output, scaled), Gabor (default). Bounds derived
  in the module. Gabor is a hash-driven texture: if it misses the band it is recorded as a gap (rulings 1-2).
- **Mutations**: per row with a getter, a getter mutant and (Mix, Gabor) an enum mutant; per row a socket-name mutant.

## Results (2026-11-05)

### Deviations from the steps above

1. **Vector Curves has no row.** Its fragments are vendored (`VectorCurvesNode` node define, constructor,
   `constant_fold`, both `compile`s), but `VectorCurvesNode.inc:5` declares `curves` as `SOCKET_VECTOR_ARRAY`, and the
   binding accepts only FLOAT_ARRAY and COLOR_ARRAY (`src/blender/python.cpp:821-857`), as the CONTRACT
   `src/blender/_painterly.pyi:66-70` says ("the two array parameter types"). Accepting it is a contract change, so it
   stops here. **Proposed amendment** (for Opus): `_painterly.pyi:66-70` gains "and a sequence of 3-sequences for
   VECTOR_ARRAY (VectorCurvesNode.inc:5)", and `set_array_parameter_from_python` (`python.cpp:824`) treats
   VECTOR_ARRAY as it treats COLOR_ARRAY (both are `array<packed_float3>`, `graph/node_type.h`). The row would then be
   `NodeRow("vector_curves", ("Fac", "Vector"), ("Vector",), getter)`, the getter sampling curves 0-2 at 257 positions
   over the three curves' range, without the combined curve (`blender/util.h:218-281` with `rgb_curve = false`).
2. **Nine rows**, not ten; the three Info nodes are tested by export and doctest only (constant outputs).
3. The colour of every golden scene comes from a Color Ramp (N5's row) of Generated, not from Generated itself: the
   plane's Generated z is constant, so a colour from Generated would not vary in blue.
4. Doctests reach the six new cases; NODE_FLOAT_CURVE and NODE_MIX were already reached
   (`src/test/test_cycles_svm_stack_nodes.cpp:233`, `:320`). Light Falloff and the Info cases need `sd->ray_length`
   and `sd->type`, which `painterly_svm_test_run` leaves at zero, so the test file has its own three-line runner that
   sets them (`run_with`); `cycles_svm_test_support.h` is unchanged.

### Golden scenes (64 px, B9's rule, BAND = 2^-30 = 9.31e-10 in output space)

Measured with `tests/blender_it/test_golden_batch_21.py`'s `render()` (Blender 5.2.2, this branch's extension).

| scene | max abs(P - C) | band units | Cycles max radiance | distinct R / G / B | result |
|---|---|---|---|---|---|
| `float_curve` | 8.731e-10 | 0.938 | 0.78125 | 184 / 202 / 202 | pass, committed |
| `mix_legacy_multiply` | 9.313e-10 | 1.000 | 0.649007 | 4082 / 4046 / 227 | pass, committed |
| `mix_legacy_hue` | 8.149e-10 | 0.875 | 0.652832 | 1191 / 1199 / 1606 | pass, committed |
| `normal` | 9.313e-10 | 1.000 | 0.696995 | 4095 / 4096 / 4095 | pass, committed |
| `mix_legacy_overlay` | 1.863e-09 | 2.000 | 0.816854 | 4046 / 4047 / 222 | **gap** |
| `mix_legacy_add_clamp` | 1.164e-09 | 1.250 | 0.875 | 414 / 574 / 158 | **gap** |
| `radial_tiling` | 1.397e-09 | 1.500 | 0.530265 | 4095 / 4096 / 336 | **gap** |
| `gabor_2d` | 1.141e-08 | 12.25 | 0.716427 | 4094 / 4096 / 4096 | **gap** |
| `gabor_3d` | 1.304e-08 | 14.00 | 0.688801 | 4093 / 4094 / 4095 | **gap** |
| `light_falloff_linear` | 4.572e-05 | 49088 | 0.629517 | 202 / 189 / 181 | **gap** (cause found) |
| `light_falloff_constant_smooth` | 9.956e-05 | 106898 | 0.657335 | 197 / 185 / 192 | **gap** (cause found) |

### Golden gaps

- **Light Falloff: Painterly's `ray_length` is measured from the camera, Cycles' from the near clip plane.** Cycles
  starts a camera ray on the near clip plane: `projection_orthographic(nearclip, farclip)` (`upstream/scene/camera.cpp:257`)
  maps raster z = 0 to camera z = nearclip, and the perspective camera starts the ray there
  (`ray->P += nearclip * ray->D`, `ray->tmin = 0`, `kernel/camera/camera.h:166-169`; the thin-lens branch at
  `:202-204` does the same for DOF). So on this scene Cycles' `ray_length` is 5.5 - 0.1 = 5.4 (Blender's default
  `clip_start` 0.1) and Painterly's is 5.5 (`shader_data.h:66`, `isect.t * len(ray.d)` from the camera). The numbers
  agree with that exactly: Linear is 0.15625 * 5.4 = 0.84375 in Cycles against 0.859375 in Painterly; at Cycles' maximum
  radiance 0.629517 the ramp colour is 0.629517 / 0.84375 = 0.74610, and 0.74610 * 0.15625 * 0.1 / 255 = 4.572e-5,
  the measured max. Every earlier golden scene reads no `ray_length`, which is why none missed. **Proposed** (outside
  this card's paths): `painterly_svm_shader_setup` sets `ray_length` from the near-clip start as Cycles does (the
  camera's `clip_start` through the camera sync), or the camera ray starts there; either is a SPEC/camera question for
  Opus. The nodes' evaluation itself is exact (doctest `NODE_LIGHT_FALLOFF`).
- **Gabor (12-14 band units).** A sum of hashed impulses in 3x3 (2D) or 3x3x3 (3D) cells (`kernel/svm/gabor.h`):
  Generated's round-off moves the evaluation point and the kernel is steep; this is rulings 1-2's class (hash and steep
  nodes), for experiment 016. The doctest shows the case equals the vendored functions bit for bit.
- **Overlay (2.0), Add with Clamp (1.25), Radial Tiling (1.5).** Small multiples of the band, in nodes whose
  evaluation is exact in the doctests (`NODE_MIX` was already doctested). Like batch 16's HSV/HSL gaps (2.1-2.6 band
  units), they are candidates for experiment 016's contraction and compile-flag question. Cycles' own lever spread on
  these scenes (`measure_levers.py`) was not measured.

The seven gap scenes are registered in `golden_scenes.py` so they can be re-measured; their tests are not committed
(`test_golden_batch_21.py`'s `PASSING_SCENES` holds the four that pass).

### Mutations (each applied and reverted in one shell command, against `tests/blender/test_sync_shader_batch_21.py`)

| mutant | first failing test |
|---|---|
| getter: Float Curve `"extrapolate": True` | `test_the_float_curve_range_and_extend_parameters` |
| getter: Mix (Legacy) `"use_clamp": False` | `test_the_mix_clamp_parameter` |
| enum: Mix (Legacy) `"mix_type": "mix"` | `test_the_mix_type_parameter[DARKEN]` |
| getter: Normal `direction` constant (0, 0, 1) | `test_the_normal_direction_parameter` |
| getter: Radial Tiling `use_normalize` False | `test_the_radial_tiling_normalize_parameter` |
| enum: Gabor `3D` -> `2D` | `test_every_gabor_type_maps_to_its_node_enum_name` |
| socket: Float Curve `Factor` -> `Fac` | `test_the_row_is_the_vendored_node_definition[ShaderNodeFloatCurve-...]` |
| socket: Mix (Legacy) `Color2` -> `Color_2` | `test_the_row_is_the_vendored_node_definition[ShaderNodeMixRGB-...]` |
| socket: Normal `Dot` -> `Dott` | `...[ShaderNodeNormal-...]` |
| socket: Radial Tiling `Sides` -> `Side` | `...[ShaderNodeRadialTiling-...]` |
| socket: Light Falloff `Smooth` -> `Smoothness` | `...[ShaderNodeLightFalloff-...]` |
| socket: Gabor `Orientation 2D` -> `Orientation2D` | `...[ShaderNodeTexGabor-...]` |
| socket: Curves Info `Is Strand` -> `IsStrand` | `...[ShaderNodeHairInfo-...]` |
| socket: Point Info `Radius` -> `Size` | `...[ShaderNodePointInfo-...]` |
| socket: Volume Info `Flame` -> `Fire` | `...[ShaderNodeVolumeInfo-...]` |

Light Falloff and the three Info nodes have no parameter, so they have no getter or enum mutant. A first run of the
two getter mutants matched Math's and RGB Curves' identical lines instead and survived; anchored on the batch-21
lines, both die.

## Verification on the committed tree (2026-11-16, Haiku lane n21)

Run through `.tmp/haiku/make.sh` in worktree `v1x-n21`; each line is the key result.

- `check`: ctest `painterly_tests` 100% passed (87 s, including `test_cycles_svm_batch_21.cpp`); pytest `-m "not slow"` 1187 passed, 3 skipped, 32 deselected; "All checks passed!".
- `test-blender`: `tests/blender` 379 passed, 3 skipped.
- `blender-it`: `tests/blender_it -m slow` 25 passed, 6 deselected (the four passing batch-21 scenes among them, `test_golden_batch_21.py`).
- `vendor-check`: 183 vendored files and 464 fragments match `third_party/cycles/VENDORED.toml`.
- `audit`: RESULT: PASS.
- Mutation table below re-run on 2026-11-16 (each mutant applied in place and restored by a runner with a `finally`; `tree clean` after). All 15 die at the test named.
- The seven gap scenes' numbers above are from the 2026-11-05 measurement; they were not re-measured in this run (they are not in `PASSING_SCENES`, so `blender-it` does not render them).

## Commit

`V1X-N21: node batch 21: Float Curve, Mix (Legacy), Normal, Radial Tiling, Light Falloff, Gabor and the three Info
nodes`. allowedPaths: batch 16's list with `21` for `16` (`node_table.py`, the guard, the batch's export test, golden
scenes and golden test, `golden_scenes.py`, `third_party/` through `vendor_sync.py`, `src/cycles/svm_nodes.toml`),
plus `src/test/test_cycles_svm_batch_21.cpp`, `src/test/CMakeLists.txt`, this file and
`docs/tasks/V1X/NODES-inventory.md`.
