# Proposed SPEC amendments for the v1.x wave (for Opus to apply; `docs/spec.md` is not edited here)

Drafted 2026-11-16 by Sonnet from `docs/decisions/V1X-rulings-2026-11-16.md` and `docs/decisions/V1X-closures.md`.
Status: **proposed**. Each amendment below gives the exact current text of `docs/spec.md` at this branch's base
(`187f85a`) and the exact replacement. A mechanical check (the script that generated this file) found every current
text exactly once in `docs/spec.md`, so each can be applied as an exact string replacement. Apply them in the order
listed: they do not overlap, and the line numbers are those of the unamended file.

## Where each ruling lands

| Ruling | SPEC place | Amendment |
|---|---|---|
| R11 | §0 | S0-1 |
| D1 | §2 (the shift bullet), §4 (the draw paragraph) | S2-2, S4-1 |
| D2 | §4 (cycles-sampled lobes) | S4-1 |
| D4 | §4 (shaped closures; Opus's ruling overrides the memo's split) | S4-1 |
| D5 | §2 (closure hash), §6 (termination), §8 (knob row) | S2-1, S6-1, S8-1 |
| R5 | §6 (lobe selection) | S6-2 |
| D3, R1, R2, R3 | §6 (after "M6 evaluates Blender node graphs") | S6-3 |
| D6, D7, D8, D10 (M2) | §6 (Blender extras) | S6-4 |
| R8 | §7 (camera) | S7-1 |
| D7 (alpha, deferred) | §7 (film) | S7-2 |

The task text assigned D2, D4 and D5 to §4. D2 and D4 are in §4 here, because §4 holds the cycles-mode draw they call.
D5's termination rule is in §6 next to the `max_depth` bullet it modifies, with its knob in §8 and its hash argument in
§2.

Not SPEC changes: R4 (packed normals), R6 (colour rows; binding only, `docs/proposals/binding-revision-1.md`), R7 (the
preset writes scene-linear output and the Raw view: SPEC §8 already says a preset changes the view transform), R9
(geometry parity: the experiment and its card), R10 (binding), R12 (Camera Data outputs), D9 (the stroke statistic: the
memo says not to set a numeric threshold in SPEC), D3's constant fallback (unchanged).

## Questions the drafting raised (for Opus)

1. **K in cycles-sampled diffuse-category lobes (S4-1).** The text keeps `k_consumed` independent of `bounce`: a
   `LOBE_DIFFUSE` lobe advances K by one even when Cycles' own sampler (sheen, Oren-Nayar, translucent, diffuse toon)
   does not use K. The ruling for D4 says nothing about K. The alternative is no K advance for those lobes in
   `bounce = cycles`.
2. **Burley and diffuse ramp (S4-1).** D4 lists sheen, velvet, toon, translucent and Oren-Nayar. Other
   `CLOSURE_IS_BSDF_DIFFUSE` types (Burley, diffuse ramp) are not in the set and would use Lambert's draw. Say if they
   should join.
3. **Back-face IOR (S6-3).** The SVM now inverts a glass closure's IOR on back faces, and the collector must undo
   it with `1/ior`. In float32 `1/(1/x)` is not always `x`, so a back-face glass node scene may move by an ulp in
   `bounce = smallpaint`. No parity scene has a node material.
4. **Clip end (S7-1).** The ruling says "(clip_start, clip_end)" and "rays start at clip_start". The text also ends the
   ray at `clip_end` as Cycles does. If you want only the start, delete the `t_max` sentence and the card's step 4.
5. **Light Path in smallpaint mode (S6-3).** Counters follow Cycles whatever `bounce` says, although in
   `bounce = smallpaint` a transparent vertex also consumes `max_depth`.

## S0-1. §0 Terms, the `pass` row (R11)

Current text, `docs/spec.md` lines 12-12:

````markdown
| **pass** | One sample per pixel over the whole image. smallpaint's GUI port loops passes outermost (`painterly.cpp:282`). "pass" alone always means this sample pass; Blender's output layers are **render passes** (the combined render pass, the object_id buffer). |
````

Replacement:

````markdown
| **pass** | One sample per pixel over the whole image. smallpaint's GUI port loops passes outermost (`painterly.cpp:282`). "pass" alone always means this sample pass; Blender's output layers are **render passes** (the combined render pass, the object_id buffer, the data passes). The data passes (Depth, Position, Normal, Diffuse Color, Emission, Material Index) are taken, like the object_id buffer, from the unjittered primary hit; they never change the combined sums. |
````

## S2-1. §2 Random numbers, the `PURPOSE_CLOSURE` bullet (D5)

Current text, `docs/spec.md` lines 64-64:

````markdown
- `PURPOSE_CLOSURE = 3`: closure selection. (a,b,c) = (row, col, pass), depth = bounce depth.
````

Replacement:

````markdown
- `PURPOSE_CLOSURE = 3`: closure selection. (a,b,c) = (row, col, pass), depth = the vertex index: the bounce depth, and in `bounce = cycles` the sum `depth + transparent_depth` (§6, "Termination and hits").
````

## S2-2. §2 Random numbers, the `PURPOSE_BOUNCE_SHIFT` bullet (D1)

Current text, `docs/spec.md` lines 66-67:

````markdown
- `PURPOSE_BOUNCE_SHIFT = 5`: only when `bounce = cycles` (§4). (a,b,c) = (dimension, 0, pass), with dimension 0 for u1
  and 1 for u2; depth = bounce depth. Every pixel of a pass shares it.
````

Replacement:

````markdown
- `PURPOSE_BOUNCE_SHIFT = 5`: only when `bounce = cycles` (§4). (a,b,c) = (dimension, 0, pass), with dimension 0 for u1,
  1 for u2 and 2 for u3; depth = bounce depth. Every pixel of a pass shares it.
````

## S4-1. §4 Diffuse bounce, the last bullet of "Cycles-consistent bounce" (then three new paragraphs) (D1, D2, D4)

Current text, `docs/spec.md` lines 159-159:

````markdown
- Mirror, glass, transparent and lobe selection are unchanged in both modes.
````

Replacement:

````markdown
- Lobe selection follows §6 and is the same in both modes except for R5's sample weight. Mirror, glass and transparent
  lobes are as in §6 in `bounce = smallpaint`. In `bounce = cycles`, a lobe collected from a node material's SVM
  closure that is in the cycles-sampled set below is sampled as the next two paragraphs say, and every other lobe
  (constant materials, closures outside the set) is as in §6.

**The cycles-mode draw for every lobe.** Any lobe sampled in `bounce = cycles` (§4, §6) takes its uniforms from the
same draw: `u_i = frac(vdc(k_f) + a_i)` for i = 0, 1, 2, with `k_f` and `a_i` as above. A lobe that needs two numbers
uses u1, u2. A lobe that needs a third (microfacet glass's reflect/refract choice) uses u3 = `frac(vdc(k_f) + a_2)`.
One shift shared by two dimensions, or `u1 = u2`, is not allowed in this mode (experiment R1: biased for every family
tested).

**Cycles-sampled lobes** (`bounce = cycles` only). A lobe collected from a node material's SVM closure keeps the index
of its `ShaderClosure`. When that lobe is chosen and the closure type is in the cycles-sampled set below, the vertex
calls the vendored Cycles sampler of that closure type (never `bsdf_sample`, which also reads per-object data) on the
hit's `ShaderData`, with the uniforms of the cycles-mode draw. The new direction is the sampler's `wo`. The vertex
colour is `(sc->weight / p_k) · eval / pdf` per channel, where `p_k` is the lobe's selection probability (§6) and
`eval`, `pdf` are what the sampler returns, as Cycles' `bsdf_sample` weights an indirect bounce
(`kernel/integrator/shade_surface.h:596-597`). A sample with `pdf = 0` or `eval = 0` ends the path with the hit's
emission. Fresnel, tint, roughness, anisotropy and multiscatter energy compensation are therefore Cycles', and the F0
tint of the collector is not applied. The lobe kinds (`LOBE_*`) do not change, and K advances exactly as it does for
that lobe's kind in `bounce = smallpaint` (a `LOBE_DIFFUSE` lobe advances it by one draw, the others do not), so
`k_consumed` does not depend on `bounce`. The cycles-sampled set is: the microfacet family (GGX, Beckmann, multiscatter
GGX, reflection, refraction, glass), Ashikhmin-Shirley, and the closures of the next paragraph.

**Shaped closures** (`bounce = cycles` only). Sheen, velvet (Ashikhmin velvet), diffuse toon, glossy toon, translucent,
rough translucent and Oren-Nayar are in the cycles-sampled set: Cycles' own sampler of each, with the cycles-mode draw
and no spiral-frame steering (`F` does not orient them), the weight `(sc->weight / p_k) · eval / pdf` of the previous
paragraph, and Cycles' integrands reproduced as they are (including toon's missing cosine and velvet's `1/cos_NI`, and
sheen's skip of a near-zero albedo, `kernel/closure/bsdf_sheen.h:44`). The painterly structure in this mode comes from
the per-pass shifts shared by all pixels, as for Lambert. Plain Lambert (`CLOSURE_BSDF_DIFFUSE_ID`) stays on this
section's `normalize(N + F·s)` draw.
````

## S6-1. §6 Path, "Termination and hits": a new bullet after the `max_depth` bullet (D5)

Current text, `docs/spec.md` lines 199-199:

````markdown
- `if depth ≥ max_depth: return 0` *before* intersecting. `max_depth` is a knob, reference value 20.
````

Replacement:

````markdown
- `if depth ≥ max_depth: return 0` *before* intersecting. `max_depth` is a knob, reference value 20.
- In `bounce = cycles`, a vertex whose lobe is `transparent` (including a volume-only material, D6, and a ray portal)
  does not count against `max_depth`. It counts against `transparent_max_depth` (knob, default 8: Cycles'
  `transparent_max_bounces`, `intern/cycles/blender/addon/properties.py:784-789`). The path ends with 0 when either
  budget is exhausted before intersecting. `depth` in §2, §4 and §6 means the non-transparent bounce count, except that
  the `PURPOSE_CLOSURE` hash takes the vertex index `depth + transparent_depth`. In `bounce = smallpaint` every vertex
  counts against `max_depth`, as before, and `transparent_max_depth` is unused.
````

## S6-2. §6 Path, "Materials are lobe mixtures": the lobe-selection bullets (R5)

Current text, `docs/spec.md` lines 228-230:

````markdown
- Per hit, one lobe is chosen with probability `p_k = lum(w_k) / Σ_j lum(w_j)` using `rng_unit(seed, PURPOSE_CLOSURE, depth, row, col, pass)`.
  - `lum` uses the Rec.709 luma weights.
  - When all luminances are 0, the choice is uniform.
````

Replacement:

````markdown
- Per hit, one lobe is chosen with probability `p_k = s(w_k) / Σ_j s(w_j)` using `rng_unit(seed, PURPOSE_CLOSURE, vertex index, row, col, pass)`.
  - In `bounce = smallpaint`, `s` is the Rec.709 luma `lum` (v1.0 behaviour).
  - In `bounce = cycles`, `s(w) = (max(w_r, 0) + max(w_g, 0) + max(w_b, 0)) / 3`, Cycles' closure sample weight
    (`kernel/closure/alloc.h:55-62`). It does not depend on the working colour space.
  - When all `s` are 0, the choice is uniform.
````

## S6-3. §6 Path, "Materials are lobe mixtures": the node-graph bullet (then paragraphs on layering, lobe normals, path state and back faces) (D3, R1, R2, R3)

Current text, `docs/spec.md` lines 233-233:

````markdown
- M6 evaluates Blender node graphs per hit into the same lobe list.
````

Replacement:

````markdown
- M6 evaluates Blender node graphs per hit into the same lobe list.

**Layering (both modes).** The lobe weights are the closure weights that Cycles' SVM writes, including Cycles' layering
of the Principled BSDF's lower layers under its coat, sheen and specular albedo (`kernel/svm/closure.h:466-470`,
`kernel/closure/bsdf_util.h:440-444`). Painterly does not undo or repeat that layering. The constant mapping of
unsupported node graphs (`material.py`) keeps its own additive three-lobe split.

**Lobe normal (both modes).** Each lobe carries its closure's shading normal `N_c`: the `N` that the SVM wrote for that
closure, which is the hit's shading normal unless a node (Bump, Normal Map, a BSDF's Normal input) changed it. A
constant lobe carries the hit's shading normal. The diffuse, mirror and transparent bounces use the lobe's normal
(flipped to face the incoming ray when `two_sided`, as the next paragraph and "Triangles" say), and the glass lobe uses
its authored, unflipped normal. In `bounce = smallpaint` on the reference scene, whose closures have no normal node,
`N_c` equals the hit's normal and every value is unchanged.

**Path state (both modes).** A node graph sees the path state of the ray that made the hit. A camera ray at depth 0 has
the camera-ray flag only. After a bounce the ray-type flags are those of the lobe that was sampled, as Cycles' labels
give them (`kernel/integrator/path_state.h`): diffuse; mirror, glossy and singular; glass, transmission when the ray
refracts and reflection when it reflects; transparent, the previous flags plus transparent. Light Path's Ray Depth,
Diffuse Depth, Glossy Depth, Transmission Depth, Transparent Depth and Ray Length are Cycles' counters for that path
(Ray Depth and the type depths count non-transparent bounces and transparent bounces separately, whatever `bounce`
says; Ray Length is the length of the segment that made the hit, measured from the camera's near plane for a camera
ray, §7). Is Shadow Ray is always 0, because Painterly traces no shadow rays. Is Volume Scatter Ray and Ray Portal Depth
are always 0.

**Back faces (both modes).** The SVM sees Cycles' convention: on a triangle hit with `dot(Ng, wi) < 0`, `N` and `Ng`
are negated and `SD_BACKFACING` is set (`kernel/geom/shader_data.h:116-121`). The lobes keep their convention: the
bounce re-orients the lobe normal as "Triangles" says, and a glass lobe takes the authored IOR and normal (the
collector undoes the SVM's back-face IOR inversion, `kernel/svm/closure.h:760`, `:816`). Analytic primitives keep
smallpaint's normals and never set `SD_BACKFACING`.
````

## S6-4. §6 Path, "Blender extras": after the world bullet, four new bullets (D6, D7, D8, D10 (M2))

Current text, `docs/spec.md` lines 282-282:

````markdown
- The world is evaluated on a miss (constant in M3–M5; a node graph from M6). Misses and suns are scaled by `emission_gain` like every emitter.
````

Replacement:

````markdown
- The world is evaluated on a miss (constant in M3–M5; a node graph from M6). Misses and suns are scaled by `emission_gain` like every emitter.
- A material whose Cycles output has its Volume input linked and its Surface input unlinked is a volume boundary, as in
  Cycles (`SD_HAS_ONLY_VOLUME`, `intern/cycles/scene/shader.cpp:656-658`): it becomes one `transparent` lobe of weight
  (1, 1, 1), and the sync warns once that the volume itself is not rendered. A material with neither input linked stays
  black. In `bounce = cycles` such a vertex counts as a transparent bounce (above).
- A Holdout shader has no lobe. Its surface ends the path with its emission only (black), as Cycles renders it with
  Film → Transparent off. Nodes that Cycles does not sync (EEVEE's Specular BSDF, Shader to RGB) are treated as Cycles
  treats them: the node is absent and its links are dropped (`intern/cycles/blender/shader.cpp:1449-1452`), with one
  warning per node.
- Ray differentials are Cycles' compact ones: the camera ray's `dD` and `dP` from the camera's pixel spacing
  (`intern/cycles/kernel/camera/camera.h:115-118`), transferred to each hit (`differential_transfer_compact`) and widened
  at each bounce as Cycles widens it (`bsdf_widen_dD`). `ShaderData::dP` is set from them, so the Bump node and the
  derivative outputs of the SVM behave as in Cycles. They do not depend on `jitter` or on K. Until this is implemented,
  a material containing a Bump node warns once that bump has no effect.
- Hair, subsurface scattering and true volumes are not rendered in v1.x (they are v2). Hair closures keep their lobe
  fallback, a BSSRDF becomes its diffuse limit, and volume closures are ignored (D6 gives a volume-only material its
  boundary); the sync warns once per material that uses one.
````

## S7-1. §7 Camera, "Perspective camera": the clip (R8)

Current text, `docs/spec.md` lines 299-299:

````markdown
**Perspective camera** (Blender): built from `calc_matrix_camera` and `matrix_world`.
````

Replacement:

````markdown
**Perspective camera** (Blender): built from `calc_matrix_camera` and `matrix_world`.
- **Clip.** A perspective or orthographic camera takes `(clip_start, clip_end)` in scene units (Blender's `Camera.clip_start`
  and `clip_end`). The camera ray starts on the near plane, as in Cycles: perspective
  `ray.o += clip_start · z_inv · ray.d` with `z_inv = 1 / |normalize(P_cam).z|`
  (`intern/cycles/kernel/camera/camera.h:166-169`), orthographic with the origin at camera depth `clip_start`
  (`camera.h:204-207`; `scene/camera.cpp:257`). The ray ends at depth `clip_end`: `t_max = (clip_end − clip_start) · z_inv`
  (`camera.h:170`, orthographic `:234`, with `z_inv = 1`; `scene/camera.cpp:496`). The clip applies to camera rays only. Hit distances and `ray_length` are
  measured from the near plane, so Light Falloff's Linear and Quadratic outputs and Light Path's Ray Length are
  Cycles' (the golden gap measured in node batch 21). Depth and Position passes are positions, unaffected. The
  smallpaint camera has no clip.
````

## S7-2. §7 Film: a deferred bullet (D7)

Current text, `docs/spec.md` lines 323-323:

````markdown
- `chain` and `lane` determine the order *within* a pass, but each pixel's sum is always taken in increasing pass order.
````

Replacement:

````markdown
- `chain` and `lane` determine the order *within* a pass, but each pixel's sum is always taken in increasing pass order.
- (Deferred to the render-passes work.) With the scene's Film → Transparent on, the film keeps a transparency per pixel.
  A camera-ray miss adds 1. A holdout hit on a camera ray, or on a ray that has crossed only transparent lobes, adds its
  holdout weight times throughput and ends the path, as `integrate_surface_holdout` does
  (`kernel/integrator/shade_surface.h:98-118`). Alpha = 1 − transparency / passes. Until then the film's alpha is 1 and
  a holdout renders black (§6).
````

## S8-1. §8 Output and knobs, the Path row (D5)

Current text, `docs/spec.md` lines 347-347:

````markdown
| Path | `alpha` (0), `max_depth` (20), `diffuse_gain` (1.0 for Blender albedos; the reference uses 0.1 with smallpaint `cl`), `emission_gain` (2), `continue_after_emitter` (true), `ray_epsilon` (1e-4), `two_sided` (true) |
````

Replacement:

````markdown
| Path | `alpha` (0), `max_depth` (20), `transparent_max_depth` (8; `bounce = cycles` only, §6), `diffuse_gain` (1.0 for Blender albedos; the reference uses 0.1 with smallpaint `cl`), `emission_gain` (2), `continue_after_emitter` (true), `ray_epsilon` (1e-4), `two_sided` (true) |
````
