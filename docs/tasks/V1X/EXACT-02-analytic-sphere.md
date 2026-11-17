# V1X-EXACT-02: analytic sphere objects (G1)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 4 hours, about 350 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
A mesh object can be an analytic (ghost or exact) sphere in the core, with panel-drawn properties.

## Create / Modify
- Modify: `src/blender/addon/properties.py` (new `PainterlyObjectSettings`, HAND_WRITTEN, attached as `Object.painterly`;
  register and unregister beside `PainterlyLightSettings`), `src/blender/addon/ui.py` (Object-properties panel
  `OBJECT_PT_painterly`, `COMPAT_ENGINES = {"PAINTERLY"}`, mesh objects only), `src/blender/addon/sync/geometry.py`
  (skip triangles for a sphere object; call `add_sphere`), `tests/blender/test_sync_geometry.py`, `tests/blender/test_ui_surface.py`,
  `tests/blender/test_properties.py`.
- Create: `tests/blender/test_sync_analytic_sphere.py`.
- Do not touch: `_painterly.pyi`, kernel, SPEC.

## Steps
1. Preconditions (quote): `geometry.py` object loop and where `object_ids` are assigned (:127-149); `sync/light.py:247-277` (the
   `add_sphere` call shape); how a material index is chosen for a mesh (`material_index_of`).
2. `PainterlyObjectSettings`: `shape` EnumProperty `MESH`|`SPHERE` (the `PLANE` item is EXACT-03), `sphere_radius`
   FloatProperty default 1.0, subtype distance, min 0 exclusive via soft min 1e-6; `ghost` BoolProperty default True.
3. Panel: draws `shape`; when `SPHERE`, draws `sphere_radius` and `ghost` and a one-line label "Centre is the object's
   location; the mesh is only for the viewport."
4. Sync: for an instance whose object has `shape == "SPHERE"`: no mesh; centre =
   `decimal_vector(matrix_world translation)` (EXACT-01); radius = `decimal_value(sphere_radius)`; material = first slot's
   (the same index function meshes use; no slot is an error naming the object); `intersection = "ghost" if ghost else "exact"`;
   `object_id` = the next sync id, recorded in `SyncStats` by object name like meshes. A parent or constraint raises
   ValueError "Painterly: sphere object NAME must have no parent or constraint". A scale not 1 is allowed and ignored (document in the panel tooltip).
5. Tests: a UV sphere object with `shape SPHERE`, location (1.45,-0.75,-4.4), radius 1.05, builds a scene whose sphere centre
   equals those doubles exactly (read back through the core's test hook used by `test_sync_lights.py`), ghost vs exact,
   no triangles added, id by name, errors above; default `shape MESH` leaves every existing test unchanged.
6. Mutants (each fails): float32 centre instead of decimal; ghost flag inverted; mesh still added; radius ignored.
7. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance
All targets exit 0, existing goldens unchanged, mutants fail, gate green.

## Prerequisites
EXACT-01; `steward: SPEC §5, §6` (the proposal's text).
Commit: `V1X-EXACT-02: analytic sphere objects (SPEC §5)`.
