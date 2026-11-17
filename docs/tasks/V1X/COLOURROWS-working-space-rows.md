# V1X-COLOURROWS: the working space's colour rows from OCIO (R6)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 4 hours, about 300 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R6;
`docs/tasks/V1X/COLOUR-working-space-and-image-spaces.md` ("Cycles' colour rows depend on the working space");
`docs/proposals/binding-revision-1.md` (`Scene.set_colour_rows`).

## Goal

Cycles computes `xyz_to_*`, `rec709_to_*`, `rgb_to_y`, `white_xyz` and the thin-film table from the scene-linear working
space's OCIO config (`scene/shader.cpp:995-1023`). The shim hard-codes Linear Rec.709, so every node that uses `rgb_to_y`,
`xyz_to_*` or `rec709_to_*` (colour-to-float links, RGB to BW, Blackbody, Wavelength, thin film, Principled's Blackbody
emission) misses Cycles: by 7e-6 under Rec.709 and 6e-3 under Rec.2020 and ACEScg, measured in the COLOUR card. After this
card the add-on computes the two matrices with Cycles' derivation from `PyOpenColorIO.GetCurrentConfig()` and passes
them in, and the shim derives the rest with Cycles' own `init_xyz_transforms`.

## Read first

- Cycles: `scene/shader.cpp:995-1023` (`init_xyz_transforms`), `util/colorspace.cpp:687-703` (`get_xyz_to_rec709`),
  `:737-793` (`get_xyz_to_scene_linear_rgb`: `aces_interchange` rows, transposed inverse, times the inverse of the fixed
  AP0-to-XYZ-D65 matrix), `kernel/util/colorspace.h:34-37`.
- `src/cycles/shim/scene/shader.cpp:53-85` (the shim's constructor), `src/cycles/shim/scene/shader.h`,
  `src/painterly/scene/svm/shader_manager.h`, `src/painterly/scene/scene.{h,cpp}`, `src/blender/python.cpp` (the
  `set_colour_rows` stub of the steward commit), `src/blender/addon/sync/image.py` (`colour_config()`, already uses
  `GetCurrentConfig()`), `src/blender/addon/sync/__init__.py`.
- `tests/blender_it/golden_batch_17_scenes.py` and `test_golden_batch_17.py` (Blackbody, Wavelength, RGB to BW),
  `tests/blender_it/golden_colour_scenes.py` (the working-space switching helpers).

## Create / Modify

- Modify: `src/cycles/shim/scene/shader.{h,cpp}` (a `ShaderManager::set_xyz_transforms(xyz_to_rgb, rec709_to_rgb)` that
  does what `init_xyz_transforms` does after `get_xyz_to_scene_linear_rgb` returns: rows, `rgb_to_y`, `white_xyz`,
  `compute_thin_film_table`), `src/painterly/scene/scene.{h,cpp}` (store the two matrices; `clear()` resets them; apply at
  `device_update`), `src/blender/python.cpp` (implement the stub), `src/blender/addon/sync/__init__.py` (call it per
  sync), `tests/blender_it/golden_batch_17_scenes.py` and `test_golden_batch_17.py`, `src/test/test_scene.cpp`,
  `src/test/test_cycles_shader_manager.cpp`.
- Create: `src/blender/addon/sync/colour.py` (the derivation, pure numpy + PyOpenColorIO, ~40 lines),
  `tests/blender/test_sync_colour.py`, `tests/blender_it/test_golden_colour_rows.py`, `tests/core/test_colour_rows_py.py`
  if a bpy-free test of the matrix arithmetic helps.
- Do not touch: `_painterly.pyi`, `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): `Scene.set_colour_rows` in `_painterly.pyi`; the shim lines that set the rows; every reader of
   `rgb_to_y`, `white_xyz`, `xyz_to_r` in the shim and kernel (`grep -rn "rgb_to_y\|white_xyz\|xyz_to_r" src third_party/cycles/kernel`).
2. `sync/colour.py`: `colour_rows(config) -> (xyz_to_rgb, rec709_to_rgb)` porting `get_xyz_to_scene_linear_rgb`
   (float64 arithmetic on OCIO's float32 rows, then `float32`), with `rec709_to_rgb = I` when the working space is Linear
   Rec.709 (`scene_linear_interop_id == "lin_rec709_scene"`, as `init_xyz_transforms` does) and `xyz_to_rgb * inverse(xyz_to_rec709)`
   otherwise. The COLOUR card measured a prototype of this (about 20 lines): rows for Rec.2020 and ACEScg are in its table;
   reproduce them in the unit test.
3. Core: implement `set_colour_rows` (shape (3, 3) float32, row-major; TypeError for a wrong dtype or rank, ValueError for
   a wrong shape). `ShaderManager::set_xyz_transforms` recomputes `rgb_to_y = Y row of inverse(xyz_to_rgb)`, `white_xyz`
   and the thin-film table. Default rows are the shim's current values: a scene that never calls it is bit-identical.
4. Sync: call `set_colour_rows` in every sync that builds a scene (F12 and the viewport share `sync.build_scene`).
5. Tests: unit tests for the derivation under all three working spaces (use `bpy.ops.wm.set_working_color_space` as the
   COLOUR card's helper does); C++ tests that `set_colour_rows` with the Rec.2020 rows changes `rgb_to_y` to Cycles' value
   (0.2627003, 0.6779985, 0.0593023) and `clear()` restores Rec.709; a `ValueError` for a wrong shape.
6. Goldens: N17's Blackbody, Wavelength and RGB to BW scenes, and the COLOUR card's colour-to-float scene (Image Color
   into Emission Strength), under Linear Rec.709, Linear Rec.2020 and ACEScg: each meets the band (max |P - C| <= 2^-30,
   Cycles radiance <= 0.9921875). Under Rec.709 the previously recorded gaps (Blackbody P/C 0.99984, 1.000024, 1.00023)
   must close. A scene that still misses goes in a Golden gaps table with its numbers; do not widen the band.
7. Mutations (scratch copies; each fails): rows transposed; `rec709_to_rgb` identity under ACEScg; `rgb_to_y` left at the
   Rec.709 value; `clear()` not resetting.
8. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance

1. All targets exit 0; oracle, T5.4 and all goldens under Linear Rec.709 that passed still pass.
2. Step 6's scenes meet the band under all three working spaces, or are in the Golden gaps table.
3. Gate green for the committed HEAD.

## Prerequisites

`steward: binding` (the `set_colour_rows` stub, `docs/proposals/binding-revision-1.md`).

## Commit

`V1X-COLOURROWS: the working space's colour rows from OCIO (R6)`, with the golden table for the three working spaces.
