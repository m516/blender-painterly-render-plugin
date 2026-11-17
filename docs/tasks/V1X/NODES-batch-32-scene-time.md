# V1X-NODES batch 32: Scene Time

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 2 hours, about 150 lines; prerequisite: a binding revision.

## Scope

`GeometryNodeInputSceneTime` (`SceneTimeNode`, `scene/shader_nodes.cpp:8396-8425`), outputs `Seconds` and `Frame`.

## What Cycles does

- `blender/shader.cpp:1192-1194`: no parameter. The node's `poll` refuses shader trees, but `nodes.new` creates it, and
  Cycles' sync handles it.
- `svm_node_scene_time` (`kernel/svm/scene_time.h:14-26`) stores `kernel_data.scene_time.time` and `.frame`
  (`struct KernelSceneTime`, `kernel/types.h:1362-1365`), which `scene/scene_attributes.cpp:28-29` writes from the scene's
  current time each update. `BlenderSync::sync_scene_attributes` (`blender/sync.cpp:595-604`) sets `frame = BKE_scene_frame_get(scene)` (the subframe-aware frame) and `time = FRA2TIME(frame)`, which is `frame / fps` (fps and `fps_base`: the worker quotes `FRA2TIME`'s definition).

## Prerequisite: steward binding

Painterly's scene has no time. The contract needs a way to pass it: **proposed amendment**
(`docs/proposals/binding-revision-scene-time.md`): `Scene.set_time(seconds: float, frame: float)`; the shim writes
`kernel_data.scene_time`. Same file as the IES proposal if both land together.

## Steps (after the steward step)

1. Vendor `kernel/svm/scene_time.h`, `NODE_SCENE_TIME`, the `node_define`, ctor, `compile`.
2. Row `GeometryNodeInputSceneTime`, no input, outputs `Seconds`, `Frame` (the idname is not a `ShaderNode`; the
   guard test's "every key is a bpy ShaderNode class" check gets this one exception, named).
3. The add-on calls `set_time` with `scene.frame_current + scene.frame_subframe` and that frame divided by `fps / fps_base` (Cycles' `sync.cpp:595-604` rule) on every sync and on a frame change in the viewport.

## Tests, goldens, mutations

- Export: the row; `set_time` called with the frame's values.
- Doctest: both outputs from a set `kernel_data.scene_time`.
- Goldens: `scene_time_frame` at frame 24 (fps 24, so Seconds = 1.0 and Frame = 24) through a Math divide and
  a ramp of Generated for non-degeneracy; exact values, so under the band.
- Mutations: swap Seconds and Frame; pass `frame` as seconds; skip the fps divide.

## Results (2026-11-17)

Prerequisite. The binding proposal is `docs/proposals/binding-revision-3-scene-time.md` (the card's
`binding-revision-scene-time.md` name is stale). Opus accepted it and applied its diff to
`src/blender/_painterly.pyi` as steward binding revision 3: `Scene.set_time(seconds: float, frame: float) -> None`,
nothing else in that file. The core stores the pair (`PainterlyScene::set_time`, `scene.cpp`), clears it to 0 in
`clear()`, refuses a non-finite value with `std::invalid_argument` (a ValueError), and writes it into
`kernel_data.scene_time` in `device_update` (`device_scene.cpp`, next to `bvh_layout`). Painterly has no
modified-flag: `Session.start` runs a full device update (`session.cpp:58`), so every update writes the pair and a
change reaches the next render. The viewport restarts on a time change.

Seconds. `sync.scene_time` (`src/blender/addon/sync/__init__.py`) computes `frame = frame_current + frame_subframe`
and `seconds = (fps_base * frame) / fps`, Blender's FRA2TIME in its operand order. The macro is in Blender's
source, which `.cache/vendor` does not carry; the definition is the proposal's, which the card cites.

Vendoring (through `tools/vendor_sync.py` only): `kernel/svm/scene_time.h`; the svm_case `NODE_SCENE_TIME`
(`svm.h:614-616`); `SceneTimeNode`'s node_define, constructor, and SVM and OSL compile members. `src/cycles/svm_nodes.toml`
gets the header and the case.

Row. `GeometryNodeInputSceneTime` -> `scene_time`, no input, outputs `Seconds`, `Frame`. It is not a ShaderNode
subclass, so the guard test's "every key is a ShaderNode" check names it as the one exception
(`test_the_dropped_tables_are_disjoint_from_the_rows_and_name_bpy_shader_nodes` covers only the dropped tables, which
do not hold it).

Goldens (Blender 5.2.2, band 2^-30 = 9.313225746154785e-10, measured 2026-11-17). `scene_time_frame`: frame 24 at
24 fps, Combine Color of (Generated X times Frame/48), (Frame/48 = 0.5) and (Seconds times 0.25). Cycles radiance
max 0.5, 124 distinct values. max |P - C| = 0.0. Meets the band: no golden gap.

Mutations (scratch edits, restored and touched; each named with the test that fails):

| mutant | file | failing test(s) |
|---|---|---|
| P1 outputs in the row swapped | node_table.py | row vendored-definition test (1) |
| P2 frame passed as seconds | sync/__init__.py | scene_time tests and export (5); golden max \|P-C\| 0.0225 (G-run) |
| P3 fps divide skipped | sync/__init__.py | scene_time tests (5); golden max \|P-C\| 0.0225 |
| P4 subframe dropped | sync/__init__.py | subframe scene_time case (1) |
| P5 viewport frame change does not restart | viewport.py | test_a_frame_change_sets_the_time_and_restarts (1) |
| P6 content sync does not set the time | sync/__init__.py | test_every_content_sync_sets_the_scene_time (1) |
| P7 socket Seconds renamed Second | node_table.py | row and socket tests (2) |
| C1 device write of time and frame swapped | device_scene.cpp | set_time device update doctest (2 cases); golden 0.0225 |
| C2 frame not stored | scene.cpp | set_time doctest (1 case, 4 assertions) |
| C3 clear keeps the time | scene.cpp | set_time doctest (the clear check) |
| C4 finite check removed | scene.cpp | refusal doctest (6 assertions) |
| C5 vendored Scene Time outputs swapped (svm evaluator) | third_party/cycles/kernel/svm/scene_time.h | svm doctests (2) |

No mutant survived. The vendored header was restored byte for byte and rebuilt.
