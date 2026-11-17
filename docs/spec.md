# Painterly specification (normative)

Status: v1, 2026-10-08. Owner: Opus (only Opus edits this file). Cite sections as `SPEC §n`.

Line numbers like `painterly.cpp:262` refer to `third_party/smallpaint/smallpaint_painterly/smallpaint_painterly.cpp`
(the 2018 GUI-archive version, which produced `tests/data/reference/smallpaint_painterly.ppm`).

## §0 Terms

| Term | Meaning |
|---|---|
| **pass** | One sample per pixel over the whole image. smallpaint's GUI port loops passes outermost (`painterly.cpp:282`). "pass" alone always means this sample pass; Blender's output layers are **render passes** (the combined render pass, the object_id buffer, the data passes). The data passes (Depth, Position, Normal, Diffuse Color, Emission, Material Index) are taken, like the object_id buffer, from the unjittered primary hit; they never change the combined sums. |
| **row / col** | Displayed image coordinates. `row` 0 is the top. smallpaint's loop index `i` is the row and `j` is the column: `pix[j][i]` is displayed at `(col=j,row=i)` (`painterly.cpp:295`, `mainrenderdistributor.cpp:71`). |
| **K** | The painterly sequence counter (§2). |
| **chain** | The set of pixel samples that share one running K (§3). |
| **lane** | L consecutive pixels of one row (§3). |
| **ghost sphere** | A sphere intersected with smallpaint's unit-direction assumption (§5). |
| **spiral frame** | The 3×3 rotation F that orients the spiral (§1, §4). |
| **reference scene** | The GUI scene (§9). |
| **reference image** | `tests/data/reference/smallpaint_painterly.ppm` (P6, 400×400). |

## §1 Frames

smallpaint coordinates are (x, y, z) = (image down, image right, toward the camera). The camera sits at the origin
looking down −z (`camcr`, `painterly.cpp:171-179`).

In Blender camera space (+X right, +Y up, −Z forward) the smallpaint axes are
`x̂_s = −Y_cam`, `ŷ_s = +X_cam`, `ẑ_s = +Z_cam`. Write this as `M_s→cam`, the matrix with columns (0,−1,0), (1,0,0), (0,0,1).

The spiral frame F maps spiral-local coordinates to world coordinates. It is chosen by the knob `spiral_frame`:
- `camera` (Blender default): `F = R_cam→world · M_s→cam · R(spiral_rotation)`.
- `world`: `F = R(spiral_rotation)`.
- `object`: `F = R_obj→world · R(spiral_rotation)`, where R_obj is the orthonormalized rotation of the chosen object.
- `smallpaint` (reference scenes, which are authored in smallpaint coordinates): `F = I`.

`spiral_rotation` is an XYZ Euler rotation in radians. It defaults to (0,0,0).

## §2 Sequence counter and random numbers

**Painterly value.** `vdc(K) = bitrev23(K mod 2^23) · 2^-23`, where `bitrev23` reverses the low 23 bits.
- 2^23 is not a tuning constant. It is the period of smallpaint's incremental `Halton::next()` in IEEE double.
  - next() equals vdc(K) bit for bit for K < 2^23.
  - From K = 2^23 on it differs at *every* draw: |error| < 1e-7 (max 9.31e-8 over 200 periods), and values can be slightly
    negative (min −7.45e-8). This is the "1e-7" guard in `Halton::next()` misfiring once the step is smaller than the guard.
- The oracle keeps the original incremental generator by default (`--halton incremental`) or uses `vdc` (`--halton exact`).
  - Reference-mode image chains run almost entirely past 2^23.
  - **Bit-parity tests therefore always run the oracle with `--halton exact`.** Statistical tests may use either.

**Draw.** A diffuse event does `K ← K + 1; u = vdc(K)`, so the increment comes *before* use (`painterly.cpp:203-205`).
- Both spiral dimensions use u: `u1 = u2 = u`, because both Halton objects are base 2 and advance in lockstep (`painterly.cpp:276-278`).
- Only diffuse events advance K. Mirror, glass, emission, misses and depth termination never advance K.

**Stateless RNG.** Every other random decision uses Cycles' `hash_uint4` and `hash_uint3`
(Blender v5.2.2 `intern/cycles/util/hash.h`, vendored verbatim):
```
rng_u32(seed, purpose, depth, a, b, c) = hash_uint4(hash_uint3(seed, purpose, depth), a, b, c)
rng_unit(...)   = (double)rng_u32(...) * 0x1p-32  ∈ [0, 1)      # evaluated in double, always
rng_signed(...) = 2 * rng_unit(...) - 1            ∈ [−1, 1)
```
Both are evaluated in **double**: in float32, `u32 · 2^-32` rounds to 1.0 for the top 128 values.
Purposes:
- `PURPOSE_JITTER_X = 0`, `PURPOSE_JITTER_Y = 1`: (a,b,c) = (row, col, pass), depth 0.
- `PURPOSE_U2 = 2`: only when `u2_mode = independent`. (a,b,c) = (row, col, pass), depth = bounce depth.
- `PURPOSE_CLOSURE = 3`: closure selection. (a,b,c) = (row, col, pass), depth = the vertex index: the bounce depth, and in `bounce = cycles` the sum `depth + transparent_depth` (§6, "Termination and hits").
- `PURPOSE_LANE_K0 = 4`: (a,b,c) = (row, lane_in_row, pass), depth 0.
- `PURPOSE_BOUNCE_SHIFT = 5`: only when `bounce = cycles` (§4). (a,b,c) = (dimension, 0, pass), with dimension 0 for u1,
  1 for u2 and 2 for u3; depth = bounce depth. Every pixel of a pass shares it.
- `PURPOSE_GUI_TIMING = 6`: only for `chain = smallpaint_gui` (§3). (a,b,c) = (row, 0, pass), depth 0. The oracle's
  `--dyn-noise` uses the same purpose.

## §3 Chains

The knob `chain` selects how K is carried between samples:

- **`image`** (reference mode).
  - One chain covers the whole render in the order `for pass, for row, for col` (`painterly.cpp:282-301`). It is single-threaded.
  - K starts at 0 at the beginning of the render and is never reset, including across passes.
  - This is the semantics of the shipped Linux GUI binary, whose `-openmp` flag disabled OpenMP.
- **`row`** (the default for Blender renders). One chain per (row, pass), walking columns left to right.
  - It matches the reference chain's fidelity: pattern correlation 0.590 vs 0.589 for `image` (experiment 003).
  - It parallelizes over rows. `K0 = rng_u32(seed, PURPOSE_LANE_K0, 0, row, 0, pass) mod 2^22`.
- **`lane`** (knob `lane_length` = L ≥ 1 pixels, default 16). A stylization and GPU-parallelism option.
  - Fidelity to the reference pattern grows with L. Pattern correlation is 0.126, 0.210, 0.327, 0.427, 0.500, 0.542, 0.564 and 0.573
    for L = 1, 2, …, 128, against 0.590 for `row` (experiment 003). The texture amplitude is flat from L = 2. The anisotropy is not:
    at L = 16 the lag-1 is −23% along rows and +17% along columns, relative to `row`.
  - Each lane start is a **seam column**. Its structure amplitude is about 50% above the lane's median: 8.2-9.0 vs 5.5-5.7 on the
    back wall for L = 16…128 (exploratory analysis of experiment 003). Lanes are aligned in global coordinates, so the seams line
    up across rows and are visible at short L. A deterministic per-row lane offset (`lane_stagger`) is a candidate knob for a
    later experiment. It is not part of this SPEC.
  - Each row is split into lanes `[j0, j0+L)` with `j0 = L·lane_in_row` in *global* image coordinates; the last lane may be shorter.
  - One chain per (lane, pass), walking columns left to right. `K0 = rng_u32(seed, PURPOSE_LANE_K0, 0, row, lane_in_row, pass) mod 2^22`.
- **`smallpaint_gui`** (decided 2026-11-17 by Opus after experiments 024-027; the chain of the "Smallpaint Reference" preset).
  It reproduces the schedule of the 2017 GUI build that rendered the reference image: `#pragma omp parallel for
  schedule(dynamic) firstprivate(hal,hal2)` over rows inside the pass loop (`painterly.cpp:276-283`). Per pass:
  - there are T = `gui_threads` virtual threads (knob, default 8: experiment 024 found the reference's frozen top-left
    column for 8), each with its own K starting at 0 (the firstprivate copy) and a clock starting at 0;
  - rows 0 … T−1 go to threads 0 … T−1 at time 0; every later row goes to the thread whose current row finishes first
    (ties: the lowest thread id) and starts at that time;
  - a row's cost is its consumed draws (`k_consumed` of its pixels) times `(1 + E·u)`, with
    `u = rng_unit(seed, PURPOSE_GUI_TIMING, 0, row, 0, pass)` and E = `gui_timing_noise` (knob, default 4: experiment 027's
    optimum over three seeds). The cost stands in for the real thread timing, which a deterministic renderer cannot know;
  - each thread's K continues across its rows within the pass.
  - The schedule is a function of the seed, so the output is deterministic and independent of the real thread count.
    A pass is traced in dispatch order (sequentially in the first implementation).
  - Against the reference image it leaves per-region floors (`rms² = a/P + b`) of b ≈ 1.2 in the interior and ≈ 10.3 in
    the top 40 rows on three seeds (experiment 027), against 1.47 and 48.0 for `image`, whose continuous K never
    restarts.
  - In `bounce = cycles` the draw-index base of §4 is the `row` chain's; the GUI schedule then drives only the K counter.
  - Passes are independent (every virtual thread restarts K each pass), so the core traces a window of
    `max(1, min(pool workers, floor(gui_window_memory_mb · 2^20 / (width · height · 32))))` passes at once, 32 being the bytes
    of one pixel's path result, and folds each window into the film in pass order, so the output is bit-identical for any
    window. The session's batch for this chain is at least the window. `gui_window_memory_mb` (knob, default 1024) is a
    performance knob: it never changes the image.
    The reference preset uses `bounce = smallpaint`.
  - The oracle's `--chain omp-dynamic:T --dyn-cost k --dyn-noise E` is this chain (`--dyn-cost vertices` and
    `--dyn-noise uniform` are oracle-only variants for experiments).
- **`omp-restart:T`** (oracle only, for experiments). This deterministically emulates the Windows OpenMP build:
  - T virtual threads; row i belongs to thread `i mod T`.
  - Each thread walks its rows in increasing order with its own K.
  - Every thread resets K to 0 at the start of each pass.
- **`pixel-major`** (oracle only). The standalone 2016 program's loop order (`for row, for col, for pass`) as one chain from K = 0.
  This is the non-OpenMP semantics.
- **`pixel-major-omp:T`** (oracle only). The standalone as distributed: it was built with `-fopenmp`.
  - T virtual threads; row i belongs to thread `i mod T`.
  - Each thread walks its rows in increasing order (`for col, for pass`) with one K that starts at 0 and is never reset.

Notes:
- 2^22 bounds K0 so that a chain consuming fewer than 2^22 draws never reaches the 2^23 wrap. That keeps every value in
  the original generator's exact range and representable exactly in float32.
- A chain processes its pixels strictly in order, and each pixel's whole path finishes before the next pixel starts.
- Lanes are independent of each other and of thread scheduling. Output is therefore bit-identical for any thread count or
  batch size.

## §4 Diffuse bounce (smallpaint type 1)

At hit point P with shading normal N (unit), where smallpaint's diffuse `cl` = `color`:
```
K ← K + 1;  u = vdc(K);  u1 = u;  u2 = (u2_mode == same) ? u : rng_unit(PURPOSE_U2 …)
s = ( cos(2π·u2)·sqrt(1 − u1²),  sin(2π·u2)·sqrt(1 − u1²),  u1 )        # hemisphere(), painterly.cpp:183-187
d = N + F·s                                                               # painterly.cpp:205 — NOT rotated into N's frame
d ← d · |d|^(−α)                                                          # knob alpha, default 0 (exact no-op: pow(L,−0)=1)
cost = d·N                                                                # painterly.cpp:206, uses the unnormalized d
```
- The new ray is `(P, d)` and d is **not normalized**.
- **Zero-length d.** If `d = 0`, d stays 0: the rescale is not evaluated, `cost = 0`, the bounce contributes nothing, and
  the path continues as it does for α = 0.
  - This happens only when `F·s = −N` exactly. An example: u1 = u2 = 0 at K ≡ 0 mod 2^23 (§2), on a surface with
    N = −F·(1,0,0).
  - Evaluated literally, `0·|0|^(−α)` is `0·∞ = NaN` for α > 0. For α = 0 the rule is the existing result
    (`pow(0, −0) = 1`).
  - smallpaint's incremental generator never returns exactly 0, so reference renders never reach this case.
- The child radiance contributes per channel as `L += (cost · (L_child · color)) · diffuse_gain`, in exactly this order
  (`painterly.cpp:209-211`).
- `cost ∈ [0, 2]` when α = 0.
- `u2_mode` is a knob: `same` (default) or `independent`. The oracle also offers `base3`, a second Halton sequence in base 3.
- **Reference values:** `color = cl` (0…12) and `diffuse_gain = 0.1`.
- **Blender values:** `color` = closure albedo (≈0…1) and `diffuse_gain = 1.0` (the knob default).

**Cycles-consistent bounce** (knob `bounce`, decided 2026-11-04 by Micah, design from experiment 015). `bounce = smallpaint`
(the default) is everything above, unchanged and bit-identical. `bounce = cycles` replaces the diffuse draw and weight:
```
K ← K + 1                                                     # K is advanced as in smallpaint mode (k_consumed unchanged)
k_f = base(pixel) + depth + 1                                 # fixed stride: the draw index ignores earlier path lengths
x   = vdc(k_f)
u1  = frac(x + a_0),  u2 = frac(x + a_1),   a_i = rng_unit(seed, PURPOSE_BOUNCE_SHIFT, depth, i, 0, pass)
z   = 2·u1 − 1;   r = sqrt(max(0, 1 − z²));   φ = 2π·u2       # π is smallpaint's PI (§6 Constants)
s   = (cos φ · r, sin φ · r, z)                               # uniform on the whole sphere
d   = N + F·s;    cost = 1  (cost = 0 and d = N when d = 0)
```
- `base(pixel)` is the pixel's index within its chain for the pass, times `max_depth`, plus the chain's K0 (§3):
  - `row`: `K0 + col · max_depth`;
  - `lane`: `K0 + (col − j0) · max_depth`;
  - `image`: `((pass · H + row) · W + col) · max_depth`.
- **Why it is Cycles' estimator.** `normalize(N + s)` with `s` uniform on the unit sphere has density `cos θ / π` about N,
  for any rotation F (the half-vector Jacobian), so Lambert's `f cos / pdf` is the albedo. The weight is therefore `color`:
  `L += (1 · (L_child · color)) · diffuse_gain`, the same operation order as §4.
- For one pixel, the shifts are independent and uniform across passes, so every pass is an unbiased sample. Neighbouring
  pixels share the shifts and consecutive `k_f`, so their errors are correlated, and that correlation is the remaining
  stroke structure.
  - `u1 = u2` without independent shifts is biased (R1, experiment 015 V1/V2), and so is the shift without the fixed
    stride (015 V2: 1.03-1.17×).
- `u2_mode` and `alpha` do not apply in `cycles` mode. `spiral_frame` still orients `s`, which changes the stroke pattern
  and not the expectation.
- Experiment 015 (Opus review): on an open Cornell box this mode is not distinguished from Cycles on any of 8
  per-surface keys (ratios 0.995-1.007), with row lag-1 residual correlation +0.035 (smallpaint mode −0.216).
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
`k_consumed` does not depend on `bounce`. The cycles-sampled set is every BSDF closure the vendored SVM can write except plain
Lambert: the microfacet family (GGX, Beckmann, multiscatter GGX, reflection, refraction, glass),
Ashikhmin-Shirley, rough translucent (written by the Principled BSDF's thin-walled subsurface, `bsdf_thin_subsurface_setup`,
`kernel/closure/bsdf_oren_nayar.h:211`, called from `kernel/svm/closure.h:475-484`), and the closures of the next paragraph
(Opus, 2026-11-16). Burley and the diffuse ramp are not in it: in Cycles 5.2 their samplers sit inside
`kernel/closure/bsdf.h`'s `__OSL__` block and the vendored SVM never writes them (corrected 2026-11-17: an earlier version
also dropped rough translucent, which the SVM does write).

**Shaped closures** (`bounce = cycles` only). Sheen, velvet (Ashikhmin velvet), diffuse toon, glossy toon, translucent
and Oren-Nayar are in the cycles-sampled set: Cycles' own sampler of each, with the cycles-mode draw
and no spiral-frame steering (`F` does not orient them), the weight `(sc->weight / p_k) · eval / pdf` of the previous
paragraph, and Cycles' integrands reproduced as they are (including toon's missing cosine and velvet's `1/cos_NI`, and
sheen's skip of a near-zero albedo, `kernel/closure/bsdf_sheen.h:44`). The painterly structure in this mode comes from
the per-pass shifts shared by all pixels, as for Lambert. Plain Lambert (`CLOSURE_BSDF_DIFFUSE_ID`) stays on this
section's `normalize(N + F·s)` draw.

## §5 Ghost spheres

smallpaint's sphere test (`painterly.cpp:100-109`) assumes |d| = 1:
```
b = dot((o − c)·2, d);   c' = dot(o − c, o − c) − r²;   disc = b² − 4c'
if disc < 0: miss;  q = sqrt(disc);  sol1 = −b + q;  sol2 = −b − q
t_sphere = (sol2 > eps) ? sol2/2 : ((sol1 > eps) ? sol1/2 : 0)
hit iff t_sphere > eps                       # Scene::intersect, painterly.cpp:138 — the far root is NOT tried
```
- `eps = 1e-4` (`painterly.cpp:39`).
- The hit point is `o + t·d` with t parametric along the unnormalized d.
- The normal is `normalize(P − c)` from the **true** centre (`painterly.cpp:112`).
- **Geometric meaning.** For |d| = L the test hits the sphere centred at `o + L²(c − o)` with radius `L·sqrt((L²−1)|o−c|² + r²)`.
  For r → 0 that is a cone of half-angle `acos(1/L)`.
- **Ghost policy** (oracle knob `--ghost`):
  - `all`: the original behaviour.
  - `lights`: only emissive spheres are ghosts; other spheres use the exact quadratic (below).
  - `none`: every sphere uses the exact quadratic.
- **Exact quadratic** (non-ghost spheres):
  ```
  a = dot(d,d);  b = dot((o − c)·2, d);  c' = dot(o − c, o − c) − r²;  disc = b² − 4·a·c'
  if disc < 0: miss;  q = sqrt(disc);  sol1 = −b + q;  sol2 = −b − q
  t = (sol2 > eps) ? sol2/(2a) : ((sol1 > eps) ? sol1/(2a) : 0)
  hit iff t > eps
  ```
  - The eps comparison acts on the *undivided* roots, exactly as in the ghost branch.
  - With a == 1 the expression equals the original bit for bit, apart from `/(2a)` vs `/2`, which agree when a = 1.
- **Blender.**
  - Point and spot lights are ghost spheres with `r = shadow_soft_size`; r = 0 is allowed and still produces the cone.
  - Spot lights multiply their emission by Blender's spot cone falloff, evaluated at the direction `normalize(P − c)` from
    the *true* centre c to the hit point P (the sphere normal above).
  - Ghost spheres are intersected by brute force outside any BVH, because ghost radii are unbounded.
  - A mesh object whose `painterly.shape` is `SPHERE` is an analytic sphere: centre = its world location, radius =
    `painterly.sphere_radius`, the ghost test when `painterly.ghost` is on (the default) and the exact test otherwise. It adds
    no triangles; its mesh is only the viewport shape. It must be unparented and unconstrained (the sync reports an error
    naming it otherwise), so its location is the value the artist typed.
  - A mesh object whose `painterly.shape` is `PLANE` is an analytic plane `n·p + d = 0` with `n = painterly.plane_normal`
    (normalised unless already unit) and `d = painterly.plane_offset`. It adds no triangles. The plane is given explicitly,
    not by the object's rotation, because a 90° Euler rotation stores cos = 6e-17, not 0.
  - Both take the material of the object's first slot. Values are read as typed (§6, typed values).

## §6 Path

The path follows `trace()` (`painterly.cpp:189-239`).

**Termination and hits.**
- In `bounce = smallpaint`: `if depth ≥ max_depth: return 0` *before* intersecting. `max_depth` is a knob, reference value
  20. In `bounce = cycles` the budget works as the next bullet says.
- **Ray portal** (V1X-NODES batch 33, decided 2026-11-17 by Opus). A Ray Portal BSDF closure is a transparent vertex that
  restarts the ray at the closure's Position along its Direction and multiplies the throughput by its Color (Cycles'
  `integrate_surface_ray_portal`, `shade_surface.h:158`). In `bounce = cycles` it counts against `transparent_max_depth` as
  below; in `bounce = smallpaint`, which has no transparent budget, it counts against `max_depth`.
- In `bounce = cycles`, a vertex whose lobe is `transparent` (including a volume-only material, D6, and a ray portal)
  does not count against `max_depth`. It counts against `transparent_max_depth` (knob, default 8: Cycles'
  `transparent_max_bounces`, `intern/cycles/blender/addon/properties.py:784-789`). `depth` in §2, §4 and §6 means the
  non-transparent bounce count, except that the `PURPOSE_CLOSURE` hash takes the vertex index
  `depth + transparent_depth`. The transparent budget ends a path as Cycles ends it: once a transparent vertex has
  brought the path's transparent count to `max(transparent_max_depth, 1)` or more, the next hit, whatever its material
  and lobes, adds its emission and ends the path (it selects no lobe and draws nothing), exactly as `path_state_next`
  sets `PATH_RAY_TERMINATE_ON_NEXT_SURFACE` (`intern/cycles/kernel/integrator/path_state.h:121-130`) and
  `integrate_surface_terminate` ends the path after the emission (`shade_surface.h:651-660`, called at `:827`). A miss
  still returns the background. The `max(·, 1)` is Cycles' own (the FIXME at `path_state.h:123`): with
  `transparent_max_depth = 0` one transparent vertex is still crossed, and a hit with no transparent vertex before it is
  shaded normally. The transparent count is cumulative over the path. A path therefore records at most
  `max(transparent_max_depth, 1)` transparent vertices. The `max_depth` budget ends a path as Cycles ends it at
  `max_bounce`: nothing returns 0 before intersecting. Once `depth ≥ max_depth` (the non-transparent count) the next hit is
  the path's last non-transparent one, as `path_state_next` sets `PATH_RAY_TERMINATE_AFTER_TRANSPARENT` when the bounce count
  reaches `max_bounce` (`intern/cycles/kernel/integrator/path_state.h:143-146`; Cycles stores `max_bounce + 1`,
  `scene/integrator.cpp:222`, so `max_depth = D` is `max_bounce = D - 1`). At that hit the path adds its emission, as
  `integrate_surface` writes it first (`shade_surface.h:~820`), and selects no lobe from the hit's lobes: the flag leaves no
  closure but a transparent one (`surface_shader.h:1262-1267`, `bsdf_transparent.h:40-46`). If the hit has transparent
  lobes, the path continues straight through them with weight the sum of their weights (not divided by a selection
  probability: it is the only closure) and counts it as a transparent vertex, so the transparent budget above still
  applies. If it has none, the path ends there. A miss still returns the background. Transparent surfaces and emission
  therefore still pass after the last bounce; the non-transparent lobes of the last hit contribute nothing and draw nothing.
  In `bounce = smallpaint` every vertex counts against `max_depth`, as before, and `transparent_max_depth` is unused.
- A miss returns the world/background radiance. The reference scene is closed and never misses.
- On a hit the path first adds emission, `L = 0 + (E·emission_gain)` per channel, with reference `emission_gain = 2`
  (`painterly.cpp:200`). Then it continues by the material type:
  - **Diffuse:** §4.
  - **Mirror:** `cost = dot(d, N); d ← normalize(d − N·(2·cost))`; then `L += L_child` (`painterly.cpp:214-220`).
  - **Glass** (`painterly.cpp:222-238`).
    - `n = ior`. If `dot(N, d) > 0`, then `N ← −N` and `n ← 1/n`. Then `n ← 1/n` unconditionally.
    - `cost1 = −dot(N, d); cost2 = 1 − n²(1 − cost1²)`.
    - If `cost2 > 0`: `d ← normalize(d·n + N·(n·cost1 − sqrt(cost2)))` and `L += L_child`.
    - Otherwise this is total internal reflection (TIR): **return L** (emission only).
    - The *incoming* d may be unnormalized after a diffuse bounce, and smallpaint uses it as-is. Reference mode does the same.
- **Emitters are surfaces.** In smallpaint the light is a type-1 diffuse sphere with `cl = 0` (`painterly.cpp:262`).
  - After its emission the path keeps bouncing with zero throughput and keeps consuming K.
  - The knob `continue_after_emitter` (default true) controls this.
- **No Russian roulette, no next-event estimation, no MIS, no clamping, no adaptive sampling.**

**Constants.** `PI = 3.1415926536` is smallpaint's macro (`painterly.cpp:33`), not M_PI. It is used by `hemisphere()` and `camcr()`.

**Evaluation order.** The recursion `L_d = E_d·g + f(L_{d+1})` may be implemented iteratively. To stay bit-identical
with the oracle, record the per-depth terms and evaluate them backward with the same operation order.

**Materials are lobe mixtures.** smallpaint's three material types become *lobes*:
- `diffuse` (type 1, §4): the weight is `cl`.
- `mirror` (type 2) and `glass` (type 3): the weight tints the child radiance as `L += L_child * weight`. A unit weight reproduces
  smallpaint's `clr + tmp` exactly.
- `transparent`: straight continuation, tinted.

A material is a list of lobes plus an emission colour.
- Per hit, one lobe is chosen with probability `p_k = s(w_k) / Σ_j s(w_j)` using `rng_unit(seed, PURPOSE_CLOSURE, vertex index, row, col, pass)`.
  - In `bounce = smallpaint`, `s` is the Rec.709 luma `lum` (v1.0 behaviour).
  - In `bounce = cycles`, `s(w) = (max(w_r, 0) + max(w_g, 0) + max(w_b, 0)) / 3`, Cycles' closure sample weight
    (`kernel/closure/alloc.h:55-62`). It does not depend on the working colour space. A lobe that comes from a
    node-material closure takes instead that closure's `sample_weight` as the SVM leaves it: the channel mean of its
    non-negative weight times the albedo estimate a microfacet setup applies (`kernel/closure/alloc.h:55-66`,
    `bsdf_microfacet.h:934-1043`), exactly as Cycles selects closures. A lobe with `f0 = 0` and `f90 > 0` (a Principled BSDF
    with black Specular Tint) therefore keeps a positive probability.
  - When all `s` are 0, the choice is uniform.
- The chosen lobe's weight is divided by `p_k`. With one lobe, `p = 1` and nothing changes.
- Selection never touches K.
- M6 evaluates Blender node graphs per hit into the same lobe list.

**Layering (both modes).** The lobe weights are the closure weights that Cycles' SVM writes, including Cycles' layering
of the Principled BSDF's lower layers under its coat, sheen and specular albedo (`kernel/svm/closure.h:466-470`,
`kernel/closure/bsdf_util.h:440-444`). Painterly does not undo or repeat that layering. The constant mapping of
unsupported node graphs (`material.py`) keeps its own additive three-lobe split.

**Lobe normal (both modes).** Each lobe carries its closure's shading normal `N_c`: the `N` that the SVM wrote for that
closure, which is the hit's shading normal unless a node (Bump, Normal Map, a BSDF's Normal input) changed it. Cycles'
valid-specular-reflection correction of a glossy or glass closure's normal (`maybe_ensure_valid_specular_reflection`,
`kernel/closure/bsdf_util.h:399-409`) is not a node change: such a lobe carries the hit's shading normal, and in
`bounce = cycles` the Cycles sampler of that closure applies the correction itself, as Cycles does. A constant lobe
carries the hit's shading normal. The diffuse, mirror and transparent bounces use the lobe's normal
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
ray, §7). Is Shadow Ray is always 0, because Painterly traces no shadow rays. Is Volume Scatter Ray is always 0; Ray
Portal Depth counts the ray-portal restarts of the path (below).

**Back faces (both modes).** The SVM sees Cycles' convention: on a hit with `dot(Ng, wi) < 0`, `N` and `Ng` are negated and
`SD_BACKFACING` is set (`kernel/geom/shader_data.h:116-121`). A triangle's `Ng` is its geometric normal. An analytic
primitive's `Ng` and `N` are its outward normal, so an analytic hit from inside (a ray inside a sphere) is a back face, as
a triangle's is: the SVM sees `N` and `Ng` negated and `SD_BACKFACING` set, and a glass or refraction closure's IOR is
inverted (`kernel/svm/closure.h:760`, `:816`). The lobes keep smallpaint's normals: the bounce re-orients the lobe normal as
"Triangles" says, and a glass lobe takes the authored IOR and normal (the collector undoes the SVM's back-face IOR inversion).
In `bounce = cycles` a closure of the cycles-sampled set is sampled with its closure's `N` exactly as the SVM left it
(negated on a back face, and an authored Normal input unchanged), with no Painterly re-orientation, as Cycles' sampler reads it
(`kernel/closure/bsdf.h:173-331`); a sample from the wrong side is rejected as Cycles rejects it.

**Triangles.** Triangle shading normals use interpolated corner normals, or the geometric normal. When the knob `two_sided` is true
(the default; Blender surfaces are double-sided), the diffuse, mirror and transparent lobes use that normal flipped to face the
incoming ray. The glass lobe always gets the unflipped normal (as authored), because its `dot(N, d) > 0` test decides whether the
ray leaves the medium. Analytic primitives keep smallpaint's normals.

**Self-intersection.** The knob `ray_epsilon` is smallpaint's `eps`, parametric along d. The default is 1e-4 (`painterly.cpp:39`).

**Blender extras** (absent from smallpaint):
- **Units** (add-on property `units`, decided 2026-11-03 by Micah after experiment 014). `smallpaint` is smallpaint's
  scale, where the film's 255 is white and watts are emission; the reference scene, the "Smallpaint Reference"
  preset, the oracle parity and the golden harness use it. `blender` is the default for a Blender scene: Blender's own
  units, read so that a directly seen emitter renders at the brightness Cycles gives it. In `blender` units:
  - Emission shaders, world colours and node-material emission are radiance already, and are used as they are.
  - Each light's power becomes the radiance Cycles gives that light type, from Cycles' own conversion (cited in the
    sync). This covers point and spot (power over the sphere), area (power over the area) and sun (irradiance over
    `π·sin²(angle/2)`). Painterly's sun is a cone of half-angle θ = angle/2, and a uniform cone of radiance L delivers
    `L·π·sin²θ` at normal incidence, so the sun's irradiance is Blender's exactly. The colour, temperature and
    `2^exposure` terms below still apply. A light whose conversion divides by zero (radius 0, area 0, or angle 0 on a
    normalized sun) is skipped with one warning.
  - The film writes `L / emission_gain · exposure` (§8), so `emission_gain` cancels for directly seen emitters, and
    the output goes through Blender's view transform: no 255 clip. Experiment 014 measured a directly seen emitter and
    the world exactly at Cycles' value this way. Diffuse bounces stay smallpaint's estimator and are 1.3 to 1.9 times
    brighter than Cycles' (014); that is the look, not a units error.
  - Units change a ghost sphere's emission (the conversion above), not its geometry or visibility. A ghost point light
    does not follow Cycles' inverse-square falloff (014), so point and spot lights do not match Cycles' brightness in
    either unit system.
- A light's colour and power follow Cycles' own sync (`intern/cycles/blender/light.cpp:50-58`): its colour is `color`,
  multiplied channel by channel by Blender's `temperature_color` when `use_temperature` is set, and its power is `energy`
  (a sun's `strength`) times `2^exposure`. Below, `color` and `energy` name these two (amended 2026-11-03, M5 review TQ.6:
  M5 had read `color` and `energy` alone; the reference scene's light has exposure 0 and no temperature, so no parity
  value moves).
- Point and spot lights are ghost spheres (§5) with lobe `diffuse` of weight 0 and emission `color · energy · emission_scale`. Their
  power is treated as smallpaint emission, independent of radius.
  - Radiance is linear in emission, so `emission_scale = 1` keeps exact parity with smallpaint: 120 W of radius 0.5 is the
    reference light.
  - Blender's default point light (1000 W) is 8.3× the reference emission, and `display_referred` output then clips. Rescaling
    the cached sums of experiment 002 gives a clip fraction of 0.968 on the reference scene (0.004 at 120 W).
  - `tools/make_reference_scene.py` therefore sets 120 W and r = 0.5. The "Smallpaint Reference" preset touches no lights:
    it renders the built-in reference scene (`reference_scene = True`), which carries smallpaint's own emission. The engine
    never rescales lights by itself.
- Area lights are emissive quads (no ghosting) with the same emission mapping. A quad emits from both faces, because the
  core adds a hit's emission whichever side the ray arrives from (amended 2026-11-03, M5 review TQ.6: this records what M5
  built).
- Sun lights are angular disks seen by escaping rays: `dot(normalize(d), sun_dir) ≥ cos(angle/2)`, with radiance
  `color · strength · emission_scale`.
  - Sun strength (W/m², around 1) and point power (W, around 1000) are three orders of magnitude apart, yet they share
    `emission_scale`. The sun and area-light unit mappings are provisional. A pre-registered M5 experiment decides them.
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
  a material containing a Bump node warns once that bump has no effect. A material whose Material Output Displacement is
  linked is rendered as Cycles renders it under `displacement_method = 'BUMP'` (`ShaderGraph::bump_from_displacement`):
  the displacement graph is evaluated at the hit and at two offsets of the ray differentials, its height is the dot
  product with the shading normal (the Geometry node's Normal, `scene/shader_graph.cpp:1080-1084`), and the resulting
  Bump normal becomes the shading normal of every closure whose Normal input is unlinked. Painterly has no true displacement before v2: `DISPLACEMENT` and `BOTH` render the
  displacement as this bump, in world space (the fallback), and each warns once, naming the deferral.
- **Typed values.** Blender stores floats as float32. For analytic primitives (§5) and, under units `smallpaint`, for ghost
  lamps, the sync reads each float32 as the double nearest the shortest decimal that names it, `float(str(float32(x)))`
  (`decimal_value`), so a value typed as 1.45 or −1.9 is the double 1.45 or −1.9 the oracle uses; a float32 without a short
  decimal name reads as itself. In `blender` units ghost lamps keep their float32 reading, so no Blender-units golden moves.
- **Filter Glossy and Caustics** (`bounce = cycles` only). The add-on passes Cycles' `blur_glossy`, `caustics_reflective`
  and `caustics_refractive` (defaults 1.0, true, true) from `scene.cycles`; `bounce = smallpaint` always uses the defaults.
  The path keeps Cycles' `min_ray_pdf`: FLT_MAX at the camera ray, then after each non-transparent bounce the minimum of
  itself and the pdf Cycles assigns the bounce direction under the hit's closure mixture (singular bounces `1e6`,
  transparent bounces no change; `kernel/integrator/shade_surface.h:609-613`). At each hit, before lobes are collected,
  when `blur_glossy != 0` and `blur_pdf = min_ray_pdf / blur_glossy < 1`, every microfacet and Ashikhmin-Shirley closure of
  the hit has its roughness raised to at least `0.5 * sqrt(1 - blur_pdf)`, as `surface_shader_eval` does
  (`kernel/integrator/surface_shader.h:185-213`, `kernel/closure/bsdf.h:666-697`). The ray differentials' widening scale
  is `min(1, blur_glossy)` (`scene/integrator.cpp:270`). Caustics: the vendored SVM drops a reflective (or refractive)
  closure on a ray that left a diffuse reflection when the matching toggle is off (`kernel/svm/closure.h`), with the
  scene's values. Shadow caustics (MNEE, `use_caustics`) are not reproduced.
- Hair, subsurface scattering and true volumes are not rendered in v1.x (they are v2). Hair closures keep their lobe
  fallback, a BSSRDF becomes its diffuse limit, and volume closures are ignored (D6 gives a volume-only material its
  boundary); the sync warns once per material that uses one.

## §7 Camera, jitter, film

**smallpaint camera** (camera type `smallpaint`, reference scenes only; `painterly.cpp:171-179, 289-293`):
```
fovx = float(PI/4);  fovy = float((h/w)·fovx)          # PI = 3.1415926536, smallpaint's macro (painterly.cpp:33)
cam  = ( ((2·row − w)/w)·tan((double)fovx) + jx,  ((2·col − h)/h)·tan((double)fovy) + jy,  −1 )
ray  = (origin 0, normalize(cam))
jx = rng_signed(seed, PURPOSE_JITTER_X, 0, row, col, pass) · jitter;  jy likewise with PURPOSE_JITTER_Y
```
- `tan` is evaluated in **double** on the float-rounded angle, as in the shipped GCC 5.4 binary that rendered the reference.
  Current libstdc++ would resolve `tan(float)` to the float overload and fold it to exactly 1.0f. The oracle and the core
  both write `tan((double)fovx)` explicitly.
- Reference `jitter = 1/700` image-plane units (`painterly.cpp:291-292`).
- Note the GUI quirk: `w` (width) scales the *row* term. The reference image is square, so this is harmless.

**smallpaint camera following the camera object** (decided 2026-11-17 by Micah). For a scene built from Blender objects,
`Camera.painterly.smallpaint_camera` selects the smallpaint camera, and its rays follow the camera object: camcr()'s normalised
direction `d_s` (jitter as above) becomes `d = R_cam→world · M_s→cam · d_s` (§1), from the camera object's world position.
Lens, sensor, shift and clip are ignored, and the image must be square. With an unrotated camera at the world origin
`R_cam→world = I`, so the map is the exact axis permutation of §1, and a scene authored in camera-aligned axes (§9) renders
bit-identically to the oracle (the build has no floating-point contraction, so permuted dot products round the same). The
built-in reference scene (`reference_scene`) keeps its rays in smallpaint space.

**Perspective camera** (Blender): built from `calc_matrix_camera` and `matrix_world`.
- **Clip.** A perspective or orthographic camera takes `(clip_start, clip_end)` in scene units (Blender's `Camera.clip_start`
  and `clip_end`). The camera ray starts on the near plane, as in Cycles: perspective
  `ray.o += clip_start · z_inv · ray.d` with `z_inv = 1 / |normalize(P_cam).z|`
  (`intern/cycles/kernel/camera/camera.h:166-169`), orthographic with the origin at camera depth `clip_start`
  (`camera.h:204-207`; `scene/camera.cpp:257`). The ray ends at depth `clip_end`: `t_max = (clip_end − clip_start) · z_inv`
  (`camera.h:170`, orthographic `:234`, with `z_inv = 1`; `scene/camera.cpp:496`). The clip applies to the camera path, in both bounce modes: the camera ray and its transparent continuations, which keep the camera's origin and direction and so share its clip, measured from the camera (Cycles keeps the ray's `tmax` and moves only `tmin` past a transparent hit, `kernel/integrator/shade_surface.h:573-576`); after the first non-transparent bounce there is no limit. Hit distances and `ray_length` are
  measured from the near plane, so Light Falloff's Linear and Quadratic outputs and Light Path's Ray Length are
  Cycles' (the golden gap measured in node batch 21). Depth and Position passes are positions, unaffected. The
  smallpaint camera has no clip.
- Jitter is the knob `jitter`, a **fraction of the camera's fitted image side** (experiment 006).
  - The displacement in pixels is uniform in `[−jitter·F, +jitter·F]` on each axis.
  - The default nearly point-samples each pixel's centre, while Cycles averages over the pixel with its filter (Gaussian,
    width 1.5 px by default). So on features a few pixels wide (a small emitter seen through a specular lobe, an edge)
    `bounce = cycles` matches Cycles only as an area integral: a statistical comparison of such features renders
    Painterly with `jitter = 0.5/F` (the whole pixel) and Cycles with a box filter of width 1 px (experiment 021).
  - F is the image side in pixels along the fitted dimension: Blender `sensor_fit` AUTO uses the larger side,
    HORIZONTAL the width, VERTICAL the height.
- Default **1/1400**. That is smallpaint's 1/700 image-plane units, whose image plane spans 2 units across the image, so
  it is 2/7 px at the 400 px reference.
- For the smallpaint camera the kernel uses image-plane units, `2·jitter`. This is exact in binary floating point.
- Why not pixels. Experiment 006 (H3, pre-registered) compared the two units on the row chain across 200, 400 and 800 px:
  - image-plane jitter keeps the look closer to resolution-independent: median |relative difference| of the texture
    keys 0.051, against 0.158 for jitter fixed in pixels (difference 0.106, 95% bootstrap interval [0.049, 0.163]);
  - texture amplitude alone: 0.0096 vs 0.097.
- With image-plane jitter, 400 and 800 px are indistinguishable: 0 of 18 texture keys differ, in both chains and also with
  zero jitter. Departures appear only against 200 px:
  - the floor's amplitude, up to −7%;
  - the back wall's along-row autocorrelation, −0.07 to −0.09 (006 H1, H4).
  Jitter fixed in pixels changes 9 of 18 keys between 400 and 800 px (006 H2).
- Units are always named. Here `1/1400` is a fraction of the fitted side. The oracle's `--jitter` and the smallpaint camera
  use image-plane units, so `2·jitter`.
- The jitter footprint is a stroke-softness control: zero jitter raises the back wall's structure amplitude by 34% at
  400 px (006). It does not decide resolution independence.

**Film.**
- The film accumulates `sum += L` per pixel in pass order.
- `chain` and `lane` determine the order *within* a pass, but each pixel's sum is always taken in increasing pass order.
- (Deferred to the render-passes work.) With the scene's Film → Transparent on, the film keeps a transparency per pixel.
  A camera-ray miss adds 1. A holdout hit on a camera ray, or on a ray that has crossed only transparent lobes, adds its
  holdout weight times throughput and ends the path, as `integrate_surface_holdout` does
  (`kernel/integrator/shade_surface.h:98-118`). Alpha = 1 − transparency / passes. Until then the film's alpha is 1 and
  a holdout renders black (§6).

**Display mapping (smallpaint).**
- `byte = min((int)sum / s, 255)` per channel: C++ truncation, then integer division by the number of completed passes
  `s` (`mainrenderdistributor.cpp:71`).
- No gamma is applied.

## §8 Output and knobs

**Output mode** (knob `output_mode`):
- `display_referred` (default): write `srgb_to_linear(min(L/255, 1))` into the Combined pass. Under Blender's
  *Standard* view transform with dither 0, this reproduces smallpaint's bytes up to rounding.
- `scene_linear`: write `L/255 · exposure`.
- In `blender` units (§6) the film writes `L / emission_gain · exposure` whatever `output_mode` says, with no transfer
  function. `output_mode` applies to `smallpaint` units only.
- The engine never changes the scene's view transform by itself. A preset or operator does that.

**Knobs** live on `PainterlyIntegrator` (C++ reflection). Blender properties are generated from them, and every default
equals the reference behaviour unless noted:

| Group | Knobs |
|---|---|
| Sampling | `chain` (Blender default `row`: same fidelity as `image`, 0.590 vs 0.589 pattern correlation, and parallel over rows; experiment 003. The reference uses `image`), `lane_length` (16; only for `chain=lane`, an artistic stroke-length control: correlation 0.13 at L=1 to 0.57 at L=128), `seed`, `seed_per_frame` (false), `passes` , `gui_threads` (8), `gui_timing_noise` (4) and `gui_window_memory_mb` (1024; performance only) for `chain = smallpaint_gui` (§3) |
| Brush | `bounce` (`smallpaint` default, or `cycles`: §4), `spiral_frame`, `spiral_rotation`, `u2_mode`, `k0_phase_lock_bits` (0; when q > 0, K0 ← K0 with its low q bits cleared) |
| Path | `alpha` (0), `max_depth` (20), `transparent_max_depth` (8; `bounce = cycles` only, §6), `filter_glossy` (1.0; `bounce = cycles` only, §6), `caustics_reflective` and `caustics_refractive` (true; `bounce = cycles` only, §6; the add-on writes all three from `scene.cycles`), `diffuse_gain` (1.0 for Blender albedos; the reference uses 0.1 with smallpaint `cl`), `emission_gain` (2), `continue_after_emitter` (true), `ray_epsilon` (1e-4), `two_sided` (true) |
| Lights | `emission_scale` (1.0: Blender light power in W is used as smallpaint emission, so a 120 W point light of radius 0.5 is the reference light; Blender's default 1000 W clips in `display_referred`, §6), `ghost_lights` (true) |
| Film | `output_mode`, `exposure`, `jitter` (1/1400 of the fitted image side, §7) |

**Presets.** "Smallpaint Reference" sets `chain smallpaint_gui` (`gui_threads 8`, `gui_timing_noise 4`), `passes 50`, `seed 0`, `units smallpaint`, `output_mode
scene_linear`, `diffuse_gain 0.1`, `spiral_frame camera`, a 400×400 image at 100 %, `dither_intensity 0`, the Raw view
and the display pins, and leaves `reference_scene` off: it is for a §9 scene built from Blender objects (§9, authoring through
Blender). "Smallpaint Reference Scene (built-in)" is the former preset, with `reference_scene` on.

## §9 Reference scene (GUI)

Objects in list order; the order is the object id used by masks (`painterly.cpp:252-262`):

| id | object | geometry | `cl` | emission | type |
|---|---|---|---|---|---|
| 0 | middle sphere | r 1.05, c (1.45, −0.75, −4.4) | (4, 8, 4) | 0 | mirror |
| 1 | right sphere | r 0.5, c (2.05, 2.0, −3.7) | (10, 10, 1) | 0 | glass |
| 2 | left sphere | r 0.6, c (1.95, −1.75, −3.1) | (4, 4, 12) | 0 | diffuse |
| 3 | bottom plane | d 2.5, n (−1, 0, 0) | (6, 6, 6) | 0 | diffuse |
| 4 | back plane | d 5.5, n (0, 0, 1) | (6, 6, 6) | 0 | diffuse |
| 5 | left plane | d 2.75, n (0, 1, 0) | (10, 2, 2) | 0 | diffuse |
| 6 | right plane | d 2.75, n (0, −1, 0) | (2, 10, 2) | 0 | diffuse |
| 7 | ceiling plane | d 3.0, n (1, 0, 0) | (6, 6, 6) | 0 | diffuse |
| 8 | front plane | d 0.5, n (0, 0, −1) | (6, 6, 6) | 0 | diffuse |
| 9 | light | r 0.5, c (−1.9, 0, −3) | (0, 0, 0) | 120 | diffuse |

- **Planes** satisfy `n·p + d = 0`, intersected as `t = −(n·o + d)/(n·d)` and accepted when `t > eps` (`painterly.cpp:84-90`).
- **Spheres** take their normal from the true centre.
- **Glass** IOR is 1.5 (GUI default; `refr_index`). The GUI defaults are 512² and 50 spp. The reference image is 400².

**Authoring §9 through Blender** (decided 2026-11-17 by Micah: the Painterly test render must be recreatable exactly through
Blender's interface, and the look is Painterly's, not Cycles').
- Spheres 0-2 and planes 3-8 are mesh objects with `painterly.shape` `SPHERE` or `PLANE` (§5). Values are typed in
  camera-aligned axes (§1, §7): a table point `(x, y, z)` is typed as the location `(y, −x, z)`, a plane normal `(n_x, n_y, n_z)`
  as `(n_y, −n_x, n_z)`, and radii and plane offsets `d` as they are. Object ids follow the sync's order; the builder and the
  artist guide name the objects so that order is the table's.
- The light (id 9) is a point lamp, Power 120 W, Radius 0.5, at (0, 1.9, −3) (the table's (−1.9, 0, −3) in camera-aligned axes),
  ghost on, units `smallpaint` (§8 Lights).
- Materials (bit-equal to the oracle's, EXACT-07 probe): mirror = Glossy BSDF, GGX, Roughness 0, Color white; glass = Glass
  BSDF, GGX, Roughness 0, Color white, IOR 1.5; diffuse = Diffuse BSDF with Color = `cl` (e.g. 4, 4, 12) and the preset's
  `diffuse_gain` 0.1.
- The camera is a camera object at the world origin with no rotation and `smallpaint_camera` on (§7); the preset's
  `spiral_frame camera` then gives `F = M_s→cam`, the oracle's `F = I` in camera-aligned axes (§1).
- **Acceptance.**
  - T1 (exact): with the preset, the Combined buffer (`scene_linear`), the K counter and the object ids are bit-identical to
    `smallpaint_oracle --scene gui --halton exact --chain omp-dynamic:8 --dyn-cost k --dyn-noise 4 --seed 0` at the same size and passes (§2: bit parity uses
    the exact generator).
  - T2 (convergence, Micah: "both render engines should converge to a nearly byte-identical render after enough cycles"):
    rendered long enough, the 8-bit image converges to the reference image; its difference to `smallpaint_painterly.ppm`
    shrinks with passes as the render's own noise does and leaves no systematic remainder. The statistical criterion is the
    EXACT-08 test's, set from the oracle convergence check.

**Standalone 2016 scene** (`--scene standalone`, for the showcase preset experiment only). It differs as follows:
- size 900², 8 spp, IOR 1.9;
- right sphere r 0.45 at (2.05, 0.8, −3.7);
- light radius `eps` (1e-4);
- sphere normal `(P − c)/r` (unnormalized);
- film `pix += c·(1/spp)` and `byte = min((int)pix, 255)` (standalone lines 264-266, 275). For a power-of-two pass count (the default 8) this equals the §7 mapping bit for bit;
- loop order `pixel-major`.
