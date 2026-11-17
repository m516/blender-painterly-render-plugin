# V1X-EXACT-03: analytic plane objects (G2)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 3 hours, about 250 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
`shape = PLANE` adds the core's analytic plane `n.p + d = 0` from `plane_normal` and `plane_offset`.

## Create / Modify
- Modify: `properties.py` (`PLANE` enum item, `plane_normal` FloatVectorProperty size 3 default (0,0,1), `plane_offset` Float
  default 0), `ui.py` (panel draws them for `PLANE`), `sync/geometry.py`, `tests/blender/test_properties.py`, `tests/blender/test_ui_surface.py`.
- Create: `tests/blender/test_sync_analytic_plane.py`.

## Steps
1. Sync: `add_plane(normal, offset, material, object_id)`. `normal` = `decimal_vector(plane_normal)`; it is passed as is when its
   length is exactly 1.0 in double, else divided by its length; a zero vector is a ValueError naming the object. `offset` = `decimal_value(plane_offset)`.
   No triangles. The object location and rotation are ignored (the panel says so).
2. Tests: the six SPEC §9 planes (normals (-1,0,0), (0,0,1), (0,1,0), (0,-1,0), (1,0,0), (0,0,-1); d 2.5, 5.5, 2.75, 2.75, 3.0, 0.5)
   reach the core exactly; zero vector errors; (0,0,2) is normalised to (0,0,1) and d is not scaled (document: d is for the unit normal as typed).
   Scaling d by 1/|n| is the geometric meaning of `n.p + d = 0`: do that, and test it.
3. Mutants: normalise a unit vector (changes bits for (0.6, 0.8, 0)); float32 offset; sign of d flipped; location used.
4. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance
All exit 0, mutants fail, gate green.

## Prerequisites
EXACT-02 (order: same files); `steward: SPEC §5`. Commit: `V1X-EXACT-03: analytic plane objects (SPEC §5)`.
