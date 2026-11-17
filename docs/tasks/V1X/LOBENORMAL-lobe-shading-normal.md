# V1X-LOBENORMAL: each lobe carries its closure's shading normal (R1)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 3 to 4 hours, about 250 lines changed (kernel 80, tests 170).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R1 and M1;
`docs/tasks/V1X/NODES-batch-19.md`, "Proposed SPEC amendments" 1.

## Goal

A node material's closures can carry their own normal (a BSDF's Normal input, Bump, Normal Map, displacement-as-bump).
Today the SVM writes it into `ShaderClosure::N` and Painterly ignores it: every bounce uses the triangle's shading normal,
so a normal-mapped surface lights like a flat one. After this card each lobe carries its closure's `N`, and the diffuse,
mirror and transparent bounces use it, in both `bounce` modes (Micah's M1: normal maps and Bump affect lighting in both
modes). The glass lobe keeps the authored, unflipped normal.

Parity: the reference scene has no node material, so oracle, T5.4 and every existing golden are bit-identical.

## Read first

- SPEC §6 "Triangles" and "Materials are lobe mixtures", and the proposed "Lobe normal" paragraph in
  `docs/proposals/spec-v1x-amendments.md` (S6-3).
- `src/painterly/kernel/types.h:97-101` (`KernelPainterlyLobe`), `src/painterly/kernel/svm/collect.h` (`painterly_svm_collect`),
  `src/painterly/kernel/integrator/path.h:108-175` (the bounce cases),
  `src/painterly/kernel/geom/triangle.h` (`painterly_triangle_shading_normal`).
- Cycles: `kernel/closure/alloc.h` (`ShaderClosure::N`), `kernel/svm/closure.h` (every `sc->N = ...` / `bsdf->N = ...`).
  `ShaderClosure` has `N` as `packed_float3`; read it with `make_double3(sc->N)`.

## Create / Modify

- Modify: `src/painterly/kernel/types.h` (CONTRACT; add `double3 normal;` to `KernelPainterlyLobe` and nothing else; update
  its comment), `src/painterly/kernel/svm/collect.h`, `src/painterly/kernel/svm/hit_material.h` (constant materials: fill
  the normal), `src/painterly/kernel/integrator/path.h`, `src/painterly/kernel/closure/lobe.h` only if its copies of the
  lobe need the field (they copy the struct whole).
- Modify tests: `src/test/test_svm_path.cpp` and `src/test/test_path.cpp` (every aggregate initializer of
  `KernelPainterlyLobe`), `src/test/test_triangle_diagnostics.cpp`, `src/test/bench_render.cpp` if they build lobes by
  aggregate initialization. Create: `src/test/test_lobe_normal.cpp`, registered in `src/test/CMakeLists.txt`;
  `tests/blender_it/test_lobe_normal.py` (slow).
- Do not touch: `_painterly.pyi`, `third_party/`, `src/app/` (the oracle), `docs/spec.md`.

## Steps

1. Preconditions. Quote: `grep -n "KernelPainterlyLobe{" -r src` (every aggregate init that the new field affects);
   the SVM's `N` for a Glossy BSDF with no Normal link (it equals `sd->N`: `kernel/svm/closure.h`, search `sd->N`).
2. Add the field. In `painterly_svm_collect`, set `lobe->normal = make_double3(sc->N)` for every collected lobe; for the
   fallback zero-weight diffuse lobe use `make_double3(sd->N)`. Constant lobes (`painterly_hit_material`, constant
   branch) cannot carry one: leave `normal` unset there and let `path.h` use the hit normal when the material is constant
   (`mat.cycles_shader < 0`). Say in a comment which rule applies.
3. In `painterly_trace_pixel`, choose the lobe normal `N_l`: the hit normal `N` for a constant material or an analytic
   hit; for a node material on a triangle, `lobe.normal` re-oriented to face the incoming ray when `p.two_sided`
   (`dot(N_l, ray.d) > 0` gives `-N_l`; the test is the one `painterly_triangle_shading_normal` uses), except glass,
   which takes `lobe.normal` as authored: if `SD_BACKFACING` is set in `sd.flag` the SVM's `N` was already negated, so
   negate it back (this is inert until V1X-BACKFACE lands, and correct after). Pass `N_l` to the diffuse, mirror and
   glass bounces and to `painterly_cycles_bounce`.
4. Doctests (`test_lobe_normal.cpp`): (a) a node material whose Diffuse BSDF has a Normal linked to a constant vector
   (build the graph as `test_cycles_svm_closures.cpp` does) bounces about that vector: the direction equals
   `painterly_diffuse_bounce(p, linked_normal, ...)` bit for bit; (b) the same with `bounce = cycles`; (c) a mirror lobe
   reflects about the linked normal; (d) a constant material and an analytic primitive are bit-identical to `main`
   (store a table from `main` before the change); (e) the two-sided flip: a linked normal pointing away from the ray is
   flipped.
5. Slow test (`tests/blender_it/test_lobe_normal.py`): the Blender scene is a plane lit by a point light with a Diffuse
   BSDF whose Normal is a Vector Math output (a constant tilted vector). Render Painterly with `bounce = cycles`,
   n = 8 seeds at 256 passes, against Cycles 8 seeds at 512 samples (Clamp 0), keys = the plane's eroded mask mean and its
   left and right halves; use `compare_ensembles` (`analysis/painterly_analysis`) at alpha 0.01 with the power guard, as
   `tests/blender_it/test_cycles_bounce.py` does. Fix the scene before the first run. Also assert that the tilted result
   differs from the untilted by more than the ensemble spread (the power check). Quote the runtime and each ratio.
6. Mutations (each in a scratch copy; each must fail a test): the field not copied from `sc->N` (hit normal used);
   the re-orientation removed; the glass normal flipped; `normal` read from an uninitialised constant lobe.
7. `make.sh check test-blender vendor-check audit blender-it`; oracle and T5.4 parity bit-identical.

## Acceptance

1. `check`, `test-blender`, `vendor-check`, `audit`, `blender-it` exit 0; oracle and T5.4 parity unchanged.
2. The doctests pass and every mutant of step 6 fails one.
3. The slow test passes (no key rejected, the power check rejects the untilted render).
4. `git diff --stat` lists only the paths above; `types.h` changes by the one field.
5. Gate: `bash .tmp/haiku/gate.sh <worktree> check test-blender vendor-check audit blender-it` is green for the committed
   HEAD (paste its JSON line in the report).

## Prerequisites

`steward: SPEC §6` (S6-3). Order hint: land before V1X-BUMP and V1X-NORMALMAP, which need it. Independent of V1X-BACKFACE.

## Commit

`V1X-LOBENORMAL: each lobe carries its closure's shading normal (SPEC §6, R1)`, with the mutant table and the slow test's
ratios.
