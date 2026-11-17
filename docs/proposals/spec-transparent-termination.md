# Proposed SPEC amendment: the transparent budget terminates on the next surface, as Cycles (for Opus)

Drafted 2026-11-17 by Sonnet (task transpdepthc), base `53ee6b4`. Status: **proposed**. `docs/spec.md` is not edited here.
It replaces the amendment in `docs/tasks/V1X/CLOSURES-transparent-depth.md` (follow-up section) and Opus's earlier ruling,
which both describe a rule Cycles does not have.

## What Cycles does (Blender 5.2.2, `intern/cycles/kernel/integrator/`)

1. `path_state_next` (`path_state.h:120-130`): on a transparent or ray-portal label it increments `transparent_bounce`
   (cumulative over the whole path; never reset, `path_state.h:51` is the only reset) and, when the new value is
   `>= transparent_max_bounce`, sets `PATH_RAY_TERMINATE_ON_NEXT_SURFACE`. The FIXME at `:123-124` says the knob could be
   0 but the count is at least 1 here: so with a knob of 0 Cycles still crosses one transparent surface, and the flag
   is set by that crossing. An opaque hit with no transparent crossing before it never sees the flag.
2. `integrate_surface` (`shade_surface.h:~813-827`): at every surface, whatever its closures, it writes the emission
   (`integrate_surface_emission`) and then calls `integrate_surface_terminate`, which treats the flag as continuation
   probability 0 (`:651-660`) and ends the path. Direct light, closure sampling and the bounce all come after that call
   (`:843-880`), so the terminating surface contributes its emission only.
3. The flag does not discriminate between a transparent and a non-transparent surface. A transparent surface met with the
   flag set also ends the path (emission only). There is no "transparent surfaces in between keep passing". Hence no
   transparent crossing exists past the budget: at most `max(transparent_max_bounces, 1)` crossings happen, then the next
   surface ends the path. (`integrator_intersect_terminate`, `intersect_closest.h:28-100`, does not look at this flag; a
   miss shades the background as usual.)
4. Throughput: each crossing multiplies `throughput` by the transparent closure's weight (`shade_surface.h:~600`); the
   terminating surface's emission is added times that throughput. The sheet's own emission, if any, is added at each
   sheet with the throughput so far.

Cycles' random termination on transparent paths (`path_state_continuation_probability`, `path_state.h:270-297`,
`transparent_min_bounce`) is unbiased in expectation and is not modelled (Painterly has no Russian roulette); not a
change here. Cycles' `max_bounce` handling (`TERMINATE_AFTER_TRANSPARENT`, `path_state.h:144-146`) differs from Painterly's
`return 0` before intersecting at `depth >= max_depth`, and stays as it is: a separate question.

## Where SPEC text is affected

- §6 "Termination and hits", the `bounce = cycles` bullet: replaced below.
- §2 (`PURPOSE_CLOSURE`, `docs/spec.md:64`): unaffected. The terminating hit selects no lobe, so it draws no hash; the
  vertex index `depth + transparent_depth` is unchanged for every hit that does select.
- §8 knob row (`docs/spec.md:444`): unaffected (`transparent_max_depth` default 8, "`bounce = cycles` only, §6").

## Amendment S6-1b (§6)

Current text, `docs/spec.md:231-236` at `53ee6b4` (occurs once):

```
- In `bounce = cycles`, a vertex whose lobe is `transparent` (including a volume-only material, D6, and a ray portal)
  does not count against `max_depth`. It counts against `transparent_max_depth` (knob, default 8: Cycles'
  `transparent_max_bounces`, `intern/cycles/blender/addon/properties.py:784-789`). The path ends with 0 when either
  budget is exhausted before intersecting. `depth` in §2, §4 and §6 means the non-transparent bounce count, except that
  the `PURPOSE_CLOSURE` hash takes the vertex index `depth + transparent_depth`. In `bounce = smallpaint` every vertex
  counts against `max_depth`, as before, and `transparent_max_depth` is unused.
```

Replacement:

```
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
  `max(transparent_max_depth, 1)` transparent vertices. `depth ≥ max_depth` still returns 0 before intersecting. In
  `bounce = smallpaint` every vertex counts against `max_depth`, as before, and `transparent_max_depth` is unused.
```

## Deltas from the code at `53ee6b4`

| Case (`bounce = cycles`) | `53ee6b4` | Cycles and this text |
|---|---|---|
| budget T, T sheets, then a wall with a diffuse lobe | wall shaded in full (diffuse bounce, direct K draw) | wall adds emission only; path ends |
| T = 0, one sheet, then an emitting wall | path ends at the sheet: radiance 0 | sheet crossed, wall's emission times the tint |
| T = 0, two sheets | ends at sheet 1 | crosses sheet 1, ends at sheet 2 (emission only) |
| T sheets then a sheet | ends at the (T+1)th sheet | same |
| opaque wall, no sheet, any T | shaded in full | same |

No transparent crossing exists past the budget, so no tint needs accumulating outside the scratch (the card's
`CLOSURES-transparent-termination.md` says why). The scratch needs `max_depth + max(T, 1)` vertices, one more than now when T = 0.
