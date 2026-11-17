# Proposed SPEC amendment: max_depth ends a path as Cycles' max_bounce does, in bounce = cycles (for Opus)

Drafted 2026-11-17 by Sonnet (task maxbounce), base `f9e3e78`. Status: **proposed**. `docs/spec.md` is not edited here.
Opus's ruling of 2026-11-17: in `bounce = cycles` the `max_depth` budget ends a path as Cycles ends it at `max_bounce`;
`bounce = smallpaint` keeps `if depth ≥ max_depth: return 0` before intersecting (smallpaint fidelity).

## What Cycles does (Blender 5.2.2, `intern/cycles/`)

1. Scene setup: `kintegrator->max_bounce = max_bounce + 1` (`scene/integrator.cpp:222`, "so that a bounce of 0 indicates no
   global illumination"). The first surface hit of a camera ray scatters once, so after `max_bounce + 1` scatters the flag
   below is set.
2. `path_state_next` (`kernel/integrator/path_state.h:143-146`), for a non-transparent, non-portal label: `bounce + 1`, and
   when that is `>= max_bounce` it sets `PATH_RAY_TERMINATE_AFTER_TRANSPARENT`. A transparent or portal label returns
   earlier (`:119-140`) and changes neither `bounce` nor this flag.
3. The ray is still traced. `integrator_intersect_terminate` (`intersect_closest.h:29-100`) does not read this flag (it only
   sets it itself for AO, `:36-45`), and `integrator_intersect_next_kernel` goes to the surface kernel for a hit and to
   `integrator_path_terminate` only when that function returns true (`:255-262`). A miss shades the background as usual.
4. `PATH_RAY_TERMINATE` includes the flag (`kernel/types.h:236`). `surface_shader_eval` (`surface_shader.h:1262-1267`) then
   sets `max_closures = 0`: no closure is stored, so there is no diffuse or glossy lobe, no direct light and no bounce at
   that hit. `bsdf_transparent_setup` (`closure/bsdf_transparent.h:40-46`, merge at `:30-38`) is the exception: with the flag
   it raises `num_closure_left` to 1 so the transparent closure is still stored (the merge sums the weights of all
   transparent closures of the hit).
5. `integrate_surface` (`kernel/integrator/shade_surface.h:~818-829`) writes the hit's emission before anything else, so
   emission is always added. `integrate_surface_terminate` (`:651-660`) does not end the path on this flag (it tests
   `PATH_RAY_TERMINATE_ON_NEXT_SURFACE` and the continuation probability). The path continues only if
   `integrate_surface_bsdf_bssrdf_bounce` finds a closure (`:497-499`): only a transparent one can exist, and it is sampled
   with probability 1 (it is the only closure), so the throughput is multiplied by the sum of the hit's transparent weights.
   Then `path_state_next` takes the transparent branch and the transparent budget applies as usual.

Result: after the last bounce, a path adds emission at every hit, passes through transparent surfaces (each multiplying the
throughput by its transparent weight, counting against `transparent_max_depth`), and ends at the first hit with no
transparent closure. The end is silent: the non-transparent part of a mixed material contributes nothing.

## Where SPEC text is affected

- §6 "Termination and hits": the `max_depth` bullet and the last sentences of the `bounce = cycles` bullet, below.
- §2 (`PURPOSE_CLOSURE`): a hit past the last bounce selects no lobe, so it draws no hash. Hits before it are unchanged.
- §8 knob row: unaffected, except that `max_depth` now means something in `bounce = cycles` for hits, not rays (below).
- `max_depth = D` in `bounce = cycles` equals Cycles' `max_bounce = D - 1` (point 1).

## Amendment S6-1c (§6)

Both current texts are at `docs/spec.md` at `f9e3e78` and each occurs exactly once (checked with `grep -c`).

Current text A, `docs/spec.md:230`:

```
- `if depth ≥ max_depth: return 0` *before* intersecting. `max_depth` is a knob, reference value 20.
```

Replacement A:

```
- In `bounce = smallpaint`: `if depth ≥ max_depth: return 0` *before* intersecting. `max_depth` is a knob, reference value
  20. In `bounce = cycles` the budget works as the next bullet says.
```

Current text B, the two last sentences of the `bounce = cycles` bullet, `docs/spec.md:243-244`:

```
  `max(transparent_max_depth, 1)` transparent vertices. `depth ≥ max_depth` still returns 0 before intersecting. In
  `bounce = smallpaint` every vertex counts against `max_depth`, as before, and `transparent_max_depth` is unused.
```

Replacement B:

```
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
```

Note for the steward: the last hit's `PURPOSE_CLOSURE` hash is not drawn, so the vertex index rule in the bullet stays true
for every hit that does select.
