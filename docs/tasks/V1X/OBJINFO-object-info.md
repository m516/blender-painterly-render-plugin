# V1X-OBJINFO: Object Info's Color, Alpha, Object Index, Material Index and Random (R10)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 3 hours, about 250 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R10;
`docs/tasks/V1X/NODES-batch-18.md` ("Open for Opus" 4); `docs/proposals/binding-revision-1.md`.

## Goal

Object Info reads `KernelObject.color/alpha/pass_id/random_number` and `KernelShader.pass_id`, all zero today. The binding
revision gives `add_object(color, alpha, pass_index, random_id)` and `add_shader(pass_index)`. After this card the core
stores them where the SVM reads them, the sync passes Blender's values, and Object Info's five outputs leave
`UNPROVIDED_OUTPUTS`.

## Read first

- Cycles: `scene/object.cpp:82-85` (sockets), `:620-650` (the device update: `color`, `alpha`, `pass_id`,
  `random_number = random_id * (1/2^32)`: quote the exact lines), `scene/shader.cpp:79` and the shader device update
  (`pass_id`), `kernel/svm/geometry.h:99-185` (`svm_node_object_info`), `blender/object.cpp:300-340` (how the sync fills
  `color`, `alpha`, `pass_id`, `random_id`: `Object.color`, its alpha, `Object.pass_index`, `hash_uint2(hash_string(name), ...)`),
  `blender/shader.cpp:1690-1695` (`Material.pass_index`).
- `src/painterly/scene/device_scene.cpp:340-352` (the `cycles_object{}` and `tfm`/`itfm`), `src/painterly/scene/object.h`,
  `src/blender/python.cpp:1478-1486`, `src/blender/addon/sync/geometry.py` (where objects are added),
  `src/blender/addon/sync/material.py` / `sync/__init__.py` (where shaders are added), `src/blender/addon/sync/shader/node_table.py`
  (`UNPROVIDED_OUTPUTS`, the `ShaderNodeObjectInfo` entries), `tests/blender_it/golden_batch_18_scenes.py`.

## Create / Modify

- Modify: `src/painterly/scene/object.h`, `src/painterly/scene/scene.{h,cpp}`, `src/painterly/scene/device_scene.cpp`,
  `src/painterly/scene/svm/shader_manager.h` (the shader's `pass_id`), `src/blender/python.cpp`,
  `src/blender/addon/sync/geometry.py`, `src/blender/addon/sync/material.py` (and wherever `add_shader` is called),
  `src/blender/addon/sync/shader/node_table.py` (remove the five `ShaderNodeObjectInfo` entries from `UNPROVIDED_OUTPUTS`;
  the row's output list gains `Color`, `Alpha`, `Object Index`, `Material Index`, `Random`),
  `tests/blender/test_sync_shader_batch_18.py`, `tests/blender/test_sync_geometry.py`, `tests/blender_it/golden_batch_18_scenes.py`,
  `tests/blender_it/test_golden_batch_18.py`, `src/test/test_scene.cpp`, `src/test/test_cycles_svm_batch_18.cpp`.
- Do not touch: `_painterly.pyi`, `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): `cycles_object{}` as initialised; the five `UNPROVIDED_OUTPUTS` lines; the object device
   update lines in `object.cpp` that fill `color`, `alpha`, `pass_id` and `random_number`.
2. Core: store the four per-object values and the shader's `pass_index`; write them into `KernelObject`
   (`color`, `alpha`, `pass_id`, `random_number`) and `KernelShader.pass_id` at device update exactly as Cycles does (the
   `random_number` is `random_id * (1.0f / 4294967296.0f)` in Cycles' float arithmetic: quote it). Defaults reproduce the
   zero initialisation, so every existing render is bit-identical. Validation per the pyi comments (`ValueError` for a
   negative `random_id`; a colour must be 3 reals).
3. Sync: per object, `color = Object.color[:3]`, `alpha = Object.color[3]`, `pass_index = Object.pass_index`, and
   `random_id` as Cycles' sync computes it (`blender/object.cpp`: a hash of the object's name and the dupli seed; port the
   hash with `util/hash.h`'s `hash_string` and `hash_uint2`, quoting both, or reuse the vendored C++ through the binding
   if a helper exists; say which). Per material shader: `pass_index = Material.pass_index`. The object-id and material
   maps of V1X-PASSES (`SyncStats`) are unchanged.
4. Doctests: Object Info's five outputs read back what `add_object` and `add_shader` stored, exactly (build the graphs with
   `test_cycles_svm_batch_18.cpp`'s runner); defaults give 0; two objects with different values read their own.
5. Python tests: the sync passes Blender's values (a cube with `color = (0.2, 0.4, 0.6, 0.5)`, `pass_index = 3`; a
   material with `pass_index = 7`); the five outputs are no longer in the warning list; `random_id` equals the hash for a
   known object name (compute the expected value in the test from the ported hash, quote the vector).
6. Goldens (batch 18's harness, B9's plane): `object_info_color` (Color into Emission), `object_info_alpha`,
   `object_info_index` (Object Index scaled by a Math node), `object_info_material_index`, `object_info_random` (Random
   scaled); the object's values chosen dyadic so the band is reachable; each bound derived in the module. A scene that
   misses goes in a Golden gaps table with its numbers.
7. Mutations (scratch copies; each fails): `alpha` taken from `color[2]`; `pass_index` stored in `random_id`; shader
   pass index not written; `random_number` not scaled; the five entries left in `UNPROVIDED_OUTPUTS`.
8. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance

1. All targets exit 0; oracle, T5.4, earlier goldens unchanged. 2. Doctests, Python tests, goldens pass; mutants fail.
3. Gate green for the committed HEAD.

## Prerequisites

`steward: binding`. Independent of V1X-MESHATTR.

## Commit

`V1X-OBJINFO: Object Info's Color, Alpha, Object Index, Material Index and Random (R10)`.
