# V1X-EXACT-08: the UI-only builder, the checker, the exact test and the ensemble test (G9)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 6 hours, about 600 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
T1 and T2 of the proposal, as tests, on a `.blend` made only from UI-reachable operations.

## Create / Modify
- Create: `tools/make_exact_reference.py`, `tests/blender_it/run_exact_reference.py` (renders the saved `.blend` with the preset's
  settings and writes `blender.npy` and `blender.json` as `run_reference.py` does), `tests/blender_it/test_exact_reference_blend.py`,
  `tests/blender/test_exact_reference_is_ui_only.py`.
- Modify: `tests/blender_it/test_reference_blend.py` header comment only: point to the new test as the exact one.
- Do not touch: `tools/make_reference_scene.py` (kept), sources under `src/`.

## Steps
1. Builder. `bpy.ops.wm.read_factory_settings`; select all and `object.delete`; the preset by `script.execute_preset`; per SPEC §9
   (use `reference.REFERENCE_SCENE` as the data table, imported): `mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=r, location=c)` +
   `object.painterly.shape = "SPHERE"`, `sphere_radius = r`; `mesh.primitive_plane_add` + `shape "PLANE"`, `plane_normal`, `plane_offset`;
   `object.light_add(type="POINT", location=(-1.9,0,-3))` then Power 120, Radius 0.5; `object.camera_add` + `painterly.smallpaint_camera = True`;
   `material.new` and node edits (Glossy white; Glass white IOR 1.5; Diffuse Color `cl`, no other nodes); `scene.world = None`;
   engine PAINTERLY; objects renamed `sp_00_middle_sphere` ... `sp_09_light` as in `make_reference_scene.OBJECT_NAMES`. Save.
2. Checker test per proposal §4 (recording layout stub over every Painterly panel; non-default Painterly properties must be drawn;
   no custom properties; the builder source has no `from_pydata`, `bpy.data.meshes.new`, `matrix_world =`).
3. Exact test: render with `run_exact_reference.py` at 64 px / 4 passes (fast) and 400 px / 50 passes (`@pytest.mark.slow`); the oracle via
   `oracle_module.run_oracle` with `oracle_options` of `test_extension_it.py` (size, passes, `halton "exact"`, `ghost "all"`, `chain "image"`, jitter
   from the render's metadata); assert `np.array_equal`, `tobytes`, K counter, object ids. The preset must be what sets passes, resolution
   and chain: the test passes no overrides except size/passes for the fast variant.
4. Ensemble test: 16 seeds each of the Blender scene (seed set through `scene.painterly.seed`) and the oracle (default halton), 50 passes,
   400 px (`slow`), `metrics.measure`, `compare_ensembles`, `decide`, alpha 0.01, all of r0..r9 and `all.*`; the PPM's measurement
   against the oracle prediction intervals (`prediction_interval`), printed; asserted only for keys where the oracle ensemble itself
   contains the PPM (state which keys in the report).
5. Record in the report the incremental-versus-exact difference of the oracle at 400 px, 50 passes (one run each).
6. Mutants (scratch copies): builder sets a non-drawn property; the preset leaves passes 1024; the sphere radius float32; camera flag off;
   ghost off on one sphere. Each must fail the exact or checker test.
7. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance
Exact test passes bit for bit at both sizes; ensemble test passes; checker and mutants as above; gate green.

## Prerequisites
EXACT-02, 03, 04, 05, 06, 07 (07 must report cases a, c, e passing). Commit: `V1X-EXACT-08: the Painterly test render exactly through Blender's interface`.
