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
  direction. On a camera ray the two agree up to float32 round-off, so its golden scene is a real test.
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

## Commit

`V1X-N21: node batch 21: ...`. allowedPaths: batch 17's list with `21` for `17`, plus this file and
`docs/tasks/V1X/NODES-inventory.md`.
