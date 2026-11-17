# Experiment 020: ghost point and spot lights against Cycles

Status: exploratory, with pre-stated hypotheses. A pilot of two scenes was rendered before the grid (see Hypothesis).
Its world was wrong, and the grid was re-rendered after the fix; the decisions below are the ones `measure.py` makes on
the grid as committed.

## Background

SPEC §6 (units `blender`, the default) gives a point or spot light a ghost sphere (SPEC §5) with emission
`color · energy · 2^exposure · emission_scale`, multiplied by Blender's radiance factor for the light type. For a
normalized sphere light of radius r that factor is `1 / (4π² r²)`, so the sphere's radiance is `P / (4π² r²)`
(`src/blender/addon/sync/light.py:98-119`, `point_radiance_factor`; `_emission` at `:383-406`). Cycles gives the same
radiance (`intern/cycles/scene/light.cpp:133-145`). The SPEC's bullet "independent of radius" describes
`smallpaint` units, where the factor is absent (SPEC §6).

Painterly's ghost sphere is intersected with smallpaint's quadratic, which assumes `|d| = 1`
(`src/painterly/kernel/geom/analytic.h:55-66`, SPEC §5). The bounce direction is `d = N + F s` with no normalization
at the default `alpha = 0` (`src/painterly/kernel/closure/bounce.h:52-66`; SPEC §4). `|d|` is then about `√2` to `2`
(`|d|² = 2 + 2 N·Fs`), so the ghost quadratic describes a sphere displaced from the true one: for `|d| = L` it hits the
sphere centred at `o + L²(c − o)` with radius `L·sqrt((L² − 1)|o − c|² + r²)` (SPEC §5). The exact quadratic
(`ghost_lights` off, SPEC §5, `analytic.h` `SPHERE_EXACT`) does not have this displacement.

The spot falloff is applied to the sphere's emission (`src/painterly/kernel/integrator/path.h:112-117`,
`src/painterly/kernel/film/data_passes.h:72-73`). Its argument is the sphere normal `normalize(P − c)` from the true
centre (`src/painterly/kernel/geom/analytic.h:100-106`, `painterly_analytic_normal`), and the cone is
`src/painterly/kernel/light/spot.h:35-50`, Blender's smoothstep with blend `(1 − cos half) · blend`. The cone's axis and
half angle come from `src/blender/addon/sync/light.py:280-291`. Cycles' spot attenuation is the same smoothstep
(`intern/cycles/kernel/light/spot.h:28-31`, `scene/light.cpp:177-190`).

Question: how far are Painterly's point and spot lights from Cycles', and is a spot that lights nothing a bug or the
SPEC's rule?

## Hypothesis

Each hypothesis states its derivation. The rule of each is in `measure.py`.

- **H1 (radius, both bounce modes).** For point lights, the ratio `R = mean(Painterly) / mean(Cycles)` at radius 0.1
  divided by R at radius 0.5 is `(0.5 / 0.1)² = 25` at each distance, for each bounce mode, within 20 to 30.
  Derivation: Cycles' irradiance from a sphere is `P/(4π d²)`, independent of r (`L · π (r/d)²` with `L = P/(4π² r²)`).
  Painterly's emission is the same radiance `P/(4π² r²)`, and its ghost hit fraction depends on r only through the `r²`
  term added to `(L² − 1)|o − c|²` (SPEC §5), which barely changes between r = 0.1 and r = 0.5. So Painterly's irradiance
  scales as `1/r²`, and so does `R`. Rule: all six cells (three distances, two bounce modes) in [20, 30].
- **H2 (point magnitude).** `R > 10` for every radius-0.1 point cell (three distances, two bounce modes). Derivation: the
  ghost of `|d| ≠ 1` intercepts far more bounce rays than the true sphere, which subtends `(1 − cos θ)/2 ≈ r²/(4d²)` of
  directions (about 0.1 % at `d = 2`, `r = 0.1`). At the same radiance, Painterly's hit fraction is then orders of magnitude
  above Cycles' geometric fraction. Rule: all six cells above 10.
- **H3 (spot, the SPEC rule darkens the square).** At spot heights 1 and 2, the fraction of hits with non-zero falloff is
  below 0.2, and the falloff at the receiver direction `normalize(o − c)` (the counterfactual) gives a larger mean than the
  SPEC rule `normalize(P − c)`. Derivation: a numerical probe of the ghost quadratic and the falloff with the bounce
  directions (`|d| ≈ 1.7`, hits displaced), run before the grid. Most hits land where `normalize(P − c)` is outside the
  cone, so their falloff is zero.
- **H4 (the code follows the SPEC rule).** With the smallpaint bounce, the measured window mean of the spot scenes is within
  [0.8, 1.25] of the trace model's prediction with the SPEC rule, and not of the receiver-direction counterfactual.
  Derivation: the code reading in Background. A refusal means the match tolerance fails; it does not by itself mean the code
  departs from the SPEC.
- **H4b (the same check with the cycles bounce).** As H4 with `bounce = cycles`. Derivation: the cycles bounce's
  directions are uniform on the sphere and so frame-invariant in law (`bounce.h:107-137`), so the model's only free
  ingredients are the ghost and the falloff. This is the decisive test of the falloff rule.
- **H5 (radius 0).** A point light of radius 0 gives Painterly exactly 0 in the window. Derivation: SPEC §6, and
  `point_radiance_factor` returns None for a zero area, so the light is skipped with a warning (`_emission`, `:400-405`).
- **H6 (exact quadratic, point lights).** With ghost lights off, the cycles bounce matches Cycles on the radius-0.1 point
  lights, ratio in [0.8, 1.25] at each distance. Derivation: with the exact sphere the only error left is the estimator's.
  The cycles bounce's ray directions are `normalize(N + s)` for `s` uniform on the sphere, whose density is `cos/π`
  (experiment 015's argument), so its estimate of the Lambert integral is unbiased with weight `albedo`.
- **H7 (exact quadratic, spot lights).** As H6 for the spot lights. Derivation: the falloff of an exact sphere is at the
  true normal `normalize(P − c)`, which for a sphere facing the receiver is the direction from the centre to the receiver,
  so the same argument should give a ratio near 1.

Derivation order. The model in `trace_spot.py` and the SPEC-rule analysis were written from the SPEC and the code above.
A pilot of two scenes (`s_h2` and `p_r0.1_h2`) was rendered with a default world that both engines read as grey 0.05. The
world was then made black, and the grid was rendered after that. H1's form was set after the pilot, from
`point_radiance_factor`: the pilot's point-light values were far above what the smallpaint-units reading of the SPEC gives.
The pilot's numbers are not used in Results.

## Method

**Scenes** (`build_scenes.py`, Blender 5.2.2, built from nothing). A diffuse grey plane (Diffuse BSDF, colour 0.5) of size
2.4 m at z = 0, under an orthographic camera at z = 10 looking straight down, with ortho scale 2.4, so the plane fills the
image. The world is black: its Background node is set to black with strength 0 (a new world carries a grey 0.05
Background, which both engines read; see Deviations). One light per scene, at `x = 0.9` and height `h ∈ {1, 2, 4}` m:
- point lights of power 100 W and radius `r ∈ {0, 0.1, 0.5}` m (`shadow_soft_size`);
- spot lights of 100 W and radius 0.1 m, with `spot_size` 45° and `spot_blend` 0.15 (Blender's defaults), aimed at
  `(−0.4, 0, 0)`.

The light's disc lies outside the measurement window, which is `x ∈ [−1.1, 0.3]`, `y ∈ [−1, 1]` (4480 pixels of the 96 × 96
image). Painterly's ghost sphere is visible to camera rays, so the window must exclude it.

**Cycles** (`render_cycles.py`): CPU, 256 samples, box filter of width 1 px, no denoising, no clamping, Standard view
transform with exposure 0 and gamma 1, float32 EXR. Seeds 1 to 3. The scenes contain no other light or bounce source.

**Painterly** (`render_painterly.py`, the extension built from this checkout and installed in a fresh profile):
`output_mode = scene_linear`, exposure 1, `chain = row`, 64 passes, `units = blender` (the default), and the defaults of
`max_depth` (20), `emission_gain` (2), `diffuse_gain` (1) and `alpha` (0). Each scene at seeds 1 to 3, for both bounce modes
(`smallpaint`, `cycles`), with `ghost_lights` on and off.

**Statistic.** The window mean over the 4480 pixels and the RGB channels (the plane is grey). `R = mean over seeds of
Painterly / mean over seeds of Cycles`, with the per-seed range in `results.json`.

**Model** (`trace_spot.py`, numpy, the project's Python). An independent numerical model of one diffuse bounce into the
ghost light, written from the formulas above and not a call into the core. Per window pixel, 4000 directions:
- smallpaint: `s = (cos φ √(1 − u²), sin φ √(1 − u²), u)` with `φ = 2πu` and `u` uniform (`u2 = u1`, SPEC §2), the
  camera spiral frame `M_s→cam` (`(s_y, −s_x, s_z)`, SPEC §1), `d = N + Fs` unnormalized, cost `1 + s_z`;
- cycles: `s` uniform on the sphere, `d = N + Fs`, cost 1.

The estimate per pixel is `albedo · E[cost · 1{hit} · P/(4π² r²) · f]`, with `f` the spot falloff at `normalize(P − c)`
(`f = 1` for points). The hit test is the ghost quadratic on the unnormalized `d`. The model also gives the counterfactual
at `normalize(o − c)`, the hit fraction, the fraction of hits with non-zero falloff, the mean `|d|` of the hits, the frame
and `u2` variants, a unit-direction counterfactual (`|d| = 1`, the true sphere), and the expected fraction of window pixels
whose output is exactly zero.

**Decision rules** (`measure.py`): as stated under Hypothesis. A verdict is "supported" if every cell passes, "refuted" if
none does, and "undecided" otherwise.

**Deviations.** The first world was a new Blender world, which carries a grey 0.05 Background that both engines read. The
pilot and the first grid used it; the grid was then re-rendered with a black Background (`build_scenes.py`), and the
pilot's numbers are not reported. The brief's spot "lit square" and its 13 and 254 are not reproduced in these geometries
(Results, Conclusion).

**Run.** `bash experiments/020-2026-11-17-ghost-lights-vs-cycles/run.sh`, after `make extension` (host `make.sh`). The
whole run takes about two minutes. Outputs: `out/` (git-ignored: scenes, EXRs, `.npy`, `trace.json`), and `results.json`.

## Results

Window means (the mean of the 4480 window pixels over three seeds). `R` is Painterly over Cycles. The last two columns are
measured over the model's prediction for the same bounce, with ghost lights on. Per-seed values and ranges are in
`results.json`.

| scene | Cycles | Painterly smallpaint | R smallpaint | Painterly cycles | R cycles | m/p smallpaint | m/p cycles |
|---|---|---|---|---|---|---|---|
| p_r0_h1 | 0.2826 | 0.000 | 0.0 | 0.000 | 0.0 | 0.000 | 0.000 |
| p_r0_h2 | 0.1745 | 0.000 | 0.0 | 0.000 | 0.0 | 0.000 | 0.000 |
| p_r0_h4 | 0.0658 | 0.000 | 0.0 | 0.000 | 0.0 | 0.000 | 0.000 |
| p_r0.1_h1 | 0.2814 | 106.28 | 377.7 | 36.76 | 130.6 | 1.238 | 0.985 |
| p_r0.1_h2 | 0.1742 | 166.25 | 954.4 | 50.70 | 291.0 | 1.069 | 0.983 |
| p_r0.1_h4 | 0.0657 | 207.85 | 3162 | 59.16 | 900.1 | 1.118 | 0.994 |
| p_r0.5_h1 | 0.2555 | 4.524 | 17.7 | 1.581 | 6.19 | 1.218 | 0.987 |
| p_r0.5_h2 | 0.1672 | 6.735 | 40.3 | 2.081 | 12.4 | 1.063 | 0.984 |
| p_r0.5_h4 | 0.0649 | 8.298 | 127.9 | 2.383 | 36.7 | 1.115 | 0.995 |
| s_h1 (spot) | 0.1583 | 6.769 | 42.8 | 2.644 | 16.7 | 1.228 | 0.956 |
| s_h2 (spot) | 0.1506 | 15.706 | 104.3 | 6.674 | 44.3 | 0.932 | 0.976 |
| s_h4 (spot) | 0.0657 | 16.214 | 246.7 | 10.391 | 158.1 | 0.770 | 1.006 |

The Cycles seed means agree to within 0.1 % at each scene.

**Decisions** (`results.json`, `decisions`):

| hypothesis | verdict | the numbers |
|---|---|---|
| H1 radius, ratio of ratios in [20, 30] | supported | smallpaint 21.3, 23.7, 24.7; cycles 21.1, 23.4, 24.5 (h = 1, 2, 4) |
| H2 point R > 10 at r = 0.1 | supported | 131 to 3162 in all six cells |
| H3 spot falloff mostly zero at h = 1, 2 | supported | non-zero-falloff fraction of hits 0.078 (h = 1) and 0.134 (h = 2); receiver-direction counterfactual 49 and 136 against the SPEC rule's 5.5 and 16.8 (model) |
| H4 SPEC-rule match, smallpaint, [0.8, 1.25] | refuted | measured / SPEC rule 1.23, 0.93, 0.77; measured / receiver direction 0.14, 0.12, 0.09. The h = 4 cell misses the lower bound; the other two are inside it |
| H4b SPEC-rule match, cycles bounce | supported | measured / SPEC rule 0.956, 0.976, 1.006 |
| H5 radius 0 is exactly 0 | supported | 0.000 in all three cells, both bounce modes |
| H6 ghost off, point, cycles bounce, [0.8, 1.25] | supported | 0.946, 0.962, 0.995 (r = 0.1); 1.066, 1.015, 1.056 (r = 0.5, not a rule cell) |
| H7 ghost off, spot, cycles bounce, [0.8, 1.25] | refuted | 0.232, 0.171, 0.135 |

Other numbers the Conclusion uses:
- **Ghost hit fraction (model, r = 0.1).** Smallpaint: 0.485, 0.818, 0.969 at `h = 1, 2, 4`. Cycles bounce: 0.295, 0.407,
  0.470. The mean `|d|` of the hits is 1.66 to 1.73.
- **Unit-direction counterfactual** (`|d| = 1`, r = 0.1, smallpaint, the same model): hit fraction 0.031 and 0.016 at h = 1
  and 2, and no hit at h = 4 in about 1.8 × 10⁷ directions. The window mean falls from 85.8 and 155.6 to 0.48 and 0.53 (ghost
  on). The measured Painterly values at h = 1 and 2 are 106 and 166.
- **Zero pixels, smallpaint, spot.** The fraction of window pixels whose 64-pass output is exactly zero is 0.704, 0.277 and
  0.301 at `h = 1, 2, 4`. The shifted-grid model (64 directions, one per pass, with a per-pixel offset) predicts 0.651, 0.093
  and 0.046. It reproduces the zeros at h = 1 and does not at h = 2 and 4.
- **Ghost off, smallpaint, point r = 0.1:** R = 1.73, 3.14 and 0.000 at h = 1, 2, 4. At h = 4 no pass hits the exact sphere in
  the window.

The brief's spot observation ("the lit square at 0.0 in Painterly, 0.243 in Cycles") is not reproduced as a window mean:
here Painterly's spot window mean is 6.8 against Cycles' 0.158 at h = 1. The zero is per pixel: 70 % of the window pixels at
h = 1 are exactly zero in Painterly, where Cycles has 0.10 to 0.6.

## Conclusion

**Magnitude.** On the default units (`blender`), Painterly's point and spot lights are brighter than Cycles' by a factor of
18 to 3162 on the grid with the smallpaint bounce, and by 6 to 900 with the cycles bounce. The ratio grows as `1/r²` (H1).
It also grows with distance, because Cycles' window mean falls with distance while Painterly's ghost keeps intercepting most
rays (H2).

The mechanism is the ghost's hit probability, not its radiance. Each ghost sphere has Cycles' radiance `P/(4π² r²)`, so the
emission is right (`light.py:98-119`). The error is the hit probability. With `alpha = 0` the bounce direction is not
normalized (`bounce.h:64`), `|d|` is about 1.7, and the ghost quadratic places the sphere far from the true one. The ghost
then intercepts 0.5 to 0.97 of smallpaint's rays and 0.3 to 0.5 of the cycles bounce's, where the true sphere takes 0.03 to
0.5 %. Normalizing the directions cuts the window mean by a factor of 180 to 290 (the unit-direction counterfactual). With
the exact quadratic (`ghost_lights` off), the cycles bounce matches Cycles to within about 5 % on point lights (H6). The
smallpaint bounce is 1.7 to 3.1 times Cycles with the exact quadratic, plausibly from its non-cosine weighting (SPEC §4;
experiment 014 reports 1.3 to 1.9 for diffuse bounces). At distance 4 it finds no hit in 64 passes.

**Spot.** The code follows SPEC §5. The falloff is evaluated at `normalize(P − prim.a)` (`path.h:115-116`,
`data_passes.h:72-73`, `analytic.h:100-106`), with the axis and cone of `light.py:280-291` and the smoothstep of
`spot.h:35-50`. With the cycles bounce, Painterly matches the SPEC-rule model to within 5 % (H4b), and the
receiver-direction counterfactual is 6 to 8 times too large. So the SPEC's rule darkens the lit square, and the code is not
a bug against the SPEC. The darkness comes from displaced ghost hits, for which `normalize(P − c)` falls outside the cone for
most of them (8 % and 13 % of hits have a non-zero falloff at h = 1 and 2). The SPEC rule itself is open to question: for an
exact sphere, `normalize(P − c)` is the direction to the receiver, but for a displaced ghost it is not, and that is the
difference the counterfactual measures. Whether to amend SPEC §5 is for Opus; this experiment does not propose a text.

**Two unresolved points.**
- Exact spheres with spot lights (H7, refuted). Painterly is 0.14 to 0.23 of Cycles, against 0.95 to 0.99 for points. On every
  25th window point, the exact-sphere model's falloff-weighted hits give `0.00034 × 253 × 0.5 ≈ 0.043` at h = 1, consistent with
  the render's window mean of 0.037, so Painterly's exact-sphere spot is what SPEC §5 says. The gap to Cycles therefore lies in
  the falloff term, where the two should agree (both evaluate the cone at the direction from the centre towards the
  receiver). Cycles' spot sampling takes a sphere branch when `spot.is_sphere` is set (`intern/cycles/kernel/light/spot.h:60-75`)
  and a disc branch otherwise (`:108-120`). I did not check which branch a Blender 5.2 spot takes, so this is not resolved.
- The smallpaint bounce differs from the model by 0.77 to 1.24 (H4), and the zero-pixel fraction at h = 2 and 4 is not
  reproduced by the shifted-grid model. The cycles bounce agrees with the model within 5 %, so the residual is in the
  smallpaint direction set (its `u1` and `u2` sequence), not in the ghost or the falloff. Not resolved here.

**Brief's numbers.** The brief's 254 (point, r = 0.1, 100 W) and 13 (another scene) are not reproduced. The grid gives 378 at
h = 1 and 954 at h = 2 for r = 0.1, and 18 to 128 for r = 0.5. The 253 that the brief quotes is Cycles' sphere radiance
`P/(4π² r²)`, which is a radiance and not a ratio, so the 254 is not that number either.

**For Opus.** (1) Ghost lights intercept far more rays than their true sphere, because `|d| ≠ 1` (SPEC §4 with `alpha = 0`,
and the displacement in SPEC §5). Intersecting lights with the exact quadratic in `blender` units would remove most of the
point-light error (H6). (2) The SPEC's spot rule at `normalize(P − c)` is correct for exact spheres and wrong for displaced
ghosts; any amendment is Opus's. (3) The two unresolved points above.
