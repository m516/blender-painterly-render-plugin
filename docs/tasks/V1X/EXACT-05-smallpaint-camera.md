# V1X-EXACT-05: the smallpaint camera, following the camera object (G4)

Planned 2026-11-17 by Sonnet; revised by Opus after Micah's decision the same day ("Follow the camera object"). For a Haiku
worker. Estimate: 4 hours, about 300 lines. Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source:
`docs/proposals/exact-reference-in-blender.md`, and the steward commit that carries this card (SPEC §1, §7, §8, §9;
CONTRACT declarations in `src/blender/_painterly.pyi` and `src/painterly/kernel/types.h`, already edited by Opus: do not edit
them again).

## Goal
`camera.painterly.smallpaint_camera` makes the render use smallpaint's camera (camcr(), SPEC §7) whose rays follow the camera
object: `d = R_cam→world · M_s→cam · d_s` from the camera's world position. Without the matrix (the built-in reference scene)
every bit stays as it is today.

## Contract (already declared by Opus)
- `_painterly.pyi`: `set_camera_smallpaint(width, height, camera_to_world=None)`; `None` = today's behaviour.
- `types.h`: `KernelPainterlyCamera::smallpaint_follows_object` (0 = today, 1 = follow the object).

## Create / Modify
- `src/blender/python.cpp`: the optional `camera_to_world` argument ((3, 4) or (4, 4) row-major float64, as
  `set_camera_perspective` takes it; ValueError on another shape or a non-square image).
- `src/painterly/scene/camera.{h,cpp}`, `src/painterly/scene/scene.cpp` (device_update): store the matrix; with it set
  `smallpaint_follows_object = 1` and `camera_to_world` = the given matrix; without it keep today's M_s→cam^T with zero
  translation and `smallpaint_follows_object = 0`.
- `src/painterly/kernel/camera/camera.h` (`painterly_camera_smallpaint_ray`): keep camcr() expression for expression and the
  normalisation exactly as today; only when `smallpaint_follows_object` is 1, map the normalised direction by M_s→cam (SPEC §1:
  `(x_s, y_s, z_s) → (y_s, −x_s, z_s)`, written as that permutation, not as a matrix product) and then by the 3×3 rotation of
  `camera_to_world`, and set the origin to its translation. Also map the ray differentials the same way if the function sets
  them.
- `src/blender/addon/properties.py` (`PainterlyCameraSettings`, `Camera.painterly`, `smallpaint_camera` Bool default False),
  `src/blender/addon/ui.py` (`DATA_PT_painterly_camera`, `bl_context = "data"`, cameras only; label "Ignores lens, sensor,
  shift and clip; needs a square image"), `src/blender/addon/sync/camera.py` (`sync_camera`): when the flag is on, require
  `width == height` (the error text of `session.py:259-268`, adapted), pass `camera_object.matrix_world` as `camera_to_world`
  (the translation through `decimal_vector`, the rotation as stored), skip the perspective setup, still call
  `_sync_spiral_object`.
- The preset `src/blender/addon/presets/painterly/render/Smallpaint_Reference.py`: `spiral_frame` = `camera` (SPEC §8 now
  says camera: with an unrotated camera it gives F = M_s→cam, the oracle's F = I in camera-aligned axes).
- `docs/install.md`: one line under the preset: the camera object at the origin, unrotated, Smallpaint camera on.
- Tests: `src/test/test_camera_smallpaint.cpp` (or the existing camera doctest file), `tests/blender/test_sync_camera.py`,
  `tests/blender/test_ui_surface.py`, `tests/blender/test_properties.py`.

## Steps and tests
1. Doctest: without a matrix the rays of an 8×8 smallpaint camera are bit-identical to today's (record them first from the
   unmodified build); with the identity matrix every ray direction equals today's direction permuted `(y, −x, z)` bit for bit and
   the origin is (0, 0, 0); with a translation T and a 90° rotation about Z the directions are the rotated permuted ones within
   the float64 round-off of one 3×3 product (derive the bound in a comment) and the origin is T.
2. Python: with the flag, `set_camera_smallpaint(400, 400, matrix)` is called and `set_camera_perspective` is not; a non-square
   image raises; with the flag off every existing camera test is bit-identical; the viewport camera ignores the flag.
3. The built-in reference scene stays bit-identical to the oracle: `tests/blender_it/test_extension_it.py` passes unchanged.
4. Mutants (scratch copies; restore with a fresh mtime): the permutation written as `(−y, x, z)`; the rotation applied before
   the permutation; the flag ignored; a non-square image allowed. Each must fail a test.
5. `bash .tmp/haiku/make.sh check test-blender vendor-check audit blender-it`.

## Acceptance
All exit 0, goldens unchanged, mutants fail.

## Prerequisites
Opus's steward commit (CONTRACT + SPEC §7) — done in the commit that carries this card. Commit:
`V1X-EXACT-05: the smallpaint camera follows the camera object (SPEC §7)`.
