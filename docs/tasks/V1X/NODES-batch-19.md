# V1X-NODES batch 19: Bump, Normal Map, Displacement (as bump) and Tangent

Written by the batch-19 worker on 2026-11-05, before any code, as the task asked. It follows the pattern of
`docs/tasks/V1X/NODES-batches-13-15.md` ("The pattern every batch follows", and its Opus rulings) and batch 16's
vendoring rules (same file, "Batch 16"). Paths under `upstream/` are Blender v5.2.2's `intern/cycles/`
(`.cache/vendor/blender-v5.2.2/intern/cycles`); paths under `third_party/` are the vendored copies.

## Scope

| Blender idname | Cycles class (type name) | SVM node types it emits |
|---|---|---|
| `ShaderNodeBump` | `BumpNode` (`bump`) | `NODE_SET_BUMP`, plus the height graph copied three times (`SHADER_BUMP_CENTER`, `_DX`, `_DY`) by `ShaderGraph::refine_bump_nodes` (`upstream/scene/shader_graph.cpp:946-1003`), whose texture-coordinate nodes become their `*_DERIVATIVE` variants |
| `ShaderNodeNormalMap` | `NormalMapNode` (`normal_map`) | `NODE_NORMAL_MAP` |
| `ShaderNodeTangent` | `TangentNode` (`tangent`) | `NODE_TANGENT` (or `NODE_TANGENT_DERIVATIVE` inside a bump height graph) |
| `ShaderNodeDisplacement` | `DisplacementNode` (`displacement`) | `NODE_DISPLACEMENT` |
| Material Output `Displacement` linked, `Material.displacement_method == 'BUMP'` | `ShaderGraph::bump_from_displacement` (`upstream/scene/shader_graph.cpp:1005-1096`) adds a `BumpNode` and a `SetNormalNode` | `NODE_SET_BUMP`, `NODE_CLOSURE_SET_NORMAL`; and `NODE_SET_DISPLACEMENT` in the separate displacement program (`OutputNode::compile`), which painterly never evaluates |

Vector Displacement (`ShaderNodeVectorDisplacement`) is not in this batch: its tangent space needs the same UV
tangent attribute as Normal Map's (see "Mesh attributes").

## How Cycles evaluates them

- **Bump** (`upstream/kernel/svm/displace.h:20-98`, `svm_node_set_bump`). The surface gradient comes from the
  position differential: `dP = differential_from_compact(sd->Ng, sd->dP)` (`:35`), `Rx = cross(dP.dy, N)`,
  `Ry = cross(N, dP.dx)` (`:49-50`), `det = dot(dP.dx, Rx)`, and
  `N' = safe_normalize(filter_width * |det| * N - scale * sign(det) * surfgrad)` (`:79-80`). The three height samples
  `h_c`, `h_x`, `h_y` differ only because the DX/DY copies of the height graph offset their texture coordinate by
  `data.dx * bump_filter_width` (`upstream/kernel/svm/tex_coord.h:198-206`, `geometry.h:67-74`,
  `attribute.h:181-187`), and `data.dx` comes from `sd->dP`, `sd->du`, `sd->dv` and `sd->dPdu`/`dPdv`.
  If `N'` is zero the node outputs `N` unchanged (`:81-83`).
- **Normal Map** (`upstream/kernel/svm/tex_coord.h:220-343`). Object, world, Blender-object and Blender-world spaces
  read only `sd->N`, the colour, the strength, `SD_BACKFACING` and the object's normal transform. Tangent space
  (the default) reads the corner attributes `ATTR_STD_UV_TANGENT[_UNDISPLACED]` and
  `ATTR_STD_UV_TANGENT_SIGN[_UNDISPLACED]` (`NormalMapNode::compile`, `upstream/scene/shader_nodes.cpp:7771-7814`),
  `ATTR_STD_NORMAL_UNDISPLACED`, and the `SHADER_SMOOTH_NORMAL` bit of `sd->shader`. With either tangent attribute
  missing it outputs `sd->N` (`tex_coord.h:246-252`).
- **Tangent** (`upstream/kernel/svm/tex_coord.h:345-414`). Radial reads `ATTR_STD_GENERATED` and `sd->N`. UV Map
  reads `ATTR_STD_UV_TANGENT`; with it missing the output is zero (`:354-357`).
- **Displacement node** (`upstream/kernel/svm/displace.h:114-145`). `(height - midlevel) * scale * normal`, in object
  or world space: `sd->N` (or the Normal input) and the object transforms. No differential.
- **Displacement as bump.** With `displacement_method` BUMP, Cycles' `ShaderManager::device_update_pre` finalizes the
  graph with `do_bump` (`upstream/scene/shader.cpp`; painterly's copy is
  `src/painterly/scene/svm/shader_manager.h:157-164`): the displacement graph is copied three times into a new
  `BumpNode` whose output goes through `SetNormalNode` (`NODE_CLOSURE_SET_NORMAL`, `upstream/kernel/svm/closure.h:1519-1526`),
  which writes `sd->N` before the surface closures are evaluated. `NODE_ENTER_BUMP_EVAL`/`NODE_LEAVE_BUMP_EVAL` are
  emitted only for `displacement_method` BOTH (`upstream/scene/svm.cpp:1095-1101`).

## ShaderData: what painterly provides and what is missing

`painterly_svm_shader_setup` (`src/painterly/kernel/svm/shader_data.h:28-108`) against Cycles'
`shader_setup_from_ray` (`upstream/kernel/geom/shader_data.h:47-134`):

| Field | Read by | Painterly | Cycles |
|---|---|---|---|
| `P`, `wi`, `ray_length`, `object`, `prim`, `type`, `u`, `v`, `object_flag` | all | set (`:64-79`) | set |
| `N`, `Ng` | Bump, Normal Map, Tangent, Displacement | set; `Ng = N` = the shading normal (`:85-87`) | `N` smooth normal, `Ng` the true face normal |
| `dP` (compact) | Bump (`displace.h:35`), every `*_DERIVATIVE` node | **0** (`:51-52`) | `ray->dP + t * ray->dD` (`geom/shader_data.h:130`) |
| `dI` | Incoming derivatives | **0** (`:53`) | `differential_incoming_compact(ray->dD)` (`:131`) |
| `du`, `dv` | UV / Generated / Parametric derivatives | **0** (`:54-55`) | `differential_dudv_compact` (`:132`) |
| `dPdu`, `dPdv` | Geometry Tangent fallback, Vector Displacement fallback | **0** (`:58-59`) | `triangle_dPdudv` (`:206-212`) |
| `ray_P`, `ray_dP` | not read by this batch | 0 | the ray's |
| `flag & SD_BACKFACING` | Normal Map (flips `N`) | never set (by design, `:83-84`, SPEC §6) | set on back faces |
| `shader & SHADER_SMOOTH_NORMAL` | Normal Map tangent space | not set (painterly's `cycles_shader` index) | set for smooth triangles |

The missing piece for Bump is the **ray differential**: painterly has none, by B3's decision 6 (the comment at
`shader_data.h:47`). With `sd->dP = 0`, `du = dv = 0`, every DX/DY height sample equals the centre one, `Rx = Ry = 0`,
`det = 0`, `N'` is zero and Bump outputs its Normal input unchanged (`displace.h:81-83`). So Bump in painterly is an
identity on the normal, exactly what R1 called "a silent no-op" (`docs/research/R1-shader-analogs.md:73`).

## Mesh attributes

The geometry sync passes per mesh only corner normals, the active render UV map and Generated
(`src/blender/_painterly.pyi:102-112`, `add_mesh`); the core's attribute map holds only `ATTR_STD_GENERATED` and
`ATTR_STD_UV` (`src/painterly/scene/device_scene.cpp:289-310`). There is no UV tangent and no tangent sign. Cycles'
Blender sync computes them with MikkTSpace when a shader requests them (`upstream/blender/mesh.cpp`, `mikk_compute_tangents`).
Adding them changes `add_mesh`, which is a CONTRACT file (`_painterly.pyi`), so it is not done here.

## The shading normal

Even with a correct perturbed normal, a painterly lobe has no normal: `KernelPainterlyLobe` is `kind`, `weight`,
`ior` (`src/painterly/kernel/types.h:90-94`, CONTRACT), and the path bounces about the triangle's shading normal
(`src/painterly/kernel/integrator/path.h:98-102`, SPEC §6 "Triangles"). The closure normal that Bump, Normal Map and
`NODE_CLOSURE_SET_NORMAL` produce (and every BSDF's `Normal` input) is dropped by the collector
(`src/painterly/kernel/svm/collect.h`). So no node of this batch can change lighting in painterly today; they can only
produce values (a normal or tangent read as a colour, as the golden harness reads it).

## Feasibility, node by node

| Node / mode | Value output vs Cycles | Shading effect | This batch |
|---|---|---|---|
| Tangent, Radial | exact where `sd->N` is (golden scene) | none needed (it is a value) | row, case, golden |
| Tangent, UV Map | zero; Cycles gives the MikkTSpace tangent when the mesh has the UV map | — | row; warning |
| Normal Map, Object/World/Blender Object/Blender World | exact on front faces | dropped (lobe has no normal) | row, case, golden; warning when linked to a closure is not added (see Open 3) |
| Normal Map, Tangent | `sd->N`; Cycles perturbs when the mesh has the UV map | dropped | row; warning |
| Displacement node | exact (no differential) | — | row, case, golden |
| Bump | identity (`N` in, `N` out); Cycles perturbs | dropped | row, case; warning; no golden (see below) |
| Output Displacement, method BUMP | the surface renders; the bump is an identity | dropped | case (`NODE_SET_BUMP`, `NODE_CLOSURE_SET_NORMAL`); golden of the surface colour; warning |
| Output Displacement, method DISPLACEMENT or BOTH | painterly's shim `Shader` is always DISPLACE_BUMP (`src/cycles/shim/scene/shader.h:77`): no true displacement | — | warning |

Bump has no golden scene: its Cycles output depends on Cycles' differentials, and painterly's is its input. Even
with a constant height, Cycles renormalizes the normal twice (`displace.h:79-89`) where painterly returns it
unrenormalized, which is not bit-exact. It is tested by export only, and the gap is recorded.

Before this batch, a material with its Displacement linked could not render: its program emits `NODE_SET_BUMP` and
`NODE_CLOSURE_SET_NORMAL`, which are in `src/cycles/svm_nodes.toml`'s `unsupported` list, so
`PainterlyShaderManager` throws (`src/painterly/scene/svm/shader_manager.h:322-329`). Moving both to `cases` makes
such a material render its surface.

## What this batch does

1. Vendoring, through `tools/vendor_sync.py` only (batch 16's rules):
   - `add kernel/svm/displace.h` (`svm_node_set_bump`, `svm_node_displacement`); its includes are vendored.
   - `add-fragment scene/shader_nodes.cpp node_define NormalMapNode TangentNode DisplacementNode`, and their
     `member` fragments (constructor, `attributes`, `compile` SVM and OSL, `constant_fold` where it exists).
     `BumpNode` and `SetNormalNode` are already vendored (`third_party/cycles/VENDORED.toml:1835`, `:1907`).
   - `add-fragment kernel/svm/svm.h svm_case` for `NODE_SET_BUMP`, `NODE_CLOSURE_SET_NORMAL`, `NODE_DISPLACEMENT`,
     `NODE_NORMAL_MAP`, `NODE_TANGENT`, `NODE_TANGENT_DERIVATIVE` and (found by the first blender-it run)
     `NODE_SET_DISPLACEMENT`.
   - `src/cycles/svm_nodes.toml`: the include `kernel/svm/displace.h`, the seven cases, and `NODE_SET_BUMP`,
     `NODE_CLOSURE_SET_NORMAL` and `NODE_SET_DISPLACEMENT` removed from `unsupported`.
   - Standing ruling (N5, N6): one `OSLCompiler` stub, `parameter(const char *, ustring)` (upstream
     `scene/osl.h:182`), in `src/cycles/shim/scene/osl.h`, for `TangentNode::compile(OSLCompiler &)`.
   - `src/test/test_cycles_svm_unsupported.cpp` used `NODE_SET_BUMP` and `NODE_CLOSURE_SET_NORMAL` as its refusal
     examples. Their graphs now update; the test says so, and adds a displacement-as-bump graph.
2. Rows in `node_table.py` for the four idnames, enum mappings by lowercase (bpy 5.2.2's identifiers all lowercase
   onto Cycles' NodeEnum names: probe in the commit), and the getters of `upstream/blender/shader.cpp:873-877`,
   `:1134-1142`, `:1149-1156`, `:1169-1173`.
3. Warnings, once per material through the material sync's existing fallback channel (`sync/material.py`, `_record`):
   Bump present; Normal Map in tangent space; Tangent in UV Map mode; Output Displacement linked with
   `displacement_method` other than BUMP; Output Displacement linked at all (the bump is an identity).
4. Tests: guard sets, export tests (`tests/blender/test_sync_shader_batch_19.py`), golden scenes
   (`tests/blender_it/golden_batch_19_scenes.py`, `test_golden_batch_19.py`) for Tangent radial, Normal Map in the
   four non-tangent spaces, the Displacement node, and the displacement-as-bump surface.

## Outcome (2026-11-05)

- Golden tests that meet the band: `displacement_object` and `displacement_bump`.
- Golden gaps (not committed as tests; table in `tests/blender_it/golden_batch_19_scenes.py`): Tangent radial and
  the six Normal Map scenes miss by 5.4-7.6 band units, Displacement in World space by 1.25, and Bump (the identity)
  by 7.3e8. The cause of the small misses is not diagnosed; it goes to experiment 016.
- Mutations (scratch copies; each killed by the first failing export test): a getter, an enum mapping and a socket
  name per node, and two warning conditions.

## Proposed SPEC amendments (not done here; for Opus and Micah)

1. **Shading normal from the closure** (SPEC §6 "Triangles", CONTRACT `types.h` `KernelPainterlyLobe`): a lobe
   carries the closure's `N`; the diffuse, mirror and transparent bounces use it (flipped to face the ray under
   `two_sided`), the glass lobe its unflipped value. This is what makes Bump, Normal Map, displacement-as-bump and a
   BSDF's Normal input visible. The smallpaint reference path is unchanged (its closures' `N` is the shading normal).
2. **Ray differentials** (B3 decision 6; R1 decision 8): camera rays carry Cycles' `dP`/`dD`
   (`upstream/kernel/camera/camera.h`), the hit sets `sd->dP`, `dI`, `du`, `dv`, `dPdu`, `dPdv` as
   `shader_setup_from_ray` does, and bounces transfer them as Cycles does. Alternative (R1): a named knob
   `bump_filter_width` in world units that sets `sd->dP` directly. Either is a SPEC decision.
3. **UV tangents** (CONTRACT `_painterly.pyi` `add_mesh`): an optional `(T, 3, 3)` corner tangent and `(T, 3)` sign of
   the active UV map from `Mesh.calc_tangents()`, stored as `ATTR_STD_UV_TANGENT` and `ATTR_STD_UV_TANGENT_SIGN` (and
   their undisplaced twins, equal without true displacement). Normal Map tangent space, Tangent UV Map and Vector
   Displacement need it.

## Open for Opus

1. Should Bump keep a row (an identity plus a warning), or stay unknown so the material falls back to the constant
   mapping? This batch keeps the row: the rest of the material (its colours) then renders exactly, and the warning
   says the bump is lost. Without a row, one Bump node turns the whole material grey.
2. The Displacement warning fires for every material with Output Displacement linked, because painterly drops the
   bump. If amendment 1 lands, the warning narrows to methods DISPLACEMENT and BOTH.
3. A warning for a Normal Map (any space) that feeds a closure's Normal is the same fact as amendment 1 and is left to
   it; a Normal Map read as a value is exact.

## Acceptance

As `NODES-batches-13-15.md` "Acceptance", with the golden gaps (Bump) in the commit message.

## Commit

`V1X-N19: node batch 19: Bump, Normal Map, Displacement (as bump) and Tangent`
