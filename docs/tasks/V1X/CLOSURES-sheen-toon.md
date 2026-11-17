# V1X-SHEENTOON: Cycles-sampled sheen, velvet, toon, translucent and Oren-Nayar in `bounce = cycles` (D4)

Planned 2026-11-16 by Sonnet for a Haiku worker, from `burst/v1x-closures:docs/tasks/V1X/CLOSURES-sheen-toon.md` with
Opus's ruling D4: option (c) for all of these closures, Cycles' own sampler with D1's uniforms and no spiral-frame
steering (this overrides the memo's split, which steered the diffuse family by `F`). Estimate: 4 hours, about 350 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md.

## Goal

In `bounce = cycles`, a lobe from a node closure of type sheen, Ashikhmin velvet, diffuse toon, glossy toon, translucent,
rough translucent or Oren-Nayar is sampled by the vendored Cycles sampler of that type, with the uniforms u1 and u2 of
SPEC §4's cycles-mode draw and the vertex colour `(sc->weight / p_k) · eval / pdf`. Cycles' integrands are reproduced as
they are (toon's missing cosine, velvet's `1/cos_NI`, sheen's skip of a near-zero albedo, `bsdf_sheen.h:44`). K advances
exactly as in smallpaint mode for the lobe's kind (these closures map to `LOBE_DIFFUSE`, except velvet and glossy toon,
which map to `LOBE_MIRROR`), so `k_consumed` does not depend on `bounce` (SPEC §4, S4-1; the question is open for Opus,
see `docs/proposals/spec-v1x-amendments.md`). Plain Lambert stays on §4's draw; `bounce = smallpaint` is bit-identical.

## Read first

- `docs/decisions/V1X-closures.md` D4 and its R1 evidence (G2 is this card's estimator; G2 ratios 0.9982-1.0075);
  `docs/tasks/V1X/CLOSURES-glossy.md` and its landed commit (`cycles_sampled.h`, the draw helper, `p_k`).
- Cycles: `kernel/closure/bsdf_sheen.h:27-110`, `bsdf_ashikhmin_velvet.h:79-132`, `bsdf_toon.h:90-115` and `:154-187`,
  `bsdf_oren_nayar.h:129-152`, `bsdf_diffuse.h:103-125` (translucent), the dispatch `bsdf.h:173-301` (every sampler
  takes `float2 rand`).
- `src/painterly/kernel/svm/collect.h` (`painterly_svm_lobe_kind`: which kinds these types get),
  `src/painterly/kernel/integrator/path.h` (the `LOBE_DIFFUSE` and `LOBE_MIRROR` cases).
- Experiment R1: `$MAIN/.cache/research/R1-shader-analogs/sheen_toon/REPORT.md` (and its Verification section).

## Create / Modify

- Create: `src/test/test_cycles_shaped.cpp` (registered in `src/test/CMakeLists.txt`), `tests/blender_it/test_cycles_shaped.py` (slow).
- Modify: `src/painterly/kernel/closure/cycles_sampled.h` (add the seven types), `src/painterly/kernel/integrator/path.h`
  (the `LOBE_DIFFUSE` case: when the lobe is a cycles-sampled shaped closure, sample it instead of §4's draw and still
  advance K by one; the `LOBE_MIRROR` case already dispatches through the set).
- Do not touch: `types.h`, `_painterly.pyi`, `third_party/`, `src/app/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): `git log --oneline --grep 'V1X-GLOSSY'`; the adopted SPEC §4 "Shaped closures" paragraph; the
   closure types' sampler signatures in `bsdf.h:173-301`; which of the seven types are `LOBE_DIFFUSE` and which
   `LOBE_MIRROR` in `painterly_svm_lobe_kind`.
2. Sampling. Add the types to `painterly_cycles_sampled`; dispatch to each sampler with `rand = (u1, u2)` and the closure's
   own `N`/`Ng` from `sd`; translucent and rough translucent sample about `-N` inside the sampler (do not negate yourself).
   `pdf == 0` or `eval == 0` ends the path with the hit's emission. In the `LOBE_DIFFUSE` case K advances by one
   (`K ← K + 1`) as in smallpaint mode even though the draw does not read it; say so in a comment citing SPEC §4.
3. Doctests: smallpaint mode bit-identical to `main` for a stored table over the seven types; cycles mode: each type's
   direction and colour equal the Cycles sampler called in the test (exact) with `rand` from SPEC §4's formula; K advances by
   one for the diffuse-kind types and by zero for velvet and glossy toon; `k_consumed` is equal in both modes for a fixed
   scene.
4. Statistical test (slow): a white furnace as V1X-GLOSSY's, `max_depth` 2 and Cycles' Max Bounces 1; one sphere each:
   Sheen (roughness 0.3 and 0.7), Velvet, Diffuse Toon, Glossy Toon, Translucent (on a thin plane in front of a light
   panel), Oren-Nayar (roughness 0.5). Keys: each sphere's eroded mask mean; n = 8 seeds at 256 passes against 8 Cycles
   seeds at 512 (Clamp 0); `compare_ensembles` at alpha 0.01 with the power guard; no key rejected; `bounce = smallpaint`
   rejected on at least one. Fix the scene first. Quote the runtime and ratios.
5. Look (report only, D9): the lag profile `S(l)`, l in {1, 2, 4, 8, 16}, on the Sheen r 0.3 sphere against an iid control.
6. Mutations (scratch copies; each fails): K not advanced for an Oren-Nayar lobe in cycles mode; the sampler's `pdf` ignored
   (colour = weight / p_k · eval); `F` applied to the direction (steering); velvet advancing K; smallpaint branch changed.
7. `make.sh check test-blender blender-it vendor-check audit`.

## Acceptance

1. All targets exit 0; parity unchanged. 2. Doctests pass; mutants fail. 3. The slow test passes (no key rejected for
cycles; one rejected for smallpaint). 4. Gate green for the committed HEAD.

## Prerequisites

V1X-GLOSSY; `steward: SPEC §4`.

## Commit

`V1X-SHEENTOON: Cycles-sampled sheen, velvet, toon, translucent and Oren-Nayar in bounce = cycles (SPEC §4, D4)`.
