# V1X-GLOSSY-FIXES: furnace bias, select test, lag profile, zero-f0 selection

Planned 2026-11-17 by Sonnet (glossyplan) for a Haiku worker, on `task/glossy` at 1692160
(`docs/tasks/V1X/CLOSURES-glossy.md`, Results section). Estimate: 4 hours, about 250 lines changed (tests mostly).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Do not edit `docs/spec.md` (write the amendment below into this
card's Results instead), `third_party/`, `src/blender/_painterly.pyi`, `src/painterly/kernel/types.h`.

All numbers below were measured on 1692160 with throwaway probes (scratch scripts that import the test module and override its
module constants; nothing committed). Probe scripts are not kept; each measurement says how to repeat it.

## Diagnosis

### A. The furnace-grid rejection is the scene, not the sampler (the multiscatter lead is refuted)

The lead hypothesis (multiscatter energy compensation missing) is wrong:

- Cycles applies it in the closure setup, `third_party/cycles/kernel/closure/bsdf_microfacet.h:432-484`
  (`microfacet_ggx_preserve_energy`, reads `kernel_data.tables.ggx_E` / `ggx_Eavg` at :445-446, stores
  `bsdf->energy_scale` at :469), and multiplies it into the sampled eval at :1113 and :1129 (`bsdf_microfacet_ggx_sample`).
  Painterly calls exactly that function, `src/painterly/kernel/closure/cycles_sampled.h:77-79`, with the SVM's
  `KernelGlobals` (tables uploaded, card T6.7). Measured: `multi_ggx.r0.7` alone in a scene: Painterly 0.99906, Cycles 0.99964
  (n = 16, sign-flip p = 0.46), while single-scatter `ggx.r0.7` is 0.6969 against Cycles 0.6974 (p = 0.41): the 30 % that
  single scatter loses is lost in both renderers and recovered in both by multiscatter.
- The real cause is the scene. The spheres are 5 units apart (`GRID_SPACING`). In `bounce = cycles` Painterly ends a
  reflection that hits a neighbour sphere with that sphere's emission (0). Cycles does not: with Max Bounces 1 the ray from
  the glossy sphere to the neighbour is bounce 1, and the neighbour's vertex still gets direct light from the world
  (`$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/kernel/integrator/shade_surface.h:319-325`, called at :854 before the
  bounce limit ends the path). So the Cycles sphere is brighter by the neighbours' solid angle. The module docstring's claim
  (`tests/blender_it/test_cycles_glossy.py:17-19`, "a reflection that hits a neighbour ends there in both renderers") is false.
  The deficit scales with the neighbour solid angle, about 1/spacing^2 (ratio of means, bounce = cycles over Cycles):

  | key | spacing 5 (as committed) | spacing 10 | spacing 20 |
  |---|---|---|---|
  | ggx.r0.1 | 0.9887 | 0.9959 | 0.9985 |
  | ggx.r0.7 | 0.9765 | 0.9926 | 0.9985 |
  | principled.metal.r0.5 | 0.9753 | 0.9901 | 0.9998 |
  | ashikhmin.r0.3 | 0.9808 | 0.9941 | 0.9980 |

  (Spacing s with `GRID_VIEW = 4 s` and `RESOLUTION = 40 s`, so a sphere keeps its pixel size; 8 seeds.) At spacing 20 five
  keys are still rejected: the residual neighbour term is small but the Cycles ensemble is nearly noise-free (per-seed sd about
  4e-6), so any such term is detectable. Distance cannot fix it; only removing the neighbours can.
- Fix: one sphere per scene. Each material gets its own `furnace-<key>.blend` and `labels-<key>.blend`, `GRID_COLUMNS = 1`,
  `GRID_VIEW = 4.0`, `RESOLUTION = 200` (a sphere of 100 px diameter, 50 px per unit). Measured, bounce = cycles against
  Cycles, 16 seeds each at 256 passes and 512 samples, sign-flip about the Cycles mean (see B):

  | key | Painterly mean | Cycles mean | ratio | p (sign-flip) |
  |---|---|---|---|---|
  | ggx.r0.1 | 0.999814 | 0.999812 | 1.000002 | 0.21 |
  | ggx.r0.3 | 0.982731 | 0.982678 | 1.000054 | 0.085 |
  | ggx.r0.7 | 0.696895 | 0.697355 | 0.99934 | 0.41 |
  | multi_ggx.r0.7 | 0.999059 | 0.999639 | 0.99942 | 0.46 |
  | beckmann.r0.3 | 0.999814 | 0.999793 | 1.000021 | 3.1e-5 (rejected) |
  | ashikhmin.r0.3 | 0.938738 | 0.938538 | 1.000214 | 0.105 |
  | principled.metal.r0.5 | 1.000122 | 1.000024 | 1.000097 | 0.53 |
  | principled.dielectric.r0.5 | 0.998895 | 0.998901 | 0.99999 | 0.84 |

  Painterly with `bounce = smallpaint` is rejected on all 8 (p = 3.1e-5 each), so the "at least one rejected" assertion
  holds with a wide margin. Only Beckmann is rejected; see E.

### B. test_cycles_select.py: the test is miscalibrated for unequal variances, not an implementation fault

Measured with the 8 seeds of the test: Painterly mean 0.3687931 (sd 6.9e-5), Cycles mean 0.3688735 (sd 5.4e-6), variance
ratio 159.5 (the Cycles ensemble is nearly noise-free: NEE and MIS on a constant world). `compare_ensembles` ->
`permutation_pvalue` (`analysis/painterly_analysis/ensemble.py:62-120`) is exact under exchangeability (equal
distributions). With unequal variances its level is not alpha. Simulated (1500 draws, n = 8 and 8, exact enumeration, null
true, nominal 0.01): false-reject rate 0.0127 at equal variance, 0.025 at a standard-deviation ratio of 12.6 (the measured
ratio), 0.029 at ratio 50. So p = 0.00295 is not evidence of a fault.

Evidence that the means agree: the same scene with n = 8, 16, 32, 64 seeds per side gives permutation p = 0.003, 0.135,
0.017, 0.066 and mean differences of -8.0e-5 (n = 8) and -2.4e-5 (n = 64), against a per-seed Painterly sd of about 1e-4. No trend toward
rejection as n grows (the n = 64 result is 1.9 standard errors).

Criterion: `ensemble.sign_flip_pvalue(painterly_per_seed - mean(cycles_per_seed), "two-sided")`, Holm-corrected with
`ensemble.holm`, at the same alpha 0.01. Cycles' ensemble mean is the reference value: valid when the Cycles per-seed
variance is small against Painterly's, which holds on every scene of both tests (sd ratios from 2.5 to 600; the Cycles side is
NEE-assisted). Simulated null level of this test (n = 16, Cycles side 16 draws): 0.0087 at ratio 12.6, 0.0147 at ratio 2.5,
0.012 at ratio 5; at ratio 1 it is anticonservative (0.058), which no scene here has. Repeat the simulation in a scratch
script and put the numbers in the commit message. No new tolerance is introduced. Rejected alternatives:
`prediction_interval` (valid but its width is about 3.5 sd, a tenth of the power) and a Welch test (not in `ensemble.py`;
do not add one). The n = 8 sign-flip p on the select scene is 0.0156 (passes), at n = 16 0.14.

Use n = 16 seeds per side (`ENSEMBLE_SIZE = 16`) in both tests: the exact sign-flip enumeration has minimum two-sided p =
2/2^n = 3.1e-5, which clears Holm's first threshold alpha/8 = 0.00125 (at n = 8 it is 0.0078, which cannot reject any key of
the 8-key family: the power guard below would raise). n = 16 is chosen from the power guard, not from the observed p.
Cost: Painterly 16 renders at 256 passes about 6 s; Cycles 16 at 512 samples about 6 s.

### C. Lag profile: the card's D9 needs a sphere wide enough for lag 16

`metrics.noise_corrected_lag` pairs pixels (p, p + lag) that are both in the mask. The grid sphere is 20 px across at
`RESOLUTION = 200` with `GRID_VIEW = 20` (10 px per unit); after the 3-pixel erosion the mask is 164 px and no pair 16 px
apart fits (this is the ValueError at lag 16). D9 (`docs/decisions/V1X-closures.md:400-433`) asks for lags {1, 2, 4, 8, 16}
over "eroded surface masks", so the mask must be wider than 16 + 2 x 3 px. The single-sphere scene of A has a 100 px
sphere (94 px after erosion): measured, the profile runs at all five lags (bounce = cycles, 16 renders at 64 passes, two
groups of 8): S(1) = 0.73, S(2) = 0.51, S(4) = 0.27, S(8) = 0.18, S(16) = 0.095.

The control of the committed test is ill-posed: two independent `standard_normal` images share no structure, so
`noise_corrected_lag` divides two noise covariances (S = 2.96, 0.17, -1.46, 0.51, 0.25 at the five lags) and reads as
noise. D9 names Cycles as the null ("Cycles. Not applicable: Cycles has no stroke structure. Its iid sampler is the null",
:419-420). The control must therefore be Cycles' own renders of the same scene: 16 renders at 64 samples, split 8 and 8,
the same mask, the same high-pass and the same lags.

### D. The zero-f0 selection bias is real and large (reachable from a node)

`collect.h:122-125` gives a GENERALIZED_SCHLICK lobe the weight `f0 * reflection_tint` (Principled specular), and
`painterly_choose_lobe` (`lobe.h:94-150`) selects by the channel mean of that tinted weight. Cycles' Principled sets
`fresnel->f90 = one_spectrum()` (`third_party/cycles/kernel/svm/closure.h:453-454`) and `f0 = f0 * specular_tint`, so a
Principled BSDF with Specular Tint black (and Specular IOR Level 0.5, so eta != 1 and the lobe exists, :428-437) has
f0 = 0 and a grazing reflection of `mix(f0, f90, s)` that the sampler can return. Its Cycles selection weight is
`sc->sample_weight`, the channel mean of the weight times the albedo estimate (`alloc.h:55-66`,
`bsdf_microfacet.h:973`, `bsdf_microfacet_estimate_albedo` at :487-575, which uses `mix(f0, f90, s)` from the tables), which
is positive. Painterly's p_k = 0, so the lobe is never chosen and its energy is lost.

Measured (single white Principled sphere, metallic 0, roughness 0.3, Specular Tint (0, 0, 0), white furnace, mask erosion 1,
resolution 400, 16 seeds): Painterly 0.96216, Cycles 0.99954, ratio 0.9626 (sign-flip p = 3.1e-5). With the default tint
(1, 1, 1) the same scene gives ratio 1.00004 (p = 0.30). A Specular IOR Level of 0 is not affected: it makes eta = 1 and
Cycles creates no specular lobe (`closure.h:429-437`, :437 condition).

The selection rule is SPEC §6's, which the V1X-SELECT card pinned to "the channel mean of the lobe weight". Painterly's
lobe weight carries the F0 tint (`collect.h:96-130`) that the cycles-sampled colour does not use (the colour is
`sc->weight / p_k * eval / pdf`, `cycles_sampled.h:121-124`), so the tint in the selection is a vestige. Any strictly positive
selection weight is unbiased because the colour divides by the same p_k; Cycles' own is `sc->sample_weight`.

### E. Residual, unexplained: Painterly is 2e-5 to 4e-5 (relative) above Cycles on Beckmann and GGX r0.3

In the single-sphere scene, Beckmann r 0.3: Painterly 0.999814, Cycles 0.999793, difference +2.1e-5, rejected
at every pass count tried; GGX r 0.3: +5.3e-5 at 256 passes, +3.7e-5 at 4096 passes (sign-flip p = 9e-4 there):

| passes | Beckmann P - C | Beckmann sd P | GGX r0.3 P - C |
|---|---|---|---|
| 64 | +2.5e-5 | 1.7e-5 | +7.5e-5 |
| 256 | +2.1e-5 | 8.7e-6 | +5.3e-5 |
| 1024 | +2.1e-5 | 4.6e-6 | +3.6e-5 |
| 4096 | +2.1e-5 | 1.8e-6 | +3.7e-5 |

The offset does not shrink with passes (so it is a bias, not noise) and does not depend on the erosion (3, 10 or 20
iterations give the same means to 1e-10, so it is not the pixel filter at the silhouette). The sampler is not the cause by
construction: the doctests assert Painterly's colour equals the vendored Cycles sampler's, exactly. The multiscatter and
Fresnel handling are not the cause (A, D). Candidates, in the order to test them (step 6):

1. Cycles itself: its image mixes NEE (eval-based) and BSDF sampling (sampler-based) by MIS, so if the vendored sampler and
   eval of Beckmann/GGX disagree by about 2e-5 in the integral, Cycles' mean is a blend and Painterly's (pure sampling) is not.
2. Painterly's ray after the bounce (origin offset, the sampled `wo` going below the geometric surface of the 64 x 32
   tessellated sphere: Cycles rejects `dot(wo, Ng) <= 0` inside the sampler, our call passes `sd->Ng`).
3. The world radiance value for a ray that leaves the scene (Painterly's background exactly 1.0 in the working space?).

## Steps for the Haiku worker

Order: 1 (D, the only engine change), then the tests (2 to 5), then 6. Commit after step 4 if time is short, marking the
slow tests UNVERIFIED in the commit body.

1. D, the engine fix. Selection weight of an SVM lobe in `bounce = cycles` is its closure's `sc->sample_weight`.
   - `src/painterly/kernel/svm/collect.h`: store, per lobe, `double select_weight[MAX_CLOSURE]` in `PainterlySvmMaterial`
     (next to `closure[]`): `double(sd->closure[i].sample_weight)` for each collected closure. Check that
     `sc->sample_weight` is still the SVM's value after `painterly_svm_collect` runs (no code writes it after the setup).
   - `src/painterly/kernel/closure/lobe.h`: `painterly_choose_lobe` gets an optional `const double *select_weights`
     (default `nullptr`). With `nullptr` the arithmetic is the current one, bit for bit. With a pointer and
     `bounce == BOUNCE_CYCLES`, `s_k = select_weights[k]` replaces `painterly_select_weight(bounce, lobes[k].weight)` in all
     three places (total, cumulative search, `p`). The `total == 0` uniform branch is unchanged.
   - `src/painterly/kernel/integrator/path.h:127`: pass `material->select_weight` only when the hit's material is a node
     material and `p.bounce == cycles`; constant materials and smallpaint pass `nullptr`.
   - Proposed SPEC §6 amendment (put it in this card's Results section; do not edit `docs/spec.md`): "In `bounce = cycles`
     the selection weight of a lobe that comes from a node-material closure is that closure's `sample_weight` as the SVM
     leaves it (the channel mean of its non-negative weight times the albedo estimate of the microfacet setup,
     `kernel/closure/alloc.h:55-66`, `bsdf_microfacet.h:934-1043`), so p_k = sample_weight_k / sum_j sample_weight_j, as
     Cycles' closure selection. A lobe with f0 = 0 and f90 > 0 keeps a positive probability."
   - Also run the V1X-SELECT doctests (`src/test/test_path.cpp` selection cases, `test_svm_path.cpp`): any that use an SVM
     material and expected `lobe.weight` means need their expectation changed to `sc->sample_weight` means; list each in the
     commit message. Smallpaint-mode expectations must not change.
   If a doctest outside selection fails for a reason you cannot trace to this change, stop and report; do not weaken it.
2. Doctests (`src/test/test_cycles_sampled.cpp` or a new case in `test_cycles_svm_closures.cpp`, reusing the scene builders):
   - A Principled setup with Specular Tint 0 (metallic 0, roughness 0.3, base colour white): the collected material has a
     GGX lobe (`painterly_cycles_sampled(type)`), `lobe.weight` of its `f0 * tint` form is 0, `select_weight` of it is > 0,
     and `painterly_choose_lobe` returns it for `u` just below 1 with `p_k = s_spec / (s_diffuse + s_spec)` (exact).
   - `p_k * returned weight == lobe weight` (exact) for the cycles path with `select_weights`; and with `nullptr` the choice
     and the weight equal those at 1692160 (bit equality on a fixed table of 64 `u` values).
   - Smallpaint: `tests/core/test_oracle_parity.py` 52/52 unchanged.
3. `tests/blender_it/test_cycles_select.py` (B): a function `decide(painterly_keys, cycles_keys, keys, alpha)` that, per key,
   computes `ensemble.sign_flip_pvalue(np.array([k[key] for k in painterly_keys]) - np.mean([k[key] for k in cycles_keys]),
   "two-sided")`, runs `ensemble.holm(pvalues, alpha)`, and raises `ValueError` when `2 / 2**n > alpha / len(keys)`
   (the power guard; `n = len(painterly_keys)`), returning a `ensemble.Comparison` (`pvalues`, `rejected`,
   `min_attainable_p = 2 / 2**n`). `ENSEMBLE_SIZE = 16`. Replace the `compare_ensembles` call; keep the printed report
   (variance ratio included) and the single `assert not rejected`. The test file's docstring states: the Cycles ensemble
   is nearly noise-free (variance ratio 160 measured), so it is the reference value; the permutation test of
   `compare_ensembles` is exact only under exchangeability (simulated level 2.5 % at this variance ratio). Keep ALPHA = 0.01.
4. `tests/blender_it/test_cycles_glossy.py` (A, C, D):
   - One scene per material: change `GRID_SCRIPT` to write `furnace-<key>.blend` and `labels-<key>.blend` for each material
     (it receives one material, `GRID_COLUMNS = 1`, `GRID_VIEW = 4.0`, `RESOLUTION = 200`; keep `GRID_SPACING` out). The
     mask is the whole frame's lit region of the emission copy, eroded 3 times. Loop the 8 materials in one test,
     one `extension install-file` for all. Correct the docstring (the neighbour claim).
   - Add a ninth material: `("principled.tint0.r0.3", "principled", {"metallic": 0.0, "roughness": 0.3,
     "specular_tint": 0.0})`; `principled_material` sets `inputs["Specular Tint"]` to (t, t, t, 1) when the parameter is
     given (default 1 for the others, leaving them as they are). It must fail at 1692160 (measured ratio 0.9626) and pass
     after step 1.
   - Decision: the `decide` function of step 3 (import it from `test_cycles_select.py` through the existing `select`
     module handle), n = 16, keys = the 9 materials (Holm threshold 0.01/9 = 0.0011; min p 3.1e-5). Assertions as now:
     no key rejected for `bounce = cycles`; `bounce = smallpaint` rejected on at least one key (measured: all 8 of the
     original keys, p = 3.1e-5).
   - Lag profile (C): a separate test on its own scene (the GGX r 0.3 material alone, same settings, `RESOLUTION = 200`,
     `GRID_VIEW = 4`): Painterly `bounce = cycles` 16 renders at 64 passes; control = Cycles 16 renders at 64 samples
     (`select.CYCLES_RENDER_SCRIPT`, same mask, same `metrics.highpass` of channel 1, same lags); report both
     profiles, no assertion (D9 report only). Remove the `standard_normal` control. If the lag-16 pair mask is still empty
     raise with the pair count rather than guessing.
5. Run the slow tests (foreground, each alone, `BLENDER` exported as the Makefile does; read `$MAIN/.tmp/haiku/make.sh` for the
   environment, run after `make.sh extension reference-blend`): `test_cycles_select.py`, then `test_cycles_glossy.py`.
   Quote the runtime and every key's ratio and p. Expected: all keys pass except possibly Beckmann (E). If a key other than
   Beckmann is rejected, stop and diagnose before changing anything.
6. E, Beckmann (and GGX r0.3). Do not touch the key list or alpha to pass. Run the three candidates:
   1. Offline consistency of the vendored sampler against its own eval: in a scratch doctest (not committed) for Beckmann r 0.3
      at wi = N and at 45 degrees, compute (a) the mean of `weight * eval / pdf` over 2^24 iid uniform draws from the
      sampler and (b) the integral of `eval * cos(wo)` over the hemisphere by quadrature of `bsdf_microfacet_beckmann_eval`
      (`bsdf_microfacet.h:1171-1208`). A difference near 2e-5 is Cycles' own and the cause of E: report it, and ask Opus
      how the test should then compare (a key whose reference is Cycles' blended estimate cannot be tested to 1e-5; do not
      invent a tolerance).
   2. Count, in a scratch probe, the samples with `dot(wo, Ng) <= 0` or an early hit on the sphere itself for Beckmann at the
      sphere's pixels, and the vertex colour they carry.
   3. Read the background pixel value of both renders far from the sphere (exactly 1.0 in both?).
   Write the outcome into this card's Results section. If the cause is in Painterly, fix it and rerun step 5.
7. Mutants (scratch copies; each must fail a named check; report the first failing check):
   (a) selection by `lobe.weight` again in bounce = cycles (revert step 1): fails the step 2 doctest and, in the slow test,
   `principled.tint0.r0.3`; (b) `select_weights` also used in smallpaint mode: `tests/core/test_oracle_parity.py`;
   (c) `p` computed from `select_weights` but the colour divided by the lobe-weight `p`: the exact `p_k * weight` doctest;
   (d) `decide` using the one-sided p: a unit check of `decide` on a synthetic pair (add `tests/core/test_sign_flip_decide.py`
   if `decide` lives in an importable module; otherwise assert it inline in the slow test's setup); (e) the single-sphere scene
   regrouped back to a 4 x 2 grid (spacing 5): the slow glossy test fails (that is the committed state).
8. `make.sh build lint`, the C++ binary whole, `check`, `test-blender`; slow tests as step 5; `vendor-check`, `audit`; oracle,
   T5.4 and goldens unchanged.

## Acceptance

1. Both slow tests pass with ALPHA = 0.01 unchanged: `test_cycles_select.py` (key not rejected), and
   `test_cycles_glossy.py` (no key rejected for bounce = cycles, at least one rejected for bounce = smallpaint), or, if E
   is Cycles' own, every key but Beckmann passes and E's measurement is reported to Opus for a ruling (status
   UNVERIFIED for that part, nothing loosened).
2. The lag-profile test runs to the end at all five lags and prints Painterly and Cycles profiles.
3. Doctests and mutants as above; `bounce = smallpaint` bit-parity (oracle 52/52) unchanged.
4. No CONTRACT file changed; the SPEC amendment is in this card, not in `docs/spec.md`.
5. Gate green for the committed HEAD.

## Commit

`V1X-GLOSSY-FIXES: ...` with the mutant table, every slow test's ratios and p, runtimes, the lag profiles and the E outcome.

## Results (glossy3, Haiku worker, on the v1x merge 29edaa5)

Engine (step 1, D): `collect.h` stores `select_weight[k]` = the closure's `sample_weight` after the setup; `lobe.h`
`painterly_choose_lobe(..., select_weights = nullptr)` uses it in `bounce = cycles` only; `path.h` passes it for node
materials in cycles mode. SPEC §6 amendment: the SPEC steward commit abe46b5 (not edited here). All 376 doctests and
52/52 oracle parity pass unchanged; no existing expectation changed. Doctest added in `test_cycles_sampled.cpp`
("cycles selection: a Principled with black Specular Tint ..."): the glossy lobe has weight 0, select weight
1.05e-4 (positive, equal to `sample_weight`); p_k = s_k / total exact over 512 x 512 pixels; with `nullptr` the lobe
is never chosen.

Step 4 grid (A): the committed grid, unchanged, at Painterly max depth 2 (= Cycles Max Bounces 1, SPEC §6 S6-1c, so the
mapping already matched) rejected five of eight keys for `bounce = cycles` (p = 1.55e-4 each at 8 seeds; ratios
1.0006, 1.0008, 1.0025, 1.0012, 1.0016). Per the ruling, the single-sphere scenes were used (one scene per material,
`RESOLUTION = 200`, `GRID_VIEW = 4.0`).

Step 3 select (B): `ensemble.decide` (sign-flip about the Cycles mean, Holm, n = 16). Run in the foreground: 12.2 s,
p = 0.242, not rejected, variance ratio 453 at 16 seeds (159.5 at 8 seeds in the card's measurement).
Simulated null rejection rate of `decide` at alpha 0.01, n = 16, 1000 sims per ratio (`glossy3` scratch script):
sd ratio 1: 0.053; 2.5: 0.012; 5: 0.012; 12.6: 0.013.

Step 4 spheres (A, E): 9 keys, 16 seeds per side, foreground run 94 s. p-values and ratios (bounce = cycles):
ggx.r0.1 0.207 (1.000002); ggx.r0.3 0.085 (1.000054); ggx.r0.7 0.408 (0.999340); multi_ggx.r0.7 0.463 (0.999420);
beckmann.r0.3 3.05e-5 REJECTED (1.000021); ashikhmin.r0.3 0.105 (1.000214); principled.metal.r0.5 0.526 (1.000097);
principled.dielectric.r0.5 0.358 (1.000018); principled.tint0.r0.3 0.875 (0.999997). Painterly `bounce = smallpaint`
rejected on all 9 (p = 3.05e-5 each). The tint0 key passes after step 1 (it was ratio 0.9626 before).

Step 5 lag profile (C): runs to the end at all five lags, 5.8 s. S(l) Painterly bounce = cycles vs Cycles control
(lags 1, 2, 4, 8, 16): Painterly 0.732, 0.509, 0.274, 0.182, 0.095; Cycles 0.658, 0.468, 0.247, 0.177, 0.089.

E (step 6, Beckmann r 0.3): OPEN. Candidate 3 done: the background is exactly 1.0 in all three renders' corners and
the sphere centre is exactly 1.0 (not the cause). Candidates 1 (offline sampler vs eval quadrature) and 2 (samples with
dot(wo, Ng) <= 0) were not run in this pass. The Beckmann key (+2.1e-5 relative) is the only rejected key and is
reported for Opus's ruling; the key list and alpha are unchanged.

## Results (glossy4, Haiku worker, on 11e58d1)

E, step 6, candidates 1 to 3 (Beckmann r 0.3). Not committed: the offline probe was a scratch doctest in
`src/test/test_cycles_sampled.cpp`, removed before the commit. Its integrand is `eval` from
`bsdf_microfacet_beckmann_eval` (`bsdf_microfacet.h:1171-1177`), which already contains cos(wo) (it is
f_r * cos(wo) / (1 + lambda_I + lambda_O) * D/(4 cos_I)), so the directional albedo is the plain integral of
`eval` over the hemisphere, not of `eval * cos(wo)`. Sampler: `bsdf_microfacet_beckmann_sample` on a 2048 x 2048
midpoint grid of (u1, u2), rejected samples counted as 0 as the integrator does. Eval: 8000 x 512 midpoints on the
hemisphere. Ratio column is S(sampler) / I(eval) - 1; se is the sampler's standard error relative to I.

| theta_i (deg) | S sampler | I eval | rel | se | rejected (label NONE) |
|---|---|---|---|---|---|
| 0 to 50 (every 5) | 1.000000000 | 0.99999987 to 1.00000010 | within +-1.4e-7, no trend | 0 | 0 |
| 55 | 1.000000000 | 0.999998803 | +1.2e-6 | 0 | 0 |
| 60 | 0.999993940 | 0.999970405 | +2.35e-5 | 1.4e-7 | 0 |
| 65 | 0.999669729 | 0.999612192 | +5.76e-5 | 5.1e-6 | 0 |
| 70 | 0.996817902 | 0.996818823 | -9.2e-7 | 2.2e-5 | 0.147 % |
| 75 | 0.983567235 | 0.983566802 | +4.4e-7 | 5.3e-5 | 0.840 % |
| 80 | 0.947760793 | 0.948047766 | -3.0e-4 | 9.8e-5 | 2.93 % |
| 85 | 0.913459302 | 0.914078210 | -6.8e-4 | 1.3e-4 | 4.44 % |

Mechanism: the vendored Beckmann `lambda` (`bsdf_microfacet.h:610-611`) is exactly 0 when alpha^2 tan^2 < 0.39
(alpha = 0.3^2 = 0.09, so tan theta < 7 everywhere below 81.9 degrees), so the eval/pdf ratio is exactly 1 on
most samples (the per-sample sd printed as 0 up to 55 degrees). The mismatch comes from the VNDF sampler's
erf/inverse-erf approximations against the pdf and eval, which use the approximate lambda, and it appears where
the outgoing directions are grazing (55 to 65 degrees). Disc-weighted over the eroded mask (only theta up to 70
degrees: erosion of 3 px on a 100 px sphere leaves sin(theta) <= 0.94), the mean of rel is about +6e-6 (sign:
sampler above eval, the same sign as Painterly over Cycles). The whole-disc weighted value, theta up to 85, is
-1.2e-5, dominated by the rejected grazing samples. So the sampler/eval mismatch is real, has the sign of E, and is of
the order of E's 2.1e-5, but is concentrated at 55 to 65 degrees and is smaller on the eroded mask on average.

1b, rejected samples: the sampler returns LABEL_NONE when `(cos_NgO < 0) != do_refract` or `(cos_NO < 0) !=
do_refract` (`bsdf_microfacet.h:864-866`, reflection only here), so every accepted sample has dot(wo, Ng) > 0, and the
rejected ones carry no eval. Their share is 0 up to 65 degrees and grows to 4.4 % at 85 degrees. Painterly:
`painterly_cycles_sampled_bounce` returns false (`cycles_sampled.h:120`), the path ends with the hit emission
(0 in the furnace). Cycles: `shade_surface.h:935-938` terminates the path on LABEL_NONE. Both give zero, so the
rejection does not differ between the renderers.

Step 2 (ruling): the furnace world's `sampling_method` was set to NONE in the `SPHERE_SCRIPT` of
`test_cycles_glossy.py` (the saved blend reads `NONE`, Blender 5.2.2). The glossy test was then run once in
the foreground, alone: 102.5 s (Painterly bounce = cycles 31.8 s, bounce = smallpaint 27.7 s, Cycles 28.6 s).
Result: beckmann.r0.3 still rejected, p = 3.0518e-5, ratio 1.0000211. Every other key is unchanged to the
printed digits. The per-key values with NONE (bounce = cycles, 16 seeds, Holm over 9 keys, alpha 0.01):

| key | ratio | p |
|---|---|---|
| ggx.r0.1 | 1.0000021 | 0.20715 |
| ggx.r0.3 | 1.0000539 | 0.08466 |
| ggx.r0.7 | 0.9993402 | 0.40781 |
| multi_ggx.r0.7 | 0.9994204 | 0.46262 |
| beckmann.r0.3 | 1.0000211 | 3.0518e-5 (rejected) |
| ashikhmin.r0.3 | 1.0002135 | 0.10480 |
| principled.metal.r0.5 | 1.0000973 | 0.52551 |
| principled.dielectric.r0.5 | 1.0000185 | 0.35770 |
| principled.tint0.r0.3 | 0.9999974 | 0.87515 |

bounce = smallpaint rejected on all 9 keys (p = 3.0518e-5 each). The lag report ran and printed (it is not asserted):
S(1..16) Painterly 0.732, 0.509, 0.274, 0.182, 0.095; Cycles 0.658, 0.468, 0.247, 0.177, 0.089 (pixel pairs at lag 1
6930 per axis).

Why the ruling did not change the reference: a single seed of the Beckmann furnace rendered with
`sampling_method` AUTOMATIC and with NONE (512 samples, EXR, the same blend otherwise) is bit-identical (max |diff| =
0.0 over the image, mean 0.99919079). So the world's light sampling does not enter this scene's Cycles render, and
the MIS blend is not the source of E. The test's setting was reverted, so the committed reference is the one of
11e58d1. With the Cycles image equal to its BSDF-only estimate (the sampler mean S), Painterly and Cycles estimate
the same quantity, and the offline sampler/eval mismatch above cannot by itself produce the +2.1e-5. E stays open:
candidate 2 (Painterly's ray after the bounce: origin offset, the sampled wo against the faceted normal) and the
Cycles side's shading normal are not yet measured. Ruling requested from Opus: how the Beckmann key should be
compared, or whether E is a Painterly defect to find.

Step 3, selection pinned in smallpaint: a doctest in `src/test/test_cycles_sampled.cpp`, "smallpaint selection of a
node material: the Rec.709 luma of the lobe weight, never the closure sample_weight". The Principled with black
Specular Tint: the glossy lobe has weight 0 (luma 0) and a positive sample_weight; `painterly_choose_lobe` with
`select_weight` passed in `bounce = smallpaint` gives p_k = luma_k / total exactly over 512 x 512 pixels, and never
chooses the glossy lobe. It passes at 1692160 + this commit (13 assertions in the filtered run).

Mutants (scratch edits, applied and reverted with git checkout; each file touched after the revert):
- (b) `painterly_lobe_select_weight` uses `select_weights` in smallpaint too (drop `&& bounce == BOUNCE_CYCLES`):
  the new smallpaint doctest fails at `test_cycles_sampled.cpp:502` (CHECK p_exact) and `:503` (CHECK glossy_never).
  The oracle parity test was not the discriminator: its materials pass `nullptr`.
- (c) the colour divided by a lobe-weight probability (`chosen.weight / (select(w_k) / sum select(w_j))`) while p is
  from select_weights: the cycles doctest fails at `test_cycles_sampled.cpp:420` (CHECK weight_exact).
- Not run in this pass: (a), (d), (e) of step 7.

Select test (step 5, unchanged): `tests/blender_it/test_cycles_select.py` passes in 14.1 s, p = 0.242157, not
rejected, variance ratio 453.3 (16 seeds, n = 16 sign-flip, Holm, alpha 0.01).

Verification of this commit: `make.sh build` (ok), the two slow tests above, the filtered doctests above. Not run:
`make.sh lint` on this tree, the full `check`, `test-blender`, `blender-it`, `vendor-check`, `audit` (the coordinator
gates the head).
