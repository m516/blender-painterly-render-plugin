# Binding revision 3: the scene's current time, for Scene Time (for Opus's steward commit)

Drafted 2026-11-17 by Haiku for card 32 (`docs/tasks/V1X/NODES-batch-32-scene-time.md`). `src/blender/_painterly.pyi`
is a CONTRACT file and is **not edited here**. The diff below applies to this branch's `_painterly.pyi` (the file with
binding revisions 1 and 2 applied, or the unedited file at base `f120c34`: the hunk is at the top of `class Scene`
and does not touch either revision) with `git apply`. `ruff check` and `ruff format --check` pass on the result at the
repository's settings (`pyproject.toml`). Steward step name: `steward: binding-3`.

## Why

Painterly's scene has no time. `_painterly.pyi` has no time or frame name at this base (the only "time" in the file is a
`wait` timeout), so a material whose Scene Time node reads a frame has nothing to read. Cycles keeps the scene's time in
`KernelSceneTime` (`kernel/types.h:1362-1365`, two floats, `time` and `frame`). `SceneAttributes::device_update` writes
them into `kernel_data.scene_time` (`scene/scene_attributes.cpp:28-29`), and `BlenderSync::sync_scene_attributes`
fills them from the scene on every sync (`blender/sync.cpp:598-604`): `frame = BKE_scene_frame_get(scene)` (the
subframe-aware frame) and `time = FRA2TIME(frame)`. The kernel reads them in `svm_node_scene_time`
(`kernel/svm/scene_time.h:14-26`). Painterly's kernel data already carries the `scene_time` member (the layout probe
`src/test/cycles_kernel_layout_probe.h:32`, `:127`), so the core needs only a setter.

## What the diff does

`Scene` gains one method, `set_time(seconds, frame)`, after `clear`. It takes no default, so no default check in
`tests/core/test_api_contract.py` is affected, and it returns `None`.

| Item | Value |
|---|---|
| Signature | `set_time(self, seconds: float, frame: float) -> None` |
| Meaning of `frame` | the subframe-aware frame (`frame_current + subframe`, as `BKE_scene_frame_get` returns) |
| Meaning of `seconds` | `frame / (fps / fps_base)`, computed by the add-on (`FRA2TIME`; see "Open question" 1) |
| Writes | `kernel_data.scene_time.time = seconds`, `.frame = frame` (the core's `PainterlyScene` state, uploaded at the device update) |
| Errors | a non-finite value is a `ValueError`; a wrong type is a `TypeError` (nanobind's own float conversion) |
| Cycles source | `blender/sync.cpp:598-604`, `scene/scene_attributes.cpp:28-29`, `kernel/types.h:1362-1365` |

## The python.cpp stub (the steward commit must carry it)

`tests/core/test_api_contract.py` compares every pyi name and parameter with what nanobind reports
(`test_every_public_name_and_parameter_matches_the_pyi`). With no defaults, the stub needs only the names in order:

- in `src/blender/python.cpp`, after `.def("clear", ...)` on `nb::class_<PainterlyScene>(m, "Scene")` (`:1433`), add
  `.def("set_time", [](PainterlyScene &self, double seconds, double frame) { ... }, nb::arg("seconds"), nb::arg("frame"))`;
- the lambda accepts and ignores its values until the card NODES-batch-32 lands (or it stores them, which is the card's
  work). It must not change what a scene does without a `set_time` call.

No other binding changes. Nothing else enumerates `Scene` methods.

## Choices for Opus

1. **Explicit values, not a read from the scene.** The core cannot read Blender's `Scene`; the add-on has to pass
   the frame and the seconds, as it passes every other scene value. This keeps the fps arithmetic on the add-on side
   where Blender's `fps` and `fps_base` live.
2. **Both values in one call.** Cycles always writes the pair (`sync_scene_attributes` sets both), and the kernel
   reads them together. Two setters would let a half-updated pair be rendered.
3. **`clear()` resets both to 0.0.** Cycles' `SceneAttributes` starts at zero. The viewport clears and rebuilds the
   scene and calls `set_time` again, so the reset is not observable there.
4. **A non-finite value is an error.** A NaN frame would make the Scene Time output NaN in every sample; refusing it at the
   boundary keeps the error where it is made.
5. **Per-frame updates reuse the scene.** A frame change in the viewport calls `set_time` on the live scene; the
   device update picks up the new values without a rebuild. The implementation card must make a time change mark
   the scene modified, so that `SceneAttributes`-style device update runs again.

## Open question for Opus

1. **`FRA2TIME`'s definition.** The vendored Cycles tree (`.cache/vendor/blender-v5.2.2/intern/cycles`) calls
   `FRA2TIME(frame)` at `blender/sync.cpp:601` but does not define it: the macro is in Blender's own source, which is
   not in `.cache`. The card's rule (`seconds = frame / (fps / fps_base)`) is taken from the card, not checked against
   the macro. The implementation card should quote the definition from `source/blender` before the add-on relies on it.

## Cards that depend on this commit

`docs/tasks/V1X/NODES-batch-32-scene-time.md` (Scene Time, the node and its goldens, and the add-on call on every sync and
on a viewport frame change). Card 33 and the other cards do not depend on it.

## The diff

```diff
--- a/src/blender/_painterly.pyi
+++ b/src/blender/_painterly.pyi
@@ -69,6 +69,12 @@
 class Scene:
     def __init__(self) -> None: ...
     def clear(self) -> None: ...
+    # The scene's current time, for Scene Time (SPEC node batch 32). `frame` is the subframe-aware
+    # frame; `seconds` is frame / (fps / fps_base). Cycles writes both into kernel_data.scene_time
+    # (blender/sync.cpp:598-604, scene/scene_attributes.cpp:28-29, kernel/types.h:1362-1365).
+    # Non-finite values are a ValueError. clear() resets both to 0.0. The values take effect at
+    # the next device update.
+    def set_time(self, seconds: float, frame: float) -> None: ...
 
     # --- materials: lobe mixtures (SPEC §6), and SVM node graphs. ---
     def add_material(
```
