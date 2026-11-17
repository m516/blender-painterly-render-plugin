# V1X-EXACT-06: the "Smallpaint Reference" preset for object scenes (G5)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 3 hours, about 150 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
Choosing the preset gives the GUI configuration: chain image, 50 passes, seed 0, units smallpaint, `diffuse_gain` 0.1,
`spiral_frame` smallpaint, 400x400 at 100 %, scene-linear output, Raw view and pins, and `reference_scene` off. The former preset
becomes "Smallpaint Reference Scene (built-in)".

## Create / Modify
- Create: `src/blender/addon/presets/painterly/render/smallpaint_reference_scene.py` (the current file's content, whose menu name
  follows the file name).
- Modify: `src/blender/addon/presets/painterly/render/smallpaint_reference.py` (new content, below), `src/blender/addon/presets.py`
  (only if the shipped-preset list or `PRESET_VALUES` names the file), `docs/install.md:70-91` (describe both),
  `tests/blender/test_properties.py` (:471-640 preset tests; `test_the_shipped_preset_sets_the_reference_configuration`).

## Steps
1. Quote the current preset and the preset tests first.
2. New `smallpaint_reference.py`: `chain="image"`, `passes=50`, `seed=0`, `units="smallpaint"`, `output_mode="scene_linear"`,
   `diffuse_gain=0.1` (the stored float32 is what `reference.apply_reference_knobs` pins, so assert that equality in a test),
   `spiral_frame="smallpaint"`, `reference_scene=False`, resolution_x = resolution_y = 400, resolution_percentage = 100, the
   view/display/dither block of the current file unchanged. It must not unset `passes`.
3. Tests: apply each preset on a fresh scene; the object preset gives `passes == 50`, `diffuse_gain == np.float32(0.1)` (compare
   to `reference.apply_reference_knobs()["diffuse_gain"]`), `reference_scene is False`, a 400x400 image; the scene preset keeps the old
   assertions; `reset_cb` still clears every `PRESET_VALUES` key before either runs; "touches no lights" test for both.
4. Mutants: preset unsets `passes`; gain 0.1 as a double compared with a float32 sink (test must compare after storage); checkbox left on; resolution omitted.
5. `make.sh check test-blender vendor-check audit`.

## Acceptance
All exit 0, mutants fail, gate green.

## Prerequisites
`steward: SPEC §8`. Order hint: if `t-preset` (R7) has not landed, rebase over it and keep its Raw-view block. Commit:
`V1X-EXACT-06: Smallpaint Reference preset for object scenes (SPEC §8)`.
