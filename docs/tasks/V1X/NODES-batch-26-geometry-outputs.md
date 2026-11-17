# V1X-NODES batch 26: Geometry's True Normal, Pointiness and Random Per Island

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 4 hours, about 300 lines.

## Scope

The three entries of `UNPROVIDED_OUTPUTS` (`node_table.py:1025-1043`), for `ShaderNodeNewGeometry`:

| output | today's reason | Cycles |
|---|---|---|
| `True Normal` | `ShaderData.Ng` is the shading normal N (`shader_data.h`, `painterly_svm_shader_setup`) | `NODE_GEOM_Ng`: `sd->Ng` is the geometric normal (`kernel/svm/geometry.h`, `geometry_node`); a smooth triangle's N is the interpolated normal |
| `Pointiness` | `ATTR_STD_POINTINESS` not in the object's attribute map | `blender/mesh.cpp:389-535`: per-vertex curvature from one-ring edges, an attribute built only when `need_attribute(ATTR_STD_POINTINESS)` (`:825`) |
| `Random Per Island` | `ATTR_STD_RANDOM_PER_ISLAND` not in the map | `blender/mesh.cpp:573-600`: connected-face islands, a hash per island |

## Prerequisites

`smoothflag` (the per-triangle smooth flag, so `Ng` is the true geometric normal of a flat triangle and, with
R4, of a smooth one) for True Normal; `meshattr` (named mesh attributes and `std` attribute names through
`add_mesh`) for the two attributes. Without `meshattr`, do True Normal only and say so.

## Steps

1. Probe: how `shader_data.h` sets `Ng` and `N`; whether Painterly's `Ng` is the unflipped face normal (R3 back-face
   convention flips both; quote `BACKFACE-cycles-back-face-convention.md`).
2. True Normal: set `Ng` from the triangle's vertices as `triangle_normal` does (`kernel/geom/triangle.h`), not N; the
   Geometry node's True Normal output leaves `UNPROVIDED_OUTPUTS`. Analytic hits keep Ng = N (the surface is smooth), as
   they were `Ng`'s one source.
3. Pointiness and Random Per Island: compute host-side in `src/blender/addon/sync/geometry.py` as `mesh.cpp:413-531` and
   `:573-600` (port the algorithm; cite each step), pass them as the std attributes through the `meshattr` binding, and
   take them out of `UNPROVIDED_OUTPUTS`. The attribute is requested only when a Geometry node's output is linked
   (`requested_attributes`, as the colour attribute is).
4. No vendoring (the node's row exists).

## Tests, goldens, mutations

- Export: the three outputs are no longer in `UNPROVIDED_OUTPUTS` and not warned; the attributes are requested only
  when linked; a group-contained node requests them too.
- Core test: a smooth sphere's True Normal differs from N at a triangle's interior; a flat cube's agrees.
- Host test for Pointiness on a cube and a subdivided plane (against numbers computed by the ported algorithm and
  checked once by hand against Cycles' `bpy` mesh export).
- Goldens (`golden_batch_26_scenes.py`): `true_normal_sphere` (Separate XYZ Z through a ramp), `pointiness_bumpy`
  (a low-poly sphere, subdivided twice), `random_per_island` (a mesh of three disconnected quads). Random hash
  functions are exact in the doctests; a band miss is a gap.
- Mutations: return N for True Normal; drop the island hash seed; change the pointiness ring weight; each fails.

## Results (worker, V1X-NODES 26)

**Probe (step 1).** `painterly_svm_shader_setup` sets a triangle's `sd->Ng` to `normalize(isect.Ng)`, the
geometric normal the BVH returns (`src/painterly/kernel/svm/shader_data.h:171`), and `sd->N` to the
shading normal (`:165-166`). `Ng = N` is only the analytic branch (`:202`). The NODE_GEOM_Ng compile
(`third_party/cycles/fragments/scene/shader_nodes_cpp/member/GeometryNode.compile-SVMCompiler.inc:50-58`)
already reads it. So the premise of the True Normal entry was wrong: the output was provided, and the
`UNPROVIDED_OUTPUTS` entry was stale. The entry is removed (`node_table.py`); no SPEC step.

**True Normal: done.** Core doctests in `src/test/test_svm_shader_data.cpp` ("True Normal is the geometric
Ng of a smooth triangle", "True Normal of a flat triangle is its shading normal"). Export test in
`tests/blender/test_sync_shader_batch_26.py` (link exports, no warning). Batch 15's constants and warning
tests now name Pointiness and Random Per Island as the unprovided pair.

**Pointiness and Random Per Island: ports only.** `src/blender/addon/sync/geometry.py`
(`pointiness_values`, `random_per_island_values`, `cycles_hash_uint`, `_disjoint_set_roots`) port
`attr_create_pointiness` (mesh.cpp:413-531) and `attr_create_random_per_island` (mesh.cpp:573-600). The hash
is checked bit for bit against the vendored `hash_uint` (compiled from `third_party/cycles/util/hash.h`).
The pointiness of a cube is checked by hand: acos(-1/sqrt 3)/pi at every corner; a flat grid gives 0.5.
Their outputs stay in `UNPROVIDED_OUTPUTS`, because nothing passes them to the core yet.

**Proposed amendment (SPEC / contract, Opus's step; not made here).** The core cannot take either attribute
today. `AttributeStd` in `src/blender/_painterly.pyi` is a contract with five names (`""`, `uv`,
`vertex_color`, `uv_tangent`, `uv_tangent_sign`), and `sync` pushes only ATTR_STD_GENERATED and ATTR_STD_UV
(`device_scene.cpp:296-312`). To wire the two:
1. `_painterly.pyi`: add `"pointiness"` (domain `vertex`, k = 1, float32) and `"random_per_island"` (domain
   `face`, k = 1, float32) to `AttributeStd`, a revision of the binding.
2. `src/painterly/scene/mesh.cpp` (the std table, `:54-70`) and `src/blender/python.cpp` (`:531-562`): map the
   names to ATTR_STD_POINTINESS and ATTR_STD_RANDOM_PER_ISLAND (kernel/types.h), with the element each Cycles
   uses (vertex for Pointiness, face for Random Per Island).
3. `device_scene.cpp` (`:296-312`, `:424-440`): push both into the object's attribute map.
4. `geometry.py`: `requested_attributes` asks for them only when a Geometry node's Pointiness or Random Per
   Island output is linked (the colour attribute's pattern, `_attribute_entries`), and `_attribute_entries`
   passes the ports' values as the std entries.
5. `node_table.py`: remove the two `UNPROVIDED_OUTPUTS` entries, and the export test "attributes requested
   only when linked" and the goldens `pointiness_bumpy` and `random_per_island` follow.

Until Opus lands 1 to 5, the goldens for Pointiness and Random Per Island are not written, and the two
outputs keep their warning.

**Golden gaps (V1X-NODES 26 commit message):** `true_normal_sphere`, one run of `make.sh extension
reference-blend` and `tests/blender_it/test_golden_batch_26.py` (the scene is registered, the test file has
an empty PASSING_SCENES). The non-degeneracy and the domain checks pass; the band misses:
max |P - C| = 1.3969838619232178e-09 against BAND = 2^-30 = 9.313225746154785e-10 (1.5 times the band).
