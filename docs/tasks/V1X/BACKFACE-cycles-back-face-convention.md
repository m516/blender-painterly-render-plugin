# V1X-BACKFACE: the SVM sees Cycles' back-face convention (R3)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 3 hours, about 200 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R3;
`docs/tasks/V1X/NODES-batch-18.md` ("Open for Opus" 3); `docs/decisions/V1X-closures.md` finding 4.

## Goal

On a triangle hit with `dot(Ng, wi) < 0`, Cycles flips `N` and `Ng` and sets `SD_BACKFACING` before the shader runs
(`kernel/geom/shader_data.h:116-121`). Painterly keeps the authored normal and leaves the flag clear
(`src/painterly/kernel/svm/shader_data.h:79-85`), so Fresnel, Layer Weight, Geometry's normals and every glossy closure
see the wrong side. After this card the SVM sees Cycles' convention, while the lobes keep their current convention
(SPEC §6 "Triangles": diffuse, mirror and transparent re-oriented to face the ray; glass authored, unflipped).

Parity: no reference-scene material is a node material, so oracle, T5.4 and every existing front-face golden are
bit-identical. Glass lobes of node materials seen from a back face may move by one float ulp (step 3); say so if it does.

## Read first

- SPEC §6 "Triangles" and the proposed "Back faces" paragraph (`docs/proposals/spec-v1x-amendments.md`, S6-3).
- `src/painterly/kernel/svm/shader_data.h` (`painterly_svm_shader_setup`), `src/painterly/kernel/svm/collect.h`
  (`painterly_svm_collect`, header comment lines 17-23), `src/painterly/kernel/geom/triangle.h`.
- Cycles: `kernel/geom/shader_data.h:99-134`, `kernel/svm/closure.h:760` and `:816` (the IOR inversion on back faces),
  `kernel/svm/fresnel.h`, `kernel/svm/geometry.h` (Backfacing, True Normal).
- Tests: `src/test/test_svm_shader_data.cpp:405-409`, `:533-534` (they pin `N`), `src/test/test_svm_path.cpp`,
  `tests/blender_it/golden_batch_18_scenes.py` (Fresnel and Layer Weight goldens).

## Create / Modify

- Modify: `src/painterly/kernel/svm/shader_data.h`, `src/painterly/kernel/svm/collect.h`,
  `src/test/test_svm_shader_data.cpp`, `src/test/test_svm_path.cpp`, `src/test/test_cycles_svm_batch_18.cpp` (add the back
  face case), `tests/blender_it/golden_batch_18_scenes.py`, `tests/blender_it/test_golden_batch_18.py`,
  `tests/blender_it/golden_scenes.py` (registry entries only), `tests/blender/test_sync_shader_batch_18.py` if a message
  changes, `src/blender/addon/sync/shader/node_table.py` (only the `UNPROVIDED_OUTPUTS` entry of step 2) and the test that pins it
  (`grep -rn "True Normal" tests`).
- Create: `src/test/test_backface.cpp`, registered in `src/test/CMakeLists.txt`.
- Do not touch: `_painterly.pyi`, `types.h`, `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): the lines of `shader_data.h` that set `N`, `Ng`; `grep -n SD_BACKFACING -r src/painterly`;
   what `painterly_triangle_shading_normal(kg, isect, ray, false)` returns for a smooth and a flat triangle.
2. In `painterly_svm_shader_setup`, triangle branch: `sd->N` is the authored shading normal as today. Set `sd->Ng` to
   the geometric normal `normalize(isect.Ng)` (world space; `triangle.h:23-30` says the BVH returns it), not to `N` as
   today: Cycles tests `dot(sd->Ng, sd->wi) < 0` with the geometric normal, and on a smooth mesh the two differ near
   silhouettes. Then, in Cycles' order (`kernel/geom/shader_data.h:116-121`),
   `if (dot(Ng, wi) < 0) { sd->flag |= SD_BACKFACING; sd->Ng = -sd->Ng; sd->N = -sd->N; }`. Analytic hits keep today's
   behaviour (`Ng = N`, no `SD_BACKFACING`; SPEC S6-3). With the geometric `Ng`, Geometry's True Normal output is
   provided: if a golden scene for it (the plane of B9, flat shaded) meets the band, remove its entry from
   `UNPROVIDED_OUTPUTS` in `node_table.py` and the test lines that pin the entry; otherwise keep the entry and say why.
3. `painterly_svm_collect` must give the lobes the authored convention. For a glass lobe, the SVM now inverted the
   closure's IOR on a back face (`closure.h:760`, `:816`), and the glass lobe wants the authored IOR (SPEC §6: it does its
   own inside/outside test). Pass `sd->flag` into the collector (it reads the closures of `sd`, so it already has it) and
   set `lobe->ior = (sd->flag & SD_BACKFACING) ? 1.0 / double(bsdf->ior) : double(bsdf->ior)`. Quote the arithmetic: the
   inversion in `closure.h` is a float `1.0f / ior`, so the round trip may move one ulp; write a doctest that reports
   the worst difference over 1000 IORs in [1.01, 3] and state it in the commit.
4. Doctests (`test_backface.cpp`): (a) a front-face hit is bit-identical to `main` (use a stored table from `main`);
   (b) a back-face hit sets `SD_BACKFACING` and negates `N`; (c) Fresnel and Layer Weight on a back face equal the
   vendored functions called with the flipped `N` and the flag (exact); (d) the Glass BSDF lobe on a back face has the
   authored IOR (to the ulp of step 3) and `LOBE_GLASS` behaviour (a ray leaving a sphere refracts out) is unchanged:
   re-run the existing glass doctests of `test_path.cpp` unchanged.
5. Golden scenes: extend `golden_batch_18_scenes.py` with the back-face variants of the `fresnel`,
   `layer_weight_fresnel` and `layer_weight_facing` scenes (the perspective plane seen from behind, i.e. the mesh's
   winding reversed, so the same plane is a back face). Each must meet the band (max |P - C| <= 2^-30, Cycles radiance
   <= 0.9921875); a scene that misses goes in a Golden gaps table in the commit message with its numbers.
6. Mutations (scratch copies; each must fail): the flag not set; `N` not negated; `Ng` negated but `N` not; the IOR not
   restored; the flip applied to a front face.
7. `make.sh check test-blender vendor-check audit blender-it`.

## Acceptance

1. All five targets exit 0; oracle and T5.4 parity unchanged.
2. The doctests and goldens of steps 4 and 5 pass; every mutant fails one.
3. The commit states the worst IOR round-trip difference of step 3.
4. Gate green for the committed HEAD (`gate.sh <worktree> check test-blender vendor-check audit blender-it`).

## Prerequisites

`steward: SPEC §6` (S6-3). Order hint: V1X-GLOSSY, V1X-LIGHTPATH and the Geometry Backfacing output need this.

## Commit

`V1X-BACKFACE: the SVM sees Cycles' back-face convention (SPEC §6, R3)`, with the back-face golden numbers.
