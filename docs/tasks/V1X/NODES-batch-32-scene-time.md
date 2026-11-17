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
