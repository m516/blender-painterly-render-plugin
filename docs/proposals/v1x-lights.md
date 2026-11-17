# Point and spot lights in `bounce = cycles` (decision page for Micah)

Drafted 2026-11-17 by Sonnet, from experiment 020 (`experiments/020-2026-11-17-ghost-lights-vs-cycles/README.md`,
`results.json`), SPEC §5 and §6, and Cycles 5.2.2 (`.cache/vendor/blender-v5.2.2/intern/cycles`). Docs only: no engine
code and no SPEC edit. Any option below that changes SPEC §5, §6 or §6 line 251 is a SPEC amendment for you to approve.

## What is wrong, in four lines

1. Point and spot lights are too bright, by 6x to 900x with `bounce = cycles` and 18x to 3162x with `smallpaint`
   (experiment 020, Results table; r = 0.1 points: 131 / 291 / 900 with `cycles` at heights 1 / 2 / 4).
2. The emission is right. It is Cycles' sphere radiance `P / (4 pi^2 r^2)` (`src/blender/addon/sync/light.py:98-119`,
   `:383-406`; Cycles `scene/light.cpp:133-145`). The excess is the ghost's hit probability: the bounce direction is
   not normalised (`src/painterly/kernel/closure/bounce.h:52-66`), so |d| is about 1.7 and the ghost quadratic
   (`src/painterly/kernel/geom/analytic.h:55-66`, SPEC §5) hits a displaced, larger sphere. It catches 0.30-0.47
   of `cycles`-bounce rays (0.49-0.97 of `smallpaint`'s) where the true sphere catches 0.03-0.5 %.
3. With `ghost_lights` off and `bounce = cycles`, points match Cycles within 5 % (ratios 0.946, 0.962, 0.995 at
   r = 0.1; H6). Spots do not: 0.232, 0.171, 0.135 (H7, refuted).
4. A radius-0 point renders exactly 0 (H5). Painterly has no light sampling (SPEC §6 line 251), so a light is only found
   when a bounce ray happens to hit its sphere, and a zero-radius sphere is never hit.

## Why spots stay at 0.14-0.23x with exact spheres (settled by reading Cycles)

Experiment 020 left this open (Conclusion, "Two unresolved points"). The answer is in Cycles' kernel.

- **Cycles evaluates the cone at the ray direction, not at the sphere normal.** For a ray that hits a spot light,
  `spot_light_eval_from_intersection` computes `spot_light_to_local(kg, klight, -ray_D)` and applies the smoothstep to
  that (`kernel/light/spot.h:243-246`). `-ray_D` is the direction from the light towards the shading point, so it is
  (to within the sphere's small angular size) the direction from the centre to the receiver. The sampled path does the
  same with `-ls->D` (`spot.h:100-102` for a sphere, `:133-134` for the disc branch), and the explicit-connection path
  likewise at `:200-202`. The sphere normal `normalize(P - co)` is used in Cycles only as `Ng` (the light's emission
  normal and its UV, `kernel/light/light.h:472`, `spot.h:119`, `:188`), never as the cone's argument.
- **Painterly and SPEC §5 evaluate it at the sphere normal** (`src/painterly/kernel/integrator/path.h:112-117`,
  `analytic.h:100-106`, SPEC §5 "Blender" bullet). On an exact sphere seen from distance d, the visible cap's normals
  spread over almost a hemisphere (up to `acos(r/d)`, about 84-87 degrees from the receiver direction at r = 0.1), while
  the cone is 45 degrees wide and offset from the receiver direction. Most hits therefore land where the normal is outside
  the cone and read zero.
- **A quick check supports this, not an experiment.** I re-ran the exact-sphere hit statistics in numpy (`bounce = cycles`
  directions, the experiment's geometry, 8 window points per height, 4 x 10^5 rays each; scratch only, not committed).
  The ratio (cone at sphere normal) / (cone at ray direction) is 0.169, 0.140, 0.136 at heights 1, 2, 4. Measured
  Painterly / Cycles is 0.232, 0.171, 0.135. The match is close (0.80x to 1.37x of my numbers; I did not model the
  `smallpaint` bounce or the window average exactly), and it removes the need for any other explanation. Cycles'
  spot cone also goes to 0 only past the blend edge (smoothstep at `spot.h:30`), so almost all window points are lit in Cycles.
- **Not verified.** Cycles' `is_sphere` is `!(light.mode & LA_USE_SOFT_FALLOFF)` (`intern/cycles/blender/light.cpp:24`). I
  could not read Blender's default for that flag in this vendor tree (no `makesrna`), so I do not know whether the
  experiment's lights were spheres or oriented discs in Cycles. The cone rule is the same in both branches
  (`spot.h:134`, `:245`), so the conclusion above holds either way; the point-light match (H6) says the two shapes differ little here.

## Options

**1. Keep ghost lights everywhere (the smallpaint look).** Document that point and spot lights do not match Cycles'
brightness (SPEC §6 line 325 already says so for inverse-square falloff) and mention the 6x-3162x range and the
radius-0 black. No engine change, SPEC §5 stays. *Cost: 1 card (docs, a user-visible warning for r = 0).* Painterly
stays faithful to smallpaint and to the old reference scene. It stays unusable for matching a Cycles scene: you tune
power by eye per light, per radius, per distance.

**2. In `bounce = cycles`, default `ghost_lights` off and evaluate the spot cone as Cycles does.**
Exact spheres (the code exists: `analytic.h` `SPHERE_EXACT`, SPEC §5) plus the cone evaluated at `-d` (the ray direction)
instead of the normal, in `bounce = cycles` only. Points with r > 0 then match Cycles within about 5 % (H6); spots should
follow, by the check above (to be measured by a new experiment, not claimed). `smallpaint` mode is untouched and
bit-identical. r = 0 stays black, with a clear warning at sync (today the warning exists only for the unit
conversion, `light.py:400-405`). *Cost: about 3 cards* (kernel cone argument behind a mode flag; sync default and the
setting's UI text; SPEC §5/§6 amendment; a golden-style comparison against Cycles on the 12 experiment scenes).
Still noisy: at r = 0.1, d = 4 the true sphere is hit by about 0.05 % of rays, so 64 passes see it a few times, and
you get speckle. That is a look-and-noise problem, not a bias.

**3. Option 2 plus Cycles-style light sampling (next-event estimation with MIS) in `bounce = cycles`.**
At each diffuse vertex, sample a light point (sphere cone as in `kernel/light/point.h:34-60`, spot as `spot.h:60-120`),
trace a shadow ray, and combine with the bounce-hit estimate by the power or balance heuristic. Radius-0 lights and small
lights then render as in Cycles, with far less noise. *Cost: about 8-10 cards* (light distribution and pdfs in the core
for point, spot, area and sun; shadow rays through transparency and ghost spheres; MIS weights on emission hits; new
random-number purposes; SPEC amendments; Cycles-parity tests for each light type; an experiment).
What it changes in the painterly look: SPEC §6 line 251 ("no next-event estimation, no MIS") is dropped for this mode.
Direct light stops being found only by the chained bounce, so the stroke-like, sparse, structured noise of smallpaint's
light finding is replaced by Cycles' smooth direct light (indirect light stays as painterly as today). K accounting
(SPEC §2/§4): in `bounce = cycles` the uniforms already come from hashed purposes, not the running K
(`PURPOSE_CLOSURE`, `PURPOSE_BOUNCE_SHIFT`, SPEC lines 64-66), so a new light-sample purpose should not shift any
existing draw, but it must be checked; `smallpaint` mode keeps the K counter and is not touched. Risk: it is a second
estimator inside a project whose point is smallpaint's estimator, and it makes `bounce = cycles` a different renderer, not
a re-weighted one.

**4. Fix the cause in `smallpaint` mode too: normalise ghost-light directions (`|d| = 1`) but keep the ghost quadratic.**
The data say the whole excess is `|d| != 1` (normalising cuts the window mean 180-290x, the "unit-direction
counterfactual"). But with |d| = 1 the ghost is the exact sphere, so this is Option 2 for `smallpaint`: it does not match
Cycles there either (1.7-3.1x with exact spheres, and no hit at all at h = 4 in 64 passes), and it ends the smallpaint look
of its lights. *Cost: about 2 cards.* I list it because it shows `smallpaint` cannot be rescued by a one-line fix; I do not recommend it.

## Recommendation

**Option 2, with Option 3 left as a later card once you have seen Option 2's noise on your own scenes.** Option 2 is
about a third the size of Option 3, fixes the 6x-3162x brightness error for every r > 0 light (and the spots' 4-7x darkness)
without touching `smallpaint` or the K accounting, and its only defect, radius 0 and speckle, is the same one every
bounce-only renderer has; Option 3 is the right end state for Cycles parity but changes the renderer's character, so it
should be your call after you can look at Option 2.

## What I need from you

- Option 1, 2, 3 or 4 (or 2 now, 3 later).
- If 2 or 3: approve the SPEC amendment (§5 "Blender" bullet: cone at the ray direction in `bounce = cycles`; §6: the
  `ghost_lights` default per bounce mode; for 3, line 251).
- Whether r = 0 should warn and stay black (Option 2) or silently become a tiny radius (I advise the warning).
