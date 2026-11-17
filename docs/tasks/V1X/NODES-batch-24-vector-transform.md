# V1X-NODES batch 24: Vector Transform

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 2 hours, about 200 lines; step 0 needs Opus.

## Scope

`ShaderNodeVectorTransform`, Cycles `VectorTransformNode` (`vector_transform`, `scene/shader_nodes.cpp:7160-7210`).

## Step 0: the refusal example (Opus rules first)

`NODE_VECTOR_TRANSFORM` is in `svm_nodes.toml`'s `unsupported` (`:187`) and is the refusal example of three committed
doctests (`src/test/test_cycles_svm_unsupported.cpp:115`, `:241`; `src/test/test_cycles_shader_manager.cpp:664`; batch 17's
card records this). Giving it a case breaks them. **Proposed ruling**: the three tests refuse `NODE_AOV_START` instead.
It stays in `unsupported` for good (`svm_nodes.toml:190`: no node registers it, and card 22 drops AOV Output). The worker starts only
when the ruling is in this file or in `docs/decisions/`.

## What Cycles does

- Blender to Cycles: `blender/shader.cpp:555-562`: `transform_type` (Point, Vector, Normal), `convert_from` and
  `convert_to` (World, Object, Camera). Inputs `Vector` (the default is the position for Point, a direction for the other two), output
  `Vector`.
- `NODE_VECTOR_TRANSFORM` (`kernel/svm/vector_transform.h`, not yet vendored) uses `object_*_transform` and the camera's
  `worldtocamera` and `cameratoworld` (`kernel_data.cam`), and `sd->object` for object space.
- The four class fragments are already vendored (`VENDORED.toml`: 4 entries).

## Steps

1. Preconditions, plus: the shim sets `kernel_data.cam.worldtocamera/cameratoworld` (the Camera Data node and R8 read the camera;
   quote the writer) and `object_inverse_dir_transform` has objects' transforms for baked single-user meshes (R9's meshbake:
   an object whose transform is baked has `SD_OBJECT_TRANSFORM_APPLIED`, so Object space equals World; check the shim
   sets the flag).
2. Vendor `tools/vendor_sync.py add kernel/svm/vector_transform.h`, `add-fragment kernel/svm/svm.h svm_case NODE_VECTOR_TRANSFORM`; take the node out of
   `unsupported`; regenerate the switch; move the three refusal tests as step 0 rules.
3. Row: inputs `Vector`, output `Vector`, getter for the three enums (the bpy identifiers `POINT`, `VECTOR`, `NORMAL`;
   `WORLD`, `OBJECT`, `CAMERA`).

## Tests, goldens, mutations

- Export: the row; every type and every from/to pair exports.
- Doctest `test_cycles_svm_batch_24.cpp`: all nine type and space combinations against the vendored function on a fixed
  hit with a non-identity object and camera.
- Goldens: Point world to object of a Generated-driven normal, Vector camera to world of the default `Vector`, Normal
  object to camera of the shading normal, through a Color Ramp or Separate XYZ for non-degeneracy; object and camera
  rotated so each space differs. The camera's z convention (M8-FIX-CAMZ) is the likely gap: record it.
- Mutations: swap `convert_from` and `convert_to`; map NORMAL to VECTOR; drop the object transform; each fails a test.
