# V1X-GLOSSY: Cycles-sampled glossy closures in `bounce = cycles` (D1, D2)

Planned 2026-11-16 by Sonnet for a Haiku worker, from `burst/v1x-closures:docs/tasks/V1X/CLOSURES-glossy.md` (Opus's rulings
adopted: D1 option (a), D2 option (c), multiscatter GGX with it). Estimate: 6 hours, about 500 lines changed. If it runs
long, commit after step 5 with the doctests and mark the slow test UNVERIFIED.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md.

## Goal

In `bounce = cycles`, a glossy-family lobe from a node material is sampled by the vendored Cycles sampler of its closure,
with the uniforms of SPEC §4's cycles-mode draw (D1, three dimensions of `PURPOSE_BOUNCE_SHIFT`). Its vertex colour is
`(sc->weight / p_k) · eval / pdf`. This covers the Glossy BSDF (GGX, Beckmann, Ashikhmin-Shirley, multiscatter GGX) and
Principled's metallic, specular and coat layers. Rough glossy and rough metal stop rendering as mirrors (experiment R1:
furnace ratios up to 1.45, Ashikhmin 1.92; Principled grazing rim 0.09).

This card builds the machinery that V1X-TRANSMISSION and V1X-SHEENTOON reuse: a closure index on each SVM lobe, the
selection probability returned with the lobe, and the three-dimension draw helper.

`bounce = smallpaint` stays bit-identical: oracle, T5.4 and every golden pass unchanged.

## Read first

- `docs/decisions/V1X-closures.md` findings 1-5, D1, D2, D3; SPEC §4 as amended (S4-1: "The cycles-mode draw for every
  lobe", "Cycles-sampled lobes"), §6 (S6-2, S6-3).
- `docs/tasks/V1X/BOUNCE-cycles-consistent-bounce.md` and its landed commit (`git log --grep V1X-BOUNCE`): the `k_f`
  and shift helpers.
- `src/painterly/kernel/svm/collect.h` (the F0 tint at lines 96-127 and 196-199), `src/painterly/kernel/closure/lobe.h`
  (`painterly_select_lobe`, as V1X-SELECT leaves it), `src/painterly/kernel/closure/bounce.h`
  (`painterly_cycles_bounce`, `painterly_bounce_base`), `src/painterly/kernel/sample/sampler.h`,
  `src/painterly/kernel/svm/hit_material.h`, `src/painterly/kernel/integrator/path.h`.
- Cycles (`$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`): `kernel/closure/bsdf_microfacet.h:778-924`
  (`bsdf_microfacet_sample`), `:1106-1136` (GGX entry points with `energy_scale`), `:1171-1208` (Beckmann),
  `kernel/closure/bsdf_ashikhmin_shirley.h:128-200`, `kernel/closure/bsdf.h:173-331` (the dispatch: do not call
  `bsdf_sample`, D2), `kernel/integrator/surface_shader.h:973-994` (`eval * sc->weight`), `kernel/integrator/shade_surface.h:596-597`.
- Experiment R1 evidence: `$MAIN/.cache/research/R1-shader-analogs/glossy/REPORT.md` (analog A is this sampler).

## Create / Modify

- Create: `src/painterly/kernel/closure/cycles_sampled.h` (`painterly_cycles_sampled(type)`, the set, and
  `painterly_sample_cycles_closure(...)` dispatching to the per-closure samplers), `src/test/test_cycles_sampled.cpp`,
  `tests/blender_it/test_cycles_glossy.py` (slow).
- Modify: `src/painterly/kernel/svm/collect.h` (`int closure[MAX_CLOSURE]` in `PainterlySvmMaterial`: the closure index
  per lobe), `src/painterly/kernel/closure/lobe.h` (`painterly_select_lobe` also returns the chosen index and `p_k`, with
  unchanged arithmetic), `src/painterly/kernel/sample/sampler.h` (a helper `painterly_cycles_uniform(dim, ...)` for
  dimensions 0-2, used by the diffuse bounce too so there is one implementation), `src/painterly/kernel/closure/bounce.h`
  (the diffuse bounce calls the helper; same bits), `src/painterly/kernel/integrator/path.h` (the `LOBE_MIRROR` case),
  `src/test/CMakeLists.txt`, `src/test/test_path.cpp` (selection doctests' call sites).
- Do not touch: `src/painterly/kernel/types.h`, `src/blender/_painterly.pyi` (CONTRACT: D2 needs no new lobe kind or
  socket; if you find you need one, stop and report), `third_party/`, `src/app/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): `git log --oneline --grep 'V1X-BOUNCE\|V1X-SELECT\|V1X-BACKFACE'`; `grep -n "PURPOSE_BOUNCE_SHIFT\|bounce" src/painterly/kernel/types.h`;
   the current signatures of `painterly_select_lobe`, `painterly_hit_material`, `painterly_svm_shader_setup`; how
   `hit_material.h` obtains the `KernelGlobals` for `svm_eval_nodes` (the Cycles samplers need the same one for
   `microfacet_fresnel` and the tables); SPEC §4's adopted paragraphs verbatim.
2. Selection-probability check. For every `MicrofacetFresnel` type, say whether the selection weight can be 0 while
   Cycles' eval is non-zero (f0 = 0 with f90 > 0, for example). With R5's sample weight in `bounce = cycles` the selection
   weight is the lobe's `weight` channel mean. A lobe never chosen is a bias. If such a case is reachable from a Blender
   node, stop and report it with the node settings. Do not change the selection rule on your own.
3. Back faces are Cycles' already (V1X-BACKFACE): `sd->N` and `sd->Ng` are flipped and `SD_BACKFACING` is set, which Cycles'
   samplers need (`cos_NI <= 0` is rejected, `bsdf_microfacet.h:793-797`). Confirm by quoting a doctest of that card.
4. Sampling. In the `LOBE_MIRROR` case, when `p.bounce == cycles`, the lobe came from an SVM closure and
   `painterly_cycles_sampled(sc->type)`:
   - `rand = (u1, u2, u3)` from the helper, with `k_f` and `depth` as in §4;
   - call the per-closure sampler with `Ng = sd->Ng`; set `ray.d = wo` (double); record `VERTEX_TINT` with the colour
     `(sc->weight / p_k) · eval / pdf`, each channel computed in double from the float results;
   - `pdf == 0` or `eval == 0`: `VERTEX_END` with the hit's emission;
   - K is not advanced (a `LOBE_MIRROR` lobe does not advance it in smallpaint mode either).

   A glossy closure outside the set (velvet, glossy toon: V1X-SHEENTOON; hair) keeps today's mirror until its card. Name
   every constant. There should be none beyond Cycles'.
5. Doctests (`test_cycles_sampled.cpp`):
   - `bounce = smallpaint`: a fixed table (GGX r 0.3, Principled metallic, Principled specular, front and back face)
     gives the same direction, colour and K as at `main` (bit equality; store the table from `main` first);
   - `bounce = cycles`: for a closure set up by the vendored SVM (reuse the scene builders of
     `src/test/test_cycles_svm_closures.cpp`), the direction and colour equal those of the Cycles sampler called in the
     test with `rand` computed from SPEC §4's formula (exact equality), and `*K` is unchanged;
   - dimension 2: u3 uses shift index 2 (a closure whose result depends on `rand.z`: call a GGX glass sampler directly);
   - `painterly_select_lobe`'s returned `p_k` times the returned weight equals the collected weight (exact), and its choice
     is bit-identical to `main` in smallpaint mode.
6. Statistical test (`tests/blender_it/test_cycles_glossy.py`, `@pytest.mark.slow`): a white furnace (a constant white
   world), `max_depth` 2 and Cycles' Max Bounces 1 (one reflection, then the world), one sphere per material: Glossy
   GGX at r in {0.1, 0.3, 0.7}, Multiscatter GGX r 0.7, Beckmann r 0.3, Ashikhmin-Shirley r 0.3, Principled metallic 1 at
   r 0.5, Principled dielectric (metallic 0) at r 0.5. Keys: each sphere's eroded object-id mask mean. Run
   `bounce = cycles` n = 8 seeds at 256 passes against 8 Cycles seeds at 512 samples (Clamp 0, default filter), compared
   with `compare_ensembles` at alpha 0.01 (its power guard must pass). Assert no key is rejected, and that
   `bounce = smallpaint` is rejected on at least one key. Fix the scene before the first run and do not tune it after.
   Quote the runtime and every key's ratio.
7. Look (report only, no assertion; D9): the lag profile `S(l)` for l in {1, 2, 4, 8, 16} on the GGX r 0.3 sphere,
   `bounce = cycles` against an iid control (`analysis/painterly_analysis/metrics.py:noise_corrected_lag`), 16 renders each
   at 64 passes.
8. Mutations (scratch copies; each must fail a test; report the first failing check): the F0 tint reapplied on top of
   eval; u3 sharing the u1 shift; colour `sc->weight / p_k` (eval/pdf dropped); K advanced at a glossy vertex; any bit of
   the smallpaint branch changed; the back-face flip removed in the test's setup.
9. `make.sh check test-blender blender-it vendor-check audit`; oracle, T5.4 and goldens unchanged.

## Acceptance

1. `check`, `test-blender`, `blender-it` exit 0; `vendor-check`; audit PASS; oracle parity unchanged.
2. The doctests pass and each mutant fails one.
3. The slow test passes: no key rejected for `bounce = cycles`, at least one rejected for `bounce = smallpaint`.
4. No CONTRACT file is changed; `git diff --stat` lists only the Create/Modify paths.
5. Gate green for the committed HEAD (`gate.sh <worktree> check test-blender vendor-check audit blender-it`).

## Prerequisites

`steward: SPEC §4`, `steward: SPEC §6` (S2-2, S4-1, S6-2, S6-3); V1X-SELECT (the selection weight and `p_k`);
V1X-BACKFACE (Cycles' back-face convention).

## Commit

`V1X-GLOSSY: Cycles-sampled glossy closures in bounce = cycles (SPEC §4, D1, D2)`, with the step 2 table, the mutant
table, the slow test's ratios and runtime, and step 7's lag profile.

## Results (glossy2, 2026-11-17, on 642e936's code)

Run by the glossy2 worker. No code changed in this pass: lint was clean on the tree as committed.

- Lint: `make.sh build lint` exit 0 (ruff check, ruff format, clang-format). The compiler warnings are not lint.
- C++: `painterly_tests`, whole binary, 288/288 test cases, 150837/150837 assertions (54 s).
- Step 2 (selection-probability table): not completed. Open question below.
- Mutants (scratch apply, build, run, restore with cmp equal; each mutant run from a fresh build):

| # | Mutant | First failing check |
|---|---|---|
| 1 | F0 tint reapplied: `eval *= sc->weight` | test_cycles_sampled.cpp:286-288 (exact colour), 192 failed assertions |
| 2 | u3 uses shift 0 | test_cycles_sampled.cpp:197 (`got.z == want.z`), 69 failed |
| 3 | colour `sc->weight / p_k` (eval/pdf dropped) | test_cycles_sampled.cpp:286-288, 192 failed |
| 4 | K advanced at a glossy vertex | test_svm_path.cpp:799 (`draws == 0`), the only failure |
| 5 | smallpaint mirror colour times 0.9999999999 | no C++ doctest fails; tests/core/test_oracle_parity.py: 49 of 52 cases fail (bit-exact) |
| 6 | back-face flip removed in the test setup (N = +Z, wi = -Z) | test_cycles_sampled.cpp:294 (`shader_successes > 0`), 3 failed |

- Step 3, slow Blender tests (`extension` and `reference-blend` built first, 31 s):
  - test_cycles_select.py, xfail removed: FAILED in 13 s. Key sphere.mean rejected, p = 0.00295 (min attainable 1.55e-4). Painterly mean 0.368793, Cycles mean 0.368874 (ratio 0.99978). Variance ratio Painterly over Cycles 159.5 (per-seed means).
  - test_cycles_glossy.py: FAILED in 27 s. Furnace grid: bounce = cycles rejected on all 8 keys, p = 1.55e-4 each, ratio of means 0.975 to 0.993. bounce = smallpaint rejected on 7 of 8 (ashikhmin.r0.3 p = 0.237). Lag-profile test raised ValueError at lag 16: pair mask empty for the GGX r0.3 sphere (mask 164 px, 200 x 200).
- Step 4, D9 lag profile of GGX r 0.3, bounce = cycles, 16 renders at 64 passes (from the surviving lag renders, computed with the test's own helpers in a scratch script, not by the test):

| lag | S(l) cycles | S(l) iid control |
|---|---|---|
| 1 | 0.2053 | -0.0045 |
| 2 | -0.0276 | 0.0499 |
| 4 | -0.0798 | 0.3281 |
| 8 | -0.1242 | 0.0377 |
| 16 | undefined (no pixel pairs in the mask) | |

- Step 5, bit-equality: `tests/core/test_oracle_parity.py` 52/52 on the committed code, and 52/52 on d3a6921's painterly sources (base).

Open questions for the coordinator:

1. test_cycles_select.py and test_cycles_glossy.py fail as above. The xfail is not re-added, per the burst brief. The card's acceptance 3 is not met.
2. Lag 16 cannot be evaluated on the GGX r 0.3 sphere mask at this resolution. The lag list or the scene needs a decision, not a tune.
3. Step 2 (not done): `painterly_svm_reflection_color` for GENERALIZED_SCHLICK returns `f0 * reflection_tint` (collect.h). With f0 = 0 and f90 > 0 the lobe weight is 0, so its selection weight is 0 while Cycles' eval can be non-zero at grazing angles. If a Principled node reaches that with another lobe present, the lobe is never chosen (a bias). Not checked by a run.
