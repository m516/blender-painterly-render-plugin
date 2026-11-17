# V1X-TRANSMISSION: Cycles-sampled glass and refraction in `bounce = cycles` (D2)

Planned 2026-11-16 by Sonnet for a Haiku worker, from `burst/v1x-closures:docs/tasks/V1X/CLOSURES-transmission.md`, part A
only (parts B and C are V1X-TRANSPDEPTH and V1X-VOLUMEPASS). Estimate: 4 hours, about 350 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md.

## Goal

In `bounce = cycles`, Glass BSDF, Refraction BSDF and Principled transmission lobes (the microfacet glass and refraction
closures, including multiscatter glass) are sampled by Cycles' `bsdf_microfacet_*_sample`. u3 is the reflect or refract
choice (`kernel/closure/bsdf_microfacet.h:849-851`), and the colour is `(sc->weight / p_k) · eval / pdf`. Rough glass stops
rendering as smooth glass, smooth glass gains Cycles' Fresnel reflection, and total internal reflection reflects as in
Cycles instead of ending the path. A constant-material `LOBE_GLASS` keeps `painterly_glass_bounce` in both modes, and
`bounce = smallpaint` stays bit-identical.

## Read first

- `docs/decisions/V1X-closures.md` findings 4-5, D1, D2; SPEC §4 as amended (S4-1); `docs/tasks/V1X/CLOSURES-glossy.md` and
  its landed commit (`git log --grep V1X-GLOSSY`): `cycles_sampled.h`, the closure index, `p_k`, the draw helper.
- `src/painterly/kernel/integrator/path.h` (the `LOBE_GLASS` case), `src/painterly/kernel/closure/bounce.h:82-99`
  (`painterly_glass_bounce`), `src/painterly/kernel/svm/collect.h` (the glass lobe's IOR and V1X-BACKFACE's inversion undo).
- Cycles: `kernel/closure/bsdf_microfacet.h:778-924`, `:1074-1097` (refraction and glass setup), `kernel/svm/closure.h:760`,
  `:816` (the back-face IOR).
- Experiment R1: `$MAIN/.cache/research/R1-shader-analogs/transmission/REPORT.md` (GL-B is this estimator; the verifier's
  correction: it matches Cycles' sampler on its support, which is what Cycles renders).

## Create / Modify

- Create: `src/test/test_cycles_glass.cpp` (registered in `src/test/CMakeLists.txt`), `tests/blender_it/test_cycles_glass.py` (slow).
- Modify: `src/painterly/kernel/closure/cycles_sampled.h` (add the glass and refraction types to the set),
  `src/painterly/kernel/integrator/path.h` (the `LOBE_GLASS` case), `src/painterly/kernel/svm/collect.h` (the sampler needs
  the SVM's own inverted IOR; keep the closure index so the vertex reads it from `sd`, not from the lobe's authored IOR).
- Do not touch: `types.h`, `_painterly.pyi`, `third_party/`, `src/app/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): `git log --oneline --grep 'V1X-GLOSSY\|V1X-BACKFACE'`; the adopted SPEC §4 text verbatim;
   `grep -n "LOBE_GLASS\|painterly_glass_bounce" -r src/painterly`.
2. In the `LOBE_GLASS` case, when `p.bounce == cycles` and the lobe came from an SVM closure in the set: set `rand =
   (u1, u2, u3)` from the helper; call the Cycles sampler on the closure in `sd` (its IOR is already the back-face-inverted
   one: do not use `lobe.ior`); set `ray.d = wo`; record `VERTEX_TINT` with `(sc->weight / p_k) · eval / pdf`; `pdf == 0`
   gives `VERTEX_END` with the emission; no K advance. Smooth glass uses the same call (the sampler handles singular
   roughness, `bsdf_microfacet.h:676-679`). Cycles' ray must continue from the hit point on the correct side: ray.o is set
   as for the other lobes, and the self-intersection epsilon (`ray_epsilon`) applies as today.
3. Doctests (`test_cycles_glass.cpp`): `bounce = smallpaint`: a fixed table of glass paths (front, back, TIR) is
   bit-identical to `main`, including `k_consumed`. `bounce = cycles`: rough and smooth glass, front and back face, equal
   the Cycles sampler called in the test (exact), including the TIR case, which reflects.
4. Statistical test (`tests/blender_it/test_cycles_glass.py`, `@pytest.mark.slow`): a white furnace with Painterly
   `max_depth` 8 and Cycles' Max Bounces 8, Transmission bounces 8, Clamp 0; one sphere per material: Glass r in
   {0, 0.3, 0.7} at IOR 1.45, Refraction r 0.3, Principled transmission 1 at r 0.2. Keys: each object's eroded mask mean.
   Same ensemble design and assertions as V1X-GLOSSY step 6, including the `bounce = smallpaint` power check. Fix the scene
   before the first run. Quote the runtime and the ratios.
5. Mutations (scratch copies; each must fail): u3 replaced by u1; TIR ending the path in `bounce = cycles`; `lobe.ior` (not
   the SVM's) given to the sampler on a back face; any bit of the smallpaint branch changed.
6. `make.sh check test-blender blender-it vendor-check audit`; oracle, T5.4 and goldens unchanged.

## Acceptance

1. All targets exit 0; oracle, T5.4 and goldens unchanged. 2. The doctests pass, each mutant fails.
3. The slow test passes (no key rejected for cycles; at least one rejected for smallpaint). 4. Gate green for the
committed HEAD.

## Prerequisites

V1X-GLOSSY; `steward: SPEC §4`.

## Commit

`V1X-TRANSMISSION: Cycles-sampled glass and refraction in bounce = cycles (SPEC §4, D2)`, with the mutant table and the
slow test's ratios and runtime.
