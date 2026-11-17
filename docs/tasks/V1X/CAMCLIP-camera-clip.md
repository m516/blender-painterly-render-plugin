# V1X-CAMCLIP: the camera clip, for F12 and the viewport (R8)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 4 hours, about 280 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R8;
`docs/tasks/V1X/NODES-batch-21.md` ("Golden gaps": Light Falloff); `docs/tasks/V1X/VIEWPORT-interactive-viewport.md`
("Proposed steward changes" 4).

## Goal

Camera rays start on the near plane as in Cycles, and end at the far clip (SPEC §7 proposed S7-1). The camera takes
`clip=(clip_start, clip_end)`. This closes the Light Falloff golden gap (Painterly measured `ray_length` from the camera,
Cycles from the near plane: 5.5 against 5.4 on the B9 scene) and replaces the viewport's orthographic origin shift. A
camera built without `clip` clips nothing, so existing core tests do not move.

## Read first

- SPEC §7 and the proposed clip paragraph (S7-1).
- Cycles: `kernel/camera/camera.h:160-170` (perspective), `:204-207` and `:234` (orthographic), `scene/camera.cpp:136-137`,
  `:254-257`, `:495-496` (`nearclip`, `cliplength`).
- `src/painterly/kernel/camera/camera.h` (`painterly_camera_generate_ray`), `src/painterly/kernel/types.h:118-132`
  (`KernelPainterlyCamera`), `src/painterly/scene/camera.{h,cpp}`, `src/painterly/kernel/bvh/bvh.h`
  (`painterly_scene_intersect`), `src/painterly/bvh/embree.h:79-90` (`tfar`), `src/blender/addon/sync/camera.py`,
  `src/blender/addon/sync/camera_math.py` (`view_camera`), `src/blender/addon/viewport.py`.

## Create / Modify

- Modify: `src/painterly/kernel/types.h` (CONTRACT: `KernelPainterlyCamera` gains `double clip_start, clip_end;` only),
  `src/painterly/kernel/camera/camera.h`, `src/painterly/kernel/bvh/bvh.h` and the call sites of
  `painterly_scene_intersect` if a ray limit must be passed (give it a defaulted `t_max` parameter so other callers do
  not change), `src/painterly/kernel/integrator/path.h` (the camera ray's first intersection passes `t_max`),
  `src/painterly/kernel/film/data_passes.h` (the unjittered primary ray), `src/painterly/scene/camera.{h,cpp}`,
  `src/painterly/scene/scene.{h,cpp}`, `src/blender/python.cpp` (implement the `clip` argument and its validation),
  `src/blender/addon/sync/camera.py`, `src/blender/addon/viewport.py` / `sync/camera_math.py` (drop the orthographic
  origin shift, pass the clip), `src/test/test_camera.cpp`, `src/test/test_camera_cycles.cpp`, `src/test/test_scene.cpp`,
  `tests/blender/test_sync_camera.py`, `tests/blender/test_viewport.py`, `tests/core/test_camera_math.py`,
  `tests/blender_it/golden_batch_21_scenes.py` and `test_golden_batch_21.py` (add the two Light Falloff scenes to
  `PASSING_SCENES` if they meet the band).
- Do not touch: `_painterly.pyi`, `third_party/`, the oracle, `docs/spec.md`.

## Steps

1. Preconditions (quote): the camera sync's current `set_camera_*` calls; the viewport's origin-shift code
   (`VIEWPORT-interactive-viewport.md`, "Camera from the viewport"); `painterly_scene_intersect`'s signature and what
   `tfar` it passes to Embree.
2. Kernel. Perspective: in `painterly_camera_generate_ray`, with `z_inv = 1 / abs(normalize(point_cam).z)` (Painterly's
   camera looks down -Z, Cycles' down +Z: the magnitude is what matters), `o += clip_start * z_inv * d`. Orthographic:
   `origin_cam.z = -clip_start`. The smallpaint camera is unchanged. Store `t_max = (clip_end - clip_start) * z_inv`
   (orthographic: `clip_end - clip_start`) for the first intersection only; later bounces use no limit. When
   `clip_start = 0` and `clip_end = 1e30` the arithmetic must reproduce today's bits: `o + 0 * d` is exact; check
   `-0.0` does not leak into `o` (use `o + (clip_start * z_inv) * d` only when `clip_start > 0`).
3. Binding: validate `0 <= clip_start < clip_end` (ValueError otherwise), default `(0.0, 1e30)`; convert in
   `PainterlyScene::device_update` to the two kernel fields.
4. Sync. Scene camera (F12): pass `clip=(camera.clip_start, camera.clip_end)`. Viewport: a perspective view and an
   orthographic view in camera view pass `clip=(clip_start, clip_end)` (the camera's in camera view, `space_data.clip_start`
   and `clip_end` otherwise; Cycles reads them in `blender/camera.cpp:920-1000`), and the orthographic origin shift of the
   viewport card ("Camera from the viewport") goes away for the camera-view case, where the near plane is `clip_start`. An
   orthographic view that is not a camera view has Blender's symmetric clip `[-clip_end/2, clip_end/2]` (a negative near
   plane, which the binding rejects): keep the existing origin shift there and pass `clip=(0.0, clip_end)`. Update
   `tests/blender/test_viewport.py` to pin each case.
5. Doctests: a perspective ray with `clip_start = 0.1` starts at `0.1 * z_inv` along the unclipped ray (exact); an
   off-axis pixel's `z_inv > 1`; orthographic origin at `-clip_start`; a plane at depth 5.5 gives `isect.t = 5.4` with the
   clip and 5.5 without; a hit beyond `clip_end` is a miss; default clip is bit-identical to `main` (stored table).
6. Goldens: Light Falloff Linear and Constant/Smooth (batch 21 gaps) must now meet the band. Any scene that still misses
   goes in a Golden gaps table with its numbers.
7. Mutations (scratch copies; each fails): `z_inv` omitted; clip applied to bounce rays; `t_max` not applied;
   orthographic origin on the wrong side; start and end swapped.
8. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance

1. All targets exit 0; oracle, T5.4 and all goldens unchanged (the reference scene uses the smallpaint camera).
2. The Light Falloff scenes meet the band, or are in the Golden gaps table with a cause.
3. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §7`; `steward: binding` (the `clip` argument).

## Commit

`V1X-CAMCLIP: the camera clip for F12 and the viewport (SPEC §7, R8)`, with the Light Falloff numbers.
