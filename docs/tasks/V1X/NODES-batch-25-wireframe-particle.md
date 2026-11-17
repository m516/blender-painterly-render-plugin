# V1X-NODES batch 25: Wireframe and Particle Info

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 3 hours, about 250 lines.

## Scope

`ShaderNodeWireframe` (`WireframeNode`, `scene/shader_nodes.cpp:6440-6480`) and `ShaderNodeParticleInfo`
(`ParticleInfoNode`, `:4730-4890`).

## What Cycles does

- Wireframe: `blender/shader.cpp:835-839`: `use_pixel_size = custom1`; inputs `Size` (0.01), output `Fac`. `svm_node_wireframe`
  (`kernel/svm/wireframe.h:83-120`) reads the triangle's three vertices (`triangle_vertices`, `:26`, then
  `object_position_transform` unless `SD_OBJECT_TRANSFORM_APPLIED`, `:29-32`) and, in Pixel Size mode, scales by the
  hit's ray differentials (`differential_from_compact(sd->Ng, sd->dP)`, `:92`). Painterly's `ShaderData` zeroes `dP`
  until the `bump` task lands (`shader_data.h:46-49`), so Pixel Size is the open part.
- Particle Info: `:855-857`, no parameter. Eight outputs (`Index`, `Random`, `Age`, `Lifetime`, `Location`, `Size`,
  `Velocity`, `Angular Velocity`) read `kernel_data_fetch(particles, object_particle_id(kg, sd->object))` (`kernel/svm/geometry.h:129-`,
  `kernel/geom/object.h:333-345`, `:407-`). Cycles' table always holds one zeroed entry (`scene/particles.cpp:49-57`), and
  an object that is not a particle has `particle_index` 0, so every output is a constant: zero (Random is a hash of the
  index 0). The same constant-on-a-mesh case as Curves Info and Point Info (batch 21).

## Steps

1. Preconditions, plus: do the shim's `kernel_data_fetch(prims/verts)` calls reach `triangle_vertices` for a Painterly
   triangle (quote the accessor); is there a `particles` array in `src/cycles/shim` (expect no).
2. Vendoring: `add kernel/svm/wireframe.h`; `add-fragment kernel/svm/svm.h svm_case NODE_WIREFRAME NODE_PARTICLE_INFO`; both
   `node_define`s, constructors and `compile`s; the `KernelParticle` table in the shim with one zeroed entry, and
   every object's `particle_index` 0 (a kernel/shim change, no contract change; if the object array needs a field, propose it).
3. Wireframe: the evaluator needs `triangle_vertices` of Painterly's mesh (world space: R9 bakes the transform into the
   vertices, so no transform). Pixel Size: if `sd->dP` is still zero at this base, the node renders as Cycles does with a
   zero footprint (read `wireframe.h:22-80` to say what that value is) and the export warns once "Pixel Size needs ray
   differentials"; when the `bump` task has landed, the warning goes (write both states in the card's results).
4. Rows: Wireframe (`Size` in, `Fac` out, `use_pixel_size` getter), Particle Info (no input, eight outputs).

## Tests, goldens, mutations

- Export: both rows; Pixel Size on and off.
- Doctests: Wireframe's `Fac` against the vendored function at 5 hit points of a triangle (on an edge, near, interior) with
  a fixed `Size`; Particle Info's eight outputs on a triangle hit.
- Goldens (`golden_batch_25_scenes.py`): `wireframe_size` (a unit icosphere or a subdivided plane, Size 0.05, through a
  Color Ramp). Edge distance is a steep function: a miss is a "Golden gaps" entry. Particle Info is export and
  doctest only.
- Mutations: invert the `use_pixel_size` getter; use the object-space vertices; rename `Size`; drop the zeroed
  particle entry (an out-of-range read; the doctest must fail).
