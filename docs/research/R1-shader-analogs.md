# R1 — Painterly analogs of Cycles' shaders (exploratory study, 2026-11-04)

Micah asked (2026-11-04) for subagents to "look at each shader and propose and test painterly analogs". Eight Claude
Haiku researchers each took one family: glossy, transmission, sheen/toon/diffuse roughness, subsurface, hair, volume,
special (holdout, portal, EEVEE-only nodes) and textures. For each closure, a researcher:
- read Cycles v5.2.2's closure;
- proposed analogs driven by Painterly's sequence counter K and spiral frame F;
- tested them numerically against Cycles' closure formulas (furnace and directional-albedo expectations, and row-chain
  stroke statistics).

One Haiku verifier per family re-ran the tests and tried to refute each claim.

This is **exploratory**: nothing was pre-registered, and the scripts live in the session scratchpad, not the
repository. Its use is to scope `V1X-BOUNCE` and `V1X-NODES` and to list the SPEC decisions. Any analog that goes into the
product goes through a pre-registered experiment and a card first.

## Cross-cutting results

1. **Cycles-consistent sampling works for every family tested.** Feed Cycles' own sampler (or a proposal of known pdf)
   with `frac(vdc(K) + shift_d)`, where each dimension d has its own Cranley-Patterson shift per (pass, depth), shared
   by all pixels. Weight by eval/pdf. The result matches Cycles' closure expectation:
   - glossy GGX, metallic and Principled specular: 0.9994–1.0015 over 36 cells;
   - Ashikhmin-Shirley: 0.9997–1.0007;
   - rough glass and refraction: 0.9998–1.0009, measured against Cycles' sampler on its support;
   - translucent, Lambert, Oren-Nayar, diffuse toon, sheen and velvet: within ±2σ;
   - hair reflection and transmission: matches Cycles' masked estimator.

   Reason: for fixed K, independent uniform shifts make each sample uniform on the torus, so every pixel's estimate is
   unbiased. Neighbouring pixels share the shifts, so their errors stay correlated.
2. **`u1 = u2` is biased for every closure.** A single shared value, or one shift for both dimensions, restricts the
   directions to a curve:
   - the 1D full-sphere diffuse reaches 0.926 on a test integrand;
   - glossy shows −4.3% and a diagonal bias;
   - the transmission control gives χ² ≈ 1.7·10⁵.

   So the Cycles-consistent mode needs a second dimension: independent shifts per dimension, base 3, or a hashed u2.
   `V1X-BOUNCE`'s prototype already shifts each dimension independently, and experiment 015 tests exactly that.
3. **Smallpaint's diffuse brightness depends on the spiral frame.** `E[cost] = 1 + N·F·E[s]`, with `E[s] = (≈−0.05,
   ≈0.10, 0.5)` in spiral coordinates. That is 1.50 when the spiral pole is N, 0.95 when it is perpendicular, and 1.37
   at 37°. So the "1.5×" of SPEC §6's units note is a special case. Surfaces facing different ways are brightened by
   different amounts, which is what the Cornell box showed.
4. **Strokes and exactness pull against each other, measurably.**
   - Direction-level lag-1 correlations along a row are negative for every variant (−0.78 for smallpaint's curve,
     −0.28 to −0.55 with shifts, about 0 for iid).
   - The smallpaint look is a lag-2^k block structure.
   - The shift weakens it: lag-16 correlation drops from 0.99 to 0.82.

   A stroke acceptance statistic must be defined at the radiance level, in a render. Experiment 015's H4 is a first one.
5. **Today's coarse mapping (`collect.h:62-95`) has visible errors**, measured as white-furnace ratio to Cycles:
   - rough glossy and metal render as perfect mirrors: up to 1.45× at r = 0.7; Ashikhmin up to 1.92×;
   - the Principled specular layer loses its grazing rim: 0.09× at μ = 0.15;
   - velvet and glossy toon render as chrome;
   - rough glass renders as smooth glass;
   - Principled's specular layer is added on top, where Cycles layers it (diffuse × (1 − specular albedo),
     `svm/closure.h:467`).

## Per family: recommendation (verifier's verdict)

| Family | Recommendation | Verdict |
|---|---|---|
| Glossy, Metallic, Principled specular | A new microfacet lobe: spiral-disk VNDF (`r = √u1, φ = 2πu2`; with u1 = u2 a Fermat spiral), weight F·(1+λI)/(1+λI+λO). Cycles mode exact. Smooth (r ≤ 0.1) stays mirror-like. Beckmann and multiscatter GGX untested. | stands (label: Fermat, not Archimedean) |
| Principled layering | Follow Cycles' albedo layering or keep the additive mixture: changes the diffuse, needs a SPEC §6 decision. | stands |
| Translucent | Flipped-normal cosine bounce (V1X machinery). Exact. Low cost. | stands |
| Rough Glass / Refraction | VNDF with Fresnel choice (one stateless choice draw). Exact against Cycles' sampler on its support. Weak strokes (−0.02 to −0.05). A look-first variant (smallpaint-style, 1.03–1.6× energy) exists. | weakened (justification restated; strokes weak but significant) |
| Transparent | Keep Cycles' handling. Cycles counts transparent bounces separately (`path_state.h:120-126`); Painterly counts them in `max_depth`. | stands |
| Sheen, Velvet, Toon | Native lobes that call Cycles' eval/sample (exact, lose the spiral) for velvet and glossy toon (chrome today); the cosine bounce for diffuse toon and sheen. A look-first sheen is +28% to +57% biased. | stands |
| Oren-Nayar diffuse | The cosine bounce plus Cycles' Oren-Nayar weight (≤ 6% shape effect). | stands |
| Subsurface | Keep the diffuse fallback (mean preserved in Cycles mode; only blur lost). Later: a Burley disk probe (teleport vertex, a probe ray). Random walk out of scope without volume vertices. | stands / weakened (per-hit weight 2 under Cycles' 3-axis MIS; mean still exact) |
| Hair | A hair lobe (tangent from dPdv), exact in Cycles mode, after Painterly renders curves at all (it skips them today). Chiang with 3 dimensions. | stands |
| Volume | Keep dropping volume closures on surfaces, but a volume-only material should pass through (transparent), not render black. Slab volumes need distance sampling (SPEC §2). | weakened (pass-through, not black; HG expectation restated: phase functions carry no cosine) |
| Holdout, EEVEE-only nodes | Holdout as film alpha; EEVEE Specular black and Shader to RGB as Cycles does. SPEC decision. | stands |
| Ray Portal | Deterministic pass-through lobe with its own bounce budget. | stands |
| Textures | Keep Cycles' exact evaluation (no RNG in the SVM). Optional mean-preserving `texture_jitter` along the chain. Bump is a silent no-op today: implement with an explicit filter-width knob, or warn. | stands |

## SPEC decisions this raises (for Micah and Opus)

1. A second sample dimension in the Cycles-consistent mode (mandatory; the smallpaint mode stays bit-identical).
2. A microfacet lobe kind, and Fresnel evaluated per direction rather than F0 only.
3. Principled layering: additive (today) or Cycles' albedo layering.
4. Native lobes that call Cycles' eval/sample for shaped closures (velvet, toon, sheen), and whether the spiral frame
   must steer them.
5. Transparent bounces counted separately from `max_depth`.
6. A volume-only material passes through instead of rendering black.
7. Holdout and alpha in the film.
8. Bump: implement with a filter-width knob, or warn.
9. A radiance-level stroke statistic as the look's acceptance criterion.
10. Later scope: hair curves, slab volumes, the subsurface probe, multiscatter GGX tables.

## Sources

Per-family reports, verifications, scripts and outputs are kept on the development machine, git-ignored, under
`.cache/research/R1-shader-analogs/<family>/`: `REPORT.md` holds the report and its verification, scripts sit beside
it, and the verifier's checks are under `verify/`. Re-run a script with `.venv/bin/python` from its directory.
