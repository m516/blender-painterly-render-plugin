# V1X-VECCURVES: the Vector Curves row (NODES batch 21, deviation 1)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 2 hours, about 150 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/tasks/V1X/NODES-batch-21.md` ("Results",
deviation 1); `docs/proposals/binding-revision-1.md` (the `VECTOR_ARRAY` comment).

## Goal

`VectorCurvesNode` declares `curves` as `SOCKET_VECTOR_ARRAY` (`VectorCurvesNode.inc:5`), which the binding refused. The
steward commit's pyi comment names it as a third array parameter type. After this card the binding accepts it exactly as it
accepts `COLOR_ARRAY` (both are `array<packed_float3>`) and `ShaderNodeVectorCurve` has its row.

## Read first

- `src/blender/python.cpp:821-857` (`set_array_parameter_from_python`, the FLOAT_ARRAY and COLOR_ARRAY cases),
  `src/blender/_painterly.pyi` (the array-parameter comment after the steward commit), `graph/node_type.h` (the type
  enum), `src/blender/addon/sync/shader/node_table.py` (the `ShaderNodeRGBCurve` row and getter: the model),
  Cycles `blender/shader.cpp:383-395` and `blender/util.h:192-281` (`curvemapping_color_to_array` with
  `rgb_curve = false`: three curves, no combined curve), `tests/blender/test_sync_shader_batch_21.py`,
  `tests/blender_it/golden_batch_21_scenes.py`.

## Create / Modify

- Modify: `src/blender/python.cpp` (treat VECTOR_ARRAY as COLOR_ARRAY; the error text names both), `src/blender/addon/sync/shader/node_table.py`
  (`ShaderNodeVectorCurve` -> `vector_curves`, inputs `Fac`, `Vector`, output `Vector`, a getter sampling curves 0-2 at 257
  positions over each curve's range with `min_x` and `max_x` of curves 0-2), `tests/blender/test_sync_shader_node_table.py`
  (guard sets), `tests/blender/test_sync_shader_batch_21.py`, `tests/blender_it/golden_batch_21_scenes.py` and
  `test_golden_batch_21.py` (a `vector_curves` scene; `PASSING_SCENES` if it meets the band), `src/test/test_shader_api.cpp`
  (binding test for the type).
- Do not touch: `_painterly.pyi`, `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): the `RGBCurvesNode` getter; `VectorCurvesNode.inc` lines 1-12; the vendored
   `VectorCurvesNode` fragments (batch 21 vendored them: `grep -c VectorCurvesNode third_party/cycles/VENDORED.toml`).
2. Binding: accept a sequence of 3-sequences for `VECTOR_ARRAY`; keep the error behaviour of COLOR_ARRAY (`TypeError` for a
   wrong value type, `ValueError` naming the node and parameter). A C++ test in `test_shader_api.cpp`.
3. Row and getter. The sampling must be Cycles' (`curvemapping_color_to_array`, the same function the RGB Curves getter
   ports, with the combined curve skipped); a unit test pins the sample count (257) and the first and last samples.
4. Golden scene: Vector Curves on B9's UV or Generated vector (batch 21's harness), curves with a non-linear, non-monotone
   shape; bounds derived in the module. A scene that misses the band goes in a Golden gaps table.
5. Mutations (scratch copies; each fails): the combined curve included; `min_x` taken from curve 0 only; 256 samples;
   VECTOR_ARRAY rejected.
6. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance

1. All targets exit 0. 2. Tests pass and mutants fail. 3. Gate green for the committed HEAD.

## Prerequisites

`steward: binding` (the pyi comment; the test_api_contract run is unaffected, but the comment is the contract's record).

## Commit

`V1X-VECCURVES: the Vector Curves row and VECTOR_ARRAY parameters (NODES batch 21)`.
