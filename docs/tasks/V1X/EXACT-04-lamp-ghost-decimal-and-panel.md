# V1X-EXACT-04: lamp ghost read as typed, and the Ghost checkbox drawn (G3, G8)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 2 hours, about 120 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
Under units `smallpaint`, a point or spot lamp's ghost sphere centre and radius are read with `decimal_value`; the Light-data
panel draws `light.painterly.ghost`.

## Create / Modify
- Modify: `src/blender/addon/sync/light.py` (`_add_ghost_sphere`, :255-277), `ui.py` (`DATA_PT_painterly_light`,
  `COMPAT_ENGINES = {"PAINTERLY"}`, `bl_context = "data"`, lights only), `tests/blender/test_sync_lights.py`, `tests/blender/test_ui_surface.py`.

## Steps
1. In `_add_ghost_sphere`, when `settings.units == "smallpaint"`: centre = `decimal_vector(matrix[:3,3])`, radius =
   `decimal_value(light.shadow_soft_size)`; otherwise unchanged (`float(...)`), so every Blender-units golden keeps its bits.
2. Panel draws `ghost` with the tooltip's reminder that Ghost Lights must also be on.
3. Tests: lamp at (-1.9, 0, -3) radius 0.5 under smallpaint units gives centre (-1.9, 0.0, -3.0) exactly; under Blender units gives
   the float32 value; the panel draws `ghost` (recording-layout stub).
4. Mutants: decimal applied in Blender units; radius left float32 (use 0.6 in the test); panel omits `ghost`.
5. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance
All exit 0, goldens unchanged, mutants fail, gate green.

## Prerequisites
EXACT-01; `steward: SPEC §6`. Commit: `V1X-EXACT-04: lamp ghost read as typed under smallpaint units`.
