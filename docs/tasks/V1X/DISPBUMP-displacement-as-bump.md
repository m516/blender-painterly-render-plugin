# V1X-DISPBUMP: Material Output Displacement as Cycles' bump_from_displacement

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 5 hours, about 350 lines changed. Checkpoint: commit after step 4
(the export changes and their tests, no new goldens) so that a stop leaves a green tree.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Principle (Micah): Painterly is a painterly Cycles, so a material
whose Material Output Displacement is linked renders as Cycles renders it under its default displacement method, 'Bump Only'.

## Goal

A material with Surface and Displacement linked and `displacement_method == 'BUMP'` shades its closures with the normal
Cycles' `ShaderGraph::bump_from_displacement` computes, in both bounce modes (V1X-LOBENORMAL carries it to the lobes).
The three methods:

| `displacement_method` | Cycles (v5.2.2) | Painterly after this card |
|---|---|---|
| `BUMP` (default) | the displacement graph is evaluated three times and becomes a bump; geometry is not moved | the same, bit-for-bit the same graph; no warning |
| `DISPLACEMENT` | geometry is moved at mesh update; no bump (`has_bump_from_displacement` false, `scene/shader.cpp:549`); shading normals come from the displaced mesh | no true displacement until v2: the displacement is rendered as the bump of `BUMP` (the fallback, Opus's ruling 2026-11-17 under Micah's M2: fallback plus warning; Blender's legacy EEVEE fell back the same way); one warning naming the v2 deferral |
| `BOTH` | displaced geometry plus a bump in object space on the undisplaced position (`finalize(..., bump_in_object_space = true)`, `NODE_ENTER_BUMP_EVAL`) | no true displacement until v2: the bump of `BUMP` evaluated in world space; one warning naming the v2 deferral and that the bump differs from Cycles' on a non-uniformly scaled object |

## What Cycles does (read exactly; quote file:line in your preconditions)

All paths below are under `.cache/vendor/blender-v5.2.2/intern/cycles/`.

- `scene/shader.cpp:546-554`: `has_bump_from_displacement = (displacement_method != DISPLACE_TRUE) && Surface linked &&
  Displacement linked`; `finalize(scene, do_bump = has_bump_from_displacement, bump_in_object_space = (method == DISPLACE_BOTH))`.
  A Displacement link with no Surface link does nothing.
- `scene/shader_graph.cpp:1005-1098`, `bump_from_displacement(use_object_space)`:
  1. `find_dependencies` of the Output's Displacement input; a new `BumpNode` with `use_object_space` as given, `Distance = 1.0`
     (Strength 1, Invert false, Filter Width its default 0.1, `shader_nodes.cpp:7208-7230`).
  2. Three copies of the dependency subgraph (`copy_nodes` into `nodes_center`, `nodes_dx`, `nodes_dy`); every node of a copy is
     marked `bump = SHADER_BUMP_CENTER / DX / DY` and `bump_filter_width = bump->get_filter_width()` (0.1). The marks matter to
     `GeometryNode::compile` and `TextureCoordinateNode::compile` (`shader_nodes.cpp:3866-4190`), which emit the `_DERIVATIVE`
     variant with `bump_offset`; at run time `kernel/svm/geometry.h:69-75` and `kernel/svm/tex_coord.h:201-207` add
     `data.dx * bump_filter_width` (or `dy`) to the coordinate. A texture whose coordinate is not from a Geometry or Texture
     Coordinate node (a default coordinate) is also shifted: `shader_graph.cpp` `default_inputs` creates those nodes before this
     step, and they are copied.
  3. Three `VectorMath` Dot Product nodes: `dot(displacement_c, N)`, `dot(displacement_x, N)`, `dot(displacement_y, N)`, where
     `N` is one `GeometryNode`'s `Normal` output. That node also feeds the Bump's `Normal`. The three dots feed `SampleCenter`,
     `SampleX`, `SampleY` (`:1081-1093`).
  4. `Bump.Normal -> SetNormalNode.Direction`, `SetNormalNode.Normal -> Output.Normal` (`:1095-1098`).
- `scene/svm.cpp:1060-1075, 1189-1210`: the bump program is the graph reached from the Output's `Normal` input. It is compiled
  first and falls through into the surface program, so one evaluation of `offset_surface` runs the bump, then the surface.
  `NODE_CLOSURE_SET_NORMAL` (`kernel/svm/closure.h:1519-1526`) writes `sd->N`; every closure node whose Normal input is unlinked
  reads `sd->N` as its default (`stack_load_float3_default(..., sd->N)`, `kernel/svm/closure.h`), so the bumped normal feeds
  every unlinked Normal input; a linked Normal input keeps its own value. The Geometry node's Normal output after the set reads
  the bumped `sd->N`.
- `kernel/svm/displace.h:20-98` (`svm_node_set_bump`): reads `sd->dP` (needs the ray differentials of V1X-BUMP), `Rx = cross(dP.dy, N)`,
  `Ry = cross(N, dP.dx)`, `det = dot(dP.dx, Rx)`, `surfgrad = (h_x - h_c) Rx + (h_y - h_c) Ry`,
  `N' = safe_normalize(fw * |det| * N - scale * sign(det) * surfgrad)`, then the strength blend; object space transforms `N` and `dP`
  in and `N'` out.
- `kernel/svm/displace.h:114-145` (`svm_node_displacement`): `dP = N * (height - midlevel) * scale` (Object: `N` through the inverse
  normal transform, scaled, then `object_dir_transform`; World: as is). `svm_node_set_displacement` (`:101-111`) is emitted only in the
  separate displacement program (`OutputNode::compile`, `shader_nodes.cpp:6578-6586`), which Painterly never evaluates.
- `kernel/svm/displace.h` Vector Displacement: `dP = (vector - midlevel) * scale`; tangent space reads the undisplaced UV tangent
  attributes, with `normalize(sd->dPdu)` as the fallback; object space goes through `object_dir_transform`, world space does not.
  Through a bump the vector is dotted with `N` like any other displacement.

## What already exists (verify, do not rebuild)

Painterly vendors Cycles' compiler, so the transform above is already performed: `src/painterly/scene/svm/shader_manager.h:157-164`
sets `has_bump_from_displacement` and calls `finalize(...)` exactly as `scene/shader.cpp:549-554` does, and the vendored `svm.cpp`
compiles the bump program in front of the surface program. The shim `Shader` has only `DISPLACE_BUMP`
(`src/cycles/shim/scene/shader.h:53-77`), so `BUMP_STATE` is never needed. `NODE_SET_BUMP`, `NODE_CLOSURE_SET_NORMAL`,
`NODE_DISPLACEMENT` and `NODE_SET_DISPLACEMENT` have cases (`src/cycles/svm_nodes.toml:148-159`); `ShaderNodeDisplacement` has a row
(`node_table.py:1435`); `displacement_bump_scene` is a golden that meets the band today because its Emission ignores the normal
(`golden_batch_19_scenes.py:218`). What is missing: (a) after V1X-BUMP the bump has non-zero input, so the normal now changes; this
card proves it with tests and goldens that read the normal; (b) the exporter still warns that the bump is dropped
(`export.py:449-452`) and treats `DISPLACEMENT` and `BOTH` as bump (the shim is always BUMP); (c) Vector Displacement has no row;
(d) nothing tests that every unlinked Normal input takes the bumped normal.

## svm_nodes.toml rows (src/cycles/svm_nodes.toml)

| node | state | this card |
|---|---|---|
| `NODE_SET_BUMP`, `NODE_CLOSURE_SET_NORMAL` | cases | none; add the test that a displacement-as-bump program contains both |
| `NODE_DISPLACEMENT` | case | none |
| `NODE_SET_DISPLACEMENT` | case; never reached (displacement program) | none; a doctest that the surface program of a displacement-as-bump shader does not contain it |
| `NODE_ENTER_BUMP_EVAL`, `NODE_LEAVE_BUMP_EVAL` | `unsupported` (emitted only for `DISPLACE_BOTH`) | stay unsupported: the shim cannot request `BOTH`; the manifest test `tests/core/test_svm_nodes_manifest.py` keeps passing; the reason text gains "until true displacement (v2)" |
| `NODE_VECTOR_DISPLACEMENT` | no case (the node has no row, so its material takes the constant fallback) | add the case, through `tools/vendor_sync.py` only (`add-fragment kernel/svm/svm.h svm_case NODE_VECTOR_DISPLACEMENT`, `add-fragment scene/shader_nodes.cpp node_define VectorDisplacementNode` and its `member` fragments), exactly as `NODES-batch-19.md` step 1 did for the others |

## Create / Modify

- Modify: `src/blender/addon/sync/shader/export.py` (messages and `batch_19_messages`; the exported graph for `DISPLACEMENT`),
  `src/blender/addon/sync/shader/node_table.py` (Vector Displacement row and its getter),
  `src/cycles/svm_nodes.toml` (case and the reason text), `third_party/cycles/**` through `tools/vendor_sync.py` only,
  `tests/blender/test_sync_shader_batch_19.py`, `tests/blender_it/golden_batch_19_scenes.py` (new scenes; or a new
  `golden_dispbump_scenes.py` if that file passes 1,000 lines), `tests/blender_it/golden_scenes.py` (register those that meet the band),
  `tests/blender_it/test_golden_batch_19.py`, `tests/core/test_svm_nodes_manifest.py` only if its table needs the new case.
- Create: `src/test/test_displacement_bump.cpp` (registered in `src/test/CMakeLists.txt`), `tests/blender_it/test_dispbump_it.py` (slow).
- Do not touch: `_painterly.pyi` (the method is handled in Python: no binding change), `docs/spec.md`, the oracle.

## Steps

1. Preconditions (quote): the lines above in `scene/shader.cpp`, `shader_graph.cpp`, `displace.h` that you rely on; the current
   warning texts and conditions (`export.py:437-509`); `shader_manager.h:157-164`; that task bump has landed
   (`git log --grep "V1X-BUMP"` on this branch; if its differentials are not on this branch, stop with status blocked).
   Run, in a scratch, a displacement-as-bump material and print the program's node names to confirm `NODE_SET_BUMP`
   and `NODE_CLOSURE_SET_NORMAL` precede the surface nodes.
2. Export (`export.py`). Warnings, each once per material and naming the material:
   - `displacement_method == 'BUMP'` with Displacement linked: no warning (delete `DISPLACEMENT_MESSAGE`).
   - `'DISPLACEMENT'`: `Painterly: {material}: the displacement method DISPLACEMENT moves the mesh, which painterly does not do until
     v2: the displacement is rendered as a bump (Cycles shows the displaced shape)`. The exported graph keeps the link into the
     Output's Displacement socket, exactly as for `BUMP` (Opus's ruling: the bump is the fallback, under M2's fallback-plus-warning
     rule); only the warning differs.
   - `'BOTH'`: `Painterly: {material}: the displacement method BOTH moves the mesh, which painterly does not do until v2: only the
     bump is rendered, in world space (Cycles bumps in object space on the undisplaced mesh, which differs on a non-uniformly
     scaled object)`.
   - A Displacement link with no Surface link warns nothing and changes nothing (Cycles ignores it).
   Keep `BUMP_ONLY_METHOD`; the message constants are module-level, as now. The warning for a Bump node already left with V1X-BUMP.
3. Vector Displacement: vendor as in the table; a `ShaderNodeVectorDisplacement` row (`("Vector", "Midlevel", "Scale")` in, `("Displacement",)` out;
   `space` lowercased to `tangent/object/world`; `attribute` = the UV map name, `""` for the active one). Tangent space needs UV tangents
   (V1X-MESHATTR): until then it uses Cycles' own fallback `normalize(sd->dPdu)` and warns once: `Painterly: {material}: the Vector
   Displacement {node!r} in tangent space uses the surface tangent dPdu: the mesh sync carries no UV tangents`. If `dPdu` is still zero on
   this branch, say so in the commit and make tangent space take the unknown-node path instead (constant fallback with the existing
   unknown-node warning); record which in the commit.
4. Export tests (`tests/blender/test_sync_shader_batch_19.py`; update `test_a_linked_displacement_warns_and_names_a_true_displacement_method`):
   BUMP gives no warning; DISPLACEMENT and BOTH give exactly their one message; Displacement without Surface gives none; the DISPLACEMENT
   export keeps the link into the Output's Displacement, as BUMP and BOTH do; the Vector Displacement row's lists (all three spaces),
   its guard-set entries and the tangent warning. **Checkpoint commit here.**
5. C++ doctests (`src/test/test_displacement_bump.cpp`), each on a hand value:
   - Plane at z = 0 facing the camera, Displacement node `Height = Generated.x` (Generated = (P - bbox min) / size, size_x = s), Scale 1,
     Midlevel 0, Output Displacement linked, a Diffuse BSDF with Normal unlinked: the lobe normal equals
     `normalize((-1/s, 0, 1))` (the filter width cancels: `N' ∝ fw*det*N - scale*sign(det)*surfgrad = a*b*fw*(N - (1/s) ex)` for
     `dP.dx = a ex`, `dP.dy = b ey`), to 1e-5. Derive it in the test's comment.
   - The same material with the Diffuse's Normal linked to a Normal-Map-free constant vector (0, 1, 0): the lobe normal is that
     vector (a linked Normal input keeps its own value).
   - A shader with Displacement linked and Surface unlinked: its program has no `NODE_SET_BUMP`.
   - A Geometry node's Normal output read after the bump equals the bumped normal (emission colour = N * 0.25 + 0.5).
   - The sphere: on a smooth sphere the bumped normal differs from the interpolated normal by the tilt `atan` of the Noise gradient
     within 1e-4 (use a ramp height `Generated.z` so the gradient is known).
   - `BOTH` and `DISPLACEMENT`: through the Python export only (step 4); the core never sees them.
6. Goldens (`golden_batch_19_scenes.py` style: dyadic constants, radiance within [0, 0.9921875], the plane of `golden_scenes.build()`):
   - `dispbump_plane`: Noise Texture (3D, Scale 4, Detail 0 and Roughness 0.5, W unused, Generated coordinate) -> Displacement
     (Midlevel 0.5, Scale 0.125, Object space) -> Output Displacement; Surface = Emission whose Color = Geometry.Normal * 0.25 + 0.5 and
     whose Strength is 0.5 (the `_emit_vector` helper reads a Vector input: pass it the Geometry Normal). The image is the bumped normal.
   - `dispbump_sphere`: the same on a smooth UV sphere (build it with `golden_scenes`' sphere helper if one exists; otherwise a
     `bpy.ops.mesh.primitive_uv_sphere_add` with `shade_smooth()` and a unit radius, 32 x 16, placed as the plane is).
   - `dispbump_flat`: the same graph with Scale 0: the image equals the unbumped normal in both engines (a control; it must meet the band).
   Meet the band (max |P - C| <= 2^-30 under `golden_rule`, Cycles radiance <= 0.9921875): register those that do in `golden_scenes.py` and
   `test_golden_batch_19.py`. A scene that misses goes into the commit message as a "Golden gaps" table (scene, max |P - C|, band units),
   never as a red test and never with a wider band. The bump is a finite difference of float noise, so a miss of a few band units is
   expected; say whether the miss is on the whole image or at the edges.
7. Slow test (`tests/blender_it/test_dispbump_it.py`; `bounce = cycles`, n = 8 seeds at 256 passes in Painterly against Cycles 8 seeds at
   512, Clamp 0): a plane with the `dispbump_plane` displacement and a Diffuse (Color 0.5), lit by a point light at a grazing angle so
   the bump shows; key = eroded mean of two fixed windows (one on a noise ridge side, one on a trough side); `compare_ensembles` at
   alpha 0.01 with the power guard (copy the pattern and helpers of `tests/blender_it/test_bump_it.py` from task bump, or of
   `test_cycles_bounce.py` if that file is not on this branch). Also assert the flat control (Scale 0) differs from the displaced render
   in both engines (power check). Run it once, in the foreground, alone; quote runtime and ratios. If it cannot finish in 10 minutes,
   report its timing in the commit and mark the commit `UNVERIFIED:`.
8. Mutations (scratch copies; each must fail one named test): the three copies share one subgraph (centre reused for dx and dy); the
   dot with `N` removed (the displacement vector's x used as height); `Distance` 1.0 changed to 0.1; the SetNormal link not made (the
   bumped normal discarded); `DISPLACEMENT` exporting no warning; `BOTH` exporting no warning; a Displacement link
   without Surface still compiled as bump; the Vector Displacement `space` mapping swapped (object and world); the filter-width offset
   not applied to the Geometry/Texture Coordinate copies (check which test kills it: it should be the golden or the slow test, and say so).
   Report a mutant table: mutant, killing test, result.
9. Run `make.sh build lint`, the pytest files you changed, then (goldens) `make.sh extension reference-blend` and the golden pytest.
   The coordinator runs the gate.

## Acceptance

1. Warning text `DISPLACEMENT_MESSAGE` ("evaluated as a bump, which painterly drops") is gone; BUMP warns nothing; DISPLACEMENT and BOTH
   warn once each, naming v2. 2. Doctests pass; every mutant fails. 3. Goldens meet the band or sit in a recorded gaps table;
   `dispbump_flat` meets it. 4. The slow test passes with its runtime quoted. 5. Oracle and T5.4 parity unchanged.

## SPEC (proposed text for Opus; not applied here)

Append to the SPEC §6 "Blender extras" ray-differentials bullet:

> A material whose Material Output Displacement is linked is rendered as Cycles renders it under `displacement_method = 'BUMP'`
> (`ShaderGraph::bump_from_displacement`): the displacement graph is evaluated at the hit and at two offsets of the ray
> differentials, its height is the dot product with the geometric normal, and the resulting Bump normal becomes the shading normal of
> every closure whose Normal input is unlinked. Painterly has no true displacement before v2: `DISPLACEMENT` and `BOTH` render the
> displacement as this bump, in world space (the fallback), and each warns once, naming the deferral.

## Prerequisites

V1X-BUMP (task `bump`: ray differentials and `sd->dP`; on its branch the head is `UNVERIFIED:` and sets no `dPdu`, `dPdv`, `du`, `dv`;
this card needs only `dP`), V1X-LOBENORMAL (task `lobenormal`: the bumped normal reaches the lobes), `steward: SPEC §6`. Tangent-space Vector
Displacement is complete only with V1X-MESHATTR. Opus question: `BOTH`'s object-space bump needs the shim to know the method, i.e. a
`displacement_method` argument in `_painterly.pyi` `add_shader`; this card avoids the binding change and records the gap.

## Commit

`V1X-DISPBUMP: Material Output Displacement as Cycles' bump_from_displacement (SPEC §6)`, with the golden numbers and the mutant table.
