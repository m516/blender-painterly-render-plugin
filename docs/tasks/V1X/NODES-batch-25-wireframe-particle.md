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

## Results (2026-11-17)

Written by the batch-25 worker at base `6a1a221` (f120c34 adds the inventory only), before the commit.

### Preconditions (quoted)

- `grep -c 'shader_nodes_cpp/[a-z_]*/WireframeNode[".]' third_party/cycles/VENDORED.toml` = 0;
  `... ParticleInfoNode[".]` = 0.
- `src/cycles/svm_nodes.toml` has no `NODE_WIREFRAME` or `NODE_PARTICLE_INFO` case (both 0).
- Shim arrays: `triangle_vertices` (vendored `kernel/geom/triangle.h:100-110`) reads `tri_vindex` and `tri_verts`
  through `kernel_data_fetch`, and the shim's `KernelGlobalsCPU` carries both (`data_arrays.h:36-37`).
  The `particles` array exists in `data_arrays.h:71` and was never populated at this base (`grep particles
  src/painterly/scene` is empty), so the `cycles_particles` table is added (Deviation 3).
- bpy 5.2.2 probe (`.cache/blender/.../blender -b --factory-startup`): Wireframe has `use_pixel_size` (False),
  input `Size` (0.0099999998), output `Fac`; Particle Info has no input and eight outputs, `Index`, `Random`,
  `Age`, `Lifetime`, `Location`, `Size`, `Velocity`, `Angular Velocity` (identifiers equal the names).

### Deviations from the card

1. **Pixel Size is live; no warning.** The card expected `sd->dP` to be zero until the bump task lands. It is not:
   `shader_data.h:142-146` sets `sd->dP = painterly_hit_dP(ray, isect)` under `__RAY_DIFFERENTIALS__` (defined,
   `third_party/cycles/kernel/features.h:145`), and BUMP-ray-differentials landed (`3eab313`). The export emits no
   "Pixel Size needs ray differentials" warning. The doctest runs Pixel Size with `sd.dP = 0.25`.
2. **The object transform is applied, not skipped.** The card's step 3 said "world space: R9 bakes the transform into
   the vertices, so no transform". At this base Painterly's `cycles_tri_verts` are the mesh's object-space vertices
   and every object has `object_flag` 0 (`device_scene.cpp:521-543`: instances keep object space, and no object gets
   `SD_OBJECT_TRANSFORM_APPLIED`). So the vendored `object_position_transform` (`wireframe.h:29-32`) is the correct
   path, and the vendored code is used unchanged. The doctest's object 1 (translated by (1, 2, 4)) makes this
   observable: the object-space mutant fails (M2 below).
3. **A `particles` table was added.** `PainterlyDeviceScene` now holds `cycles_particles` (one zeroed `KernelParticle`,
   the dummy particle of `scene/particles.cpp:49-57`), bound to `cycles_.particles` in `bind_globals`
   (`device_scene.h`, `device_scene.cpp`). An object's `particle_index` is 0 (the default `KernelObject`).
4. **Random is not zero.** Particle Info's Random is `hash_uint2_to_float(0, 0)` (`geometry.h:141-145`), a nonzero
   constant; the doctest checks that value, not zero.
5. **The golden scene is a 4 x 4 grid, not a plane or icosphere.** The batch's plane has two triangles, whose edges
   are only the diagonal and the border. `wireframe_size_scene` replaces the mesh with 32 triangles (`GRID_CELLS` = 4)
   and keeps the material, so the wireframe shows grid and diagonal lines. The object is not baked (location
   LOCATION), so the object transform is exercised.

### Results

| check | result |
|---|---|
| `make.sh build lint` | exit 0 (clang-format, ruff, ruff format clean) |
| `tests/blender/test_sync_shader_batch_25.py` | 19 passed |
| `tests/blender/test_sync_shader_node_table.py`, `tests/core/test_svm_nodes_manifest.py` | 10 passed |
| doctests `cycles svm batch 25*`, `painterly svm shader data*` | 13 test cases, 370 assertions passed |
| `make.sh extension reference-blend` | exit 0 |
| `tests/blender_it/test_golden_batch_25.py` (`BLENDER` set) | 1 passed (wireframe_size) |

Golden (64 px, band 2^-30 = 9.313e-10, Blender 5.2.2): `wireframe_size` max |P - C| = 0.0 (`golden_rule.max_abs_difference`,
which maps Cycles through `scene_linear`), so it meets the band with no gap. Cycles' radiance max 0.875, distinct
colour values 4 (both stops appear in both channels).

### Mutations (each run once; C++ ones in the worktree with apply-and-restore, restored and touched)

| mutant | file | test that fails |
|---|---|---|
| M1 invert `use_pixel_size` getter | `node_table.py` `_wireframe_parameters` | `test_the_wireframe_pixel_size_parameter[False, True]`, `test_a_wireframe_exports_its_pixel_size_setting[False, True]`, `test_the_wireframe_size_scene_exports_these_lists` (5 failed) |
| M2 object-space vertices (the three `object_position_transform` calls removed) | `third_party/cycles/kernel/svm/wireframe.h` | `cycles svm batch 25`: "object 1 near an edge" (`CHECK(0 == 1)`, 1 failed) |
| M3 Wireframe socket `Size` renamed `Scale` | `node_table.py` | `test_the_row_is_the_vendored_node_definition[Wireframe]`, plus three export tests (4 failed) |
| M3b Particle Info socket `Angular Velocity` renamed `Spin` | `node_table.py` | `test_the_row_is_the_vendored_node_definition[ParticleInfo]`, `test_a_particle_info_output_exports_with_no_parameter[Angular Velocity]` (2 failed) |
| M4 dummy particle not pushed (`cycles_particles` empty) | `device_scene.cpp` | `painterly svm shader data: the device scene fills Cycles' arrays` (`particles.width == 1` fails, then SIGSEGV) |

### Golden gaps

None: `wireframe_size` meets the band.

### Not verified in this run

- `make.sh check test-blender blender-it audit` (the coordinator's gate). `vendor-check` is run below.
- Pixel Size mode has no golden (the card's golden is non-pixel). Its doctest compares with the vendored function only.
