# V1X-EXACT-05: the smallpaint camera as a camera-data option (G4)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 3 hours, about 200 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
`camera.painterly.smallpaint_camera` makes the render use `set_camera_smallpaint(width, height)`.

## Create / Modify
- Modify: `properties.py` (`PainterlyCameraSettings`, HAND_WRITTEN, `Camera.painterly`, `smallpaint_camera` Bool default False),
  `ui.py` (`DATA_PT_painterly_camera`, `bl_context = "data"`, cameras only; a label "Ignores lens, shift, clip and the object's transform"),
  `sync/camera.py` (`sync_camera`, :119-167), `session.py` (nothing unless the square check lives there), `tests/blender/test_sync_camera.py`,
  `tests/blender/test_ui_surface.py`, `tests/blender/test_properties.py`.

## Steps
1. In `sync_camera`, before the matrices are built, when `camera_object.data.painterly.smallpaint_camera`: require
   `width == height` (raise ValueError "Painterly: the smallpaint camera needs a square image, but the render is WxH px"; use the
   text of `session.py:259-268` adapted); call `set_camera_smallpaint(width, height)`; skip the rest; still call `_sync_spiral_object`.
   If the camera's `matrix_world` translation is not 0, report through a returned warning list or `warnings.warn` as the file does elsewhere (quote that mechanism first).
2. Tests: with the flag, `set_camera_smallpaint` is called with (400, 400) and not `set_camera_perspective`; non-square raises; the
   flag off keeps every existing camera test bit-identical; the core camera's rays for pixel (0, 0) equal those of `reference.build_smallpaint_scene` (compare through the core's primary-ray hook used in `test_sync_camera.py`, or render 8x8 at 2 passes both ways and compare the sum buffers).
3. Mutants: flag ignored; clip passed; non-square allowed; flag leaks to the viewport camera.
4. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance
All exit 0, goldens unchanged, mutants fail, gate green.

## Prerequisites
`steward: SPEC §7`. Commit: `V1X-EXACT-05: smallpaint camera option (SPEC §7)`.
