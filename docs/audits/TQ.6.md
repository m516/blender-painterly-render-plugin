# TQ.6 — Code-quality audit: the M5 milestone review

Auditors: three read-only Claude Haiku readers (the add-on, the tests, the landings), each in its own detached checkout of
`02632fb`. A fourth to sixth Haiku agent verified each reader's findings at the cited lines and re-ran their evidence.
Opus re-checked two findings in bpy 5.2.2 and Cycles' source (see "Opus's checks"). This is the M5 milestone review
(PLAN-TO-FINAL "Opus's M5 review"), run on 2026-11-03. Scope: the M5 commits
- `ac4595d` (T5.1 camera sync), `f97d818` (T5.2 geometry sync), `f9b9511` (T5.3 lights, world, constant materials),
  `cfdfca9` and `0e68425` (T5.4 and its card amendment), and `ad5759f` (M5-FIX-T54a).

The M6b code that has landed since (`sync/shader/`, B1 and B3) is out of scope.

## Method

- Add-on reader: every M5 file of `src/blender/addon/sync/`, and the parts of `session.py`, `properties.py`,
  `_painterly.pyi` and `python.cpp` they call. Read against T5.1-T5.4, SPEC §5-§7 and Cycles' own Blender sync
  (`intern/cycles/blender/{camera,light,shader,object,geometry}.cpp` in `.cache/vendor/blender-v5.2.2`). Headless
  Blender 5.2.2 probes covered geometry dedupe, slot links, curves, hair and point clouds, the Glossy node's idname, the
  world, light exposure and temperature, and the camera fit, plus a Cycles EXR render of an unlinked world.
- Tests reader: every M5 test and the T5.4 tools, after one build. 41 single-change mutants of the add-on's sync code, each
  run against the five M5 test files, and 4 mutants of `tools/make_reference_scene.py` against the math test.
- Landing reader: each card's Create, Modify and Acceptance lists against its commit. The reader ran
  `make check test-blender blender-it` (exit 0) and re-captured T5.4's per-key table. Flipping the lens shift
  regenerated the `.blend` and ran the parity again.
- Verifiers: one per reader. Each re-ran the commands and mutations it could and ruled on every finding: 33 confirmed,
  7 partly, 0 refuted.
- Severity: **High**, wrong output a user sees or a broken contract; **Medium**, a gap that lets regressions through (a
  surviving mutant), a reproducibility problem, or a CLAUDE.md rule 2 violation; **Low**, consistency or hygiene. Line
  numbers are at `02632fb`.

## Verdict

M5 does what its cards ask on the reference scene: T5.4's look parity passes on every key and its primary hits agree
exactly. On general Blender scenes the sync has four defects a user sees: a Glossy BSDF renders as grey diffuse, a
linked duplicate with an object-linked material takes the other object's material, linked curve and text instances are
never deduplicated, and a world with an unlinked Surface shows its viewport colour where Cycles renders black. Two
deviations from Cycles were also found. Light exposure and temperature were ignored (SPEC §6 now includes them), and
hair and point clouds are dropped without a warning. Of 45 single-change mutants (41 of the sync code, 4 of the T5.4 shift), 25 survive, all in the sync code. Each survivor names a gap
filed below. None of this moves a parity value: the reference scene uses none of the affected features.

## Findings

High:
- **A1, Glossy BSDF renders grey diffuse.** `sync/material.py:51` keys `CONSTANT_SHADERS` by `ShaderNodeBsdfGlossy`, but
  in bpy 5.2.2 `nodes.new("ShaderNodeBsdfGlossy").bl_idname` is `ShaderNodeBsdfAnisotropic`, the idname Cycles maps
  (`intern/cycles/blender/shader.cpp:645`). The mirror mapping never fires.
- **A2, mesh dedupe drops object-level slot links.** `sync/geometry.py:287-297` dedupes on `(data name, id(mesh))`,
  which leaves the per-object material mapping out of the key. Two objects that share a mesh but link different
  materials at object level render with the first object's materials. Cycles re-syncs a mesh whose used shaders differ
  (`geometry.cpp:165-166`).
- **A3, linked curve, text, surface and meta instances are never deduplicated.** `geometry.py:281-288` calls `to_mesh()`
  per instance and keys on `id()` of a temporary wrapper. 200 linked bevelled curves give 200 `add_mesh` calls and 33 600
  triangles, where 200 linked cubes give 1 call and 12 triangles. T5.2 step 3 requires one `add_mesh` per shared mesh.
- **A4, an unlinked world Surface shows the viewport colour.** `sync/world.py:43-46` returns `world.color` when a
  world's node tree has no shader linked to the output. Cycles renders black and uses the viewport colour only when there
  is no node tree (`shader.cpp:1791-1797`).

Medium:
- **A5, light exposure and temperature were ignored.** `sync/light.py:72` computes `color · energy · emission_scale`.
  Cycles multiplies by `2^exposure` and, with `use_temperature`, by `temperature_color` (`light.cpp:50-58`). Opus amended
  SPEC §6 to Cycles' terms (see "Opus's checks").
- **A6, hair curves and point clouds are dropped silently.** `geometry.py:55` and `:268-269` skip them with no warning.
  The core has triangles only, so they stay skipped, with one warning per type.
- **A7, a build error escapes the render's report.** `session.py:136-139` catches only `NotImplementedError`. The
  `ValueError`s that `build_scene` documents (no camera, a missing spiral object, a duplicate object key) leave
  `engine.render` without an `engine.report`.
- **T1-T18, surviving mutants**, each a gap in the tests:
  - **Lights:**
    - the scene's Ghost Lights gate is never exercised, because the test reads a stale depsgraph (L8);
    - rectangle and ellipse heights (L2, L3);
    - the disk radius, the fan's angle step and the square's second triangle (L4-L6);
    - hidden lights (L1).
  - **Camera:**
    - pixel aspect (C1, C3);
    - camera scale divided out (C2);
    - the orthographic fit (C4).
  - **Geometry:**
    - FONT objects (G4);
    - object versus mesh slot precedence (G7);
    - the instance transform of collection instances (G8).
  - **Materials:**
    - Glossy and Transparent (MA1, MA2);
    - Emission strength and Glass IOR (MA3, MA4);
    - the linked-input warning (MA6);
    - an all-black Principled (MA7);
    - the default grey, which the tests read from the module under test (MA5).
  - **World:**
    - the unsupported-world fallback and its warning (W1, W3).
  - **`build_scene`:**
    - its world wiring (I1);
    - its material mapper (I3).
- **T19, `make blender-it` is green when the parity tests skip.** Without an extension zip both T5.4 tests skip. The
  `blender-it` target builds the zip itself, so this can only happen when pytest is run directly. Deferred to the
  release review.
- **L1, the 64 px primary-hit check cannot see a lens-shift sign flip** (0.08 px at 64 px). The `bpy`-free sign test of
  `tests/core/test_reference_scene_math.py` catches either flip, so the shift has a guard. No change.

Low:
- **A9, T20, L5, L7, stale comments:**
  - `world.py:6-7` says a world with no nodes is black;
  - `material.py:47` cites a `_constant_shader` that does not exist;
  - `geometry.py:245-247` still describes the provisional grey mapper;
  - `provisional_material_index_of` is kept only for a test.
- **A10, a view layer's `world_override` is ignored** (Cycles reads it, `shader.cpp:1771`).
- **A11, area quads emit from both faces.** SPEC §6 now records it.
- **L3, L4, the dedupe key.** It uses the data-block name, where T5.2 step 3 says the object name; the data-block name is
  the right key, because linked duplicates share it. Its `id()` justification is false, since a `to_mesh()` result is
  freed. A2 and A3 change the key anyway.
- **L2, `r5.structure_std` differs by 6.1% (d = -1.31, p = 0.019, not rejected).** M5-FIX-T54a's report line names it.
- **L6:** `ac4595d` edited `tests/blender/test_render_reference.py`, outside T5.1's lists, to remove the M5 stub's test.
  This is history, and no change is needed.
- **L8:** `tests/core/test_camera_math.py:236-242` derives the axis at `ndc_x = -1 + 2s`; it is `-2s`.
- **L9:** `tests/blender_it/test_reference_blend.py:97-99` cites T5.4 for `alpha = 0.01`; the value is T3.17's and the
  ensemble default's.

## Opus's checks

- A1, re-run: `bpy` 5.2.2 `nodes.new("ShaderNodeBsdfGlossy").bl_idname` printed `ShaderNodeBsdfAnisotropic`.
  `shader.cpp:645` tests that idname.
- A5, re-read: `light.cpp:50-58` multiplies the colour by `temperature_color` under `LA_USE_TEMPERATURE` and the
  strength by `exp2f(exposure)`. bpy 5.2.2 lights have `exposure`, `use_temperature` and `temperature_color`. SPEC §6 is
  amended to these terms, and the reference light (exposure 0, no temperature) is unchanged.

## Filed

- **M5-FIX-TQ6a** (materials, world, `build_scene`): A1, A4, A10, T11-T18, T20, and the stale comments of A9 and L5.
- **M5-FIX-TQ6b** (geometry): A2, A3, A6, T8-T10, L3, L4, and L7's docstring.
- **M5-FIX-TQ6c** (lights, camera, session): A5 per the amended SPEC §6, A7, T1-T7, L8 and L9.

## Deferred

- T19, a `blender-it` run that is green with skipped parity tests: to the release review.
- L1: the core sign test guards the shift.
- L6: history.
