# V1X-TRANSPDEPTH: transparent bounces counted separately from `max_depth` (D5)

Planned 2026-11-16 by Sonnet for a Haiku worker, from part B of `burst/v1x-closures:docs/tasks/V1X/CLOSURES-transmission.md`
and decision D5 option (b): `transparent_max_depth` (default 8, Cycles' default) in `bounce = cycles`; the
closure-selection hash takes depth and transparent depth together. Estimate: 4 hours, about 300 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md.

## Goal

In `bounce = cycles`, a vertex whose lobe is `transparent` does not count against `max_depth`. It counts against the new
knob `transparent_max_depth` (default 8: Cycles' `transparent_max_bounces`, `blender/addon/properties.py:784-789`; Cycles
`path_state.h:118-140` counts it separately). The path ends with 0 when either budget is exhausted before intersecting.
`depth` in §2, §4 and §6 means the non-transparent bounce count, except that the `PURPOSE_CLOSURE` hash takes the vertex
index `depth + transparent_depth` (otherwise two stacked 50/50 transparent/diffuse sheets draw the same `u` at the same
depth: P(both transparent) = 0.5 instead of 0.25, a bias). In `bounce = smallpaint` nothing changes (every vertex counts
against `max_depth`, the hash takes `depth`). Bit-identical parity in smallpaint mode.

## Read first

- SPEC §2 (`PURPOSE_CLOSURE`), §6 "Termination and hits", §8 knob table, as amended (S2-1, S6-1, S8-1); the draft D5 memo.
- `src/painterly/kernel/integrator/path.h` (the loop, `scratch`), `src/painterly/kernel/closure/lobe.h` (the selection
  hash argument), `src/painterly/integrator/path_trace.{h,cpp}` (`scratch_`, `max_depth` vertices per worker: find every
  allocation with `grep -rn scratch src/painterly src/blender`), `src/painterly/scene/integrator.{h,cpp}` (sockets;
  `bounce` and `max_depth` are the patterns), `src/painterly/kernel/types.h:136-` (`KernelPainterlyIntegrator`).
- `tests/core/test_api_contract.py` (socket list), `tests/blender/test_ui_surface.py`, `src/test/test_scene.cpp:37-59`
  (`SOCKET_NAMES`, `NUM_SOCKETS`).

## Create / Modify

- Modify: `src/painterly/kernel/types.h` (CONTRACT: the `int transparent_max_depth` field of `KernelPainterlyIntegrator`,
  after `max_depth`; nothing else), `src/painterly/scene/integrator.{h,cpp}` (the socket "Transparent Max Depth", default 8,
  min 0, group "Path", a UI description naming SPEC §6 and Cycles' default), `src/painterly/kernel/integrator/path.h`,
  `src/painterly/kernel/closure/lobe.h` (the hash argument is passed in), `src/painterly/integrator/path_trace.{h,cpp}`
  (scratch of `max_depth + transparent_max_depth` vertices), `src/test/test_scene.cpp` (`SOCKET_NAMES` in the socket order
  of `integrator.cpp`, `NUM_SOCKETS` follows), `src/test/test_path.cpp`, `tests/core/test_api_contract.py`,
  `tests/blender/test_ui_surface.py` (if it lists the panel), `src/blender/addon/ui.py` only if the Path panel lists
  properties by hand (it is generated from the sockets: check).
- Create: `src/test/test_transparent_depth.cpp` (registered in `src/test/CMakeLists.txt`), `tests/blender_it/test_cycles_transparent.py` (slow).
- Do not touch: `_painterly.pyi` (sockets are reflected, not listed in the pyi: `integrator_sockets()`), `third_party/`,
  `src/app/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): the socket list from `_painterly.integrator_sockets()`; the loop header and the
   `painterly_select_lobe` call in `path.h`; every `scratch` allocation.
2. Socket and field (the BOUNCE card's pattern, `docs/tasks/V1X/BOUNCE-cycles-consistent-bounce.md`). Format every changed
   C++ file with `.clang-format`.
3. Loop. Split the counter: `depth` (non-transparent) and `transparent_depth`. In `bounce = cycles`: a `LOBE_TRANSPARENT`
   vertex increments only `transparent_depth`; before intersecting, return 0 if `depth >= max_depth` or
   `transparent_depth >= transparent_max_depth`. `k_f`, `PURPOSE_BOUNCE_SHIFT` and the `max_depth` stride use `depth`.
   `PURPOSE_CLOSURE` takes `depth + transparent_depth`. In `bounce = smallpaint` the loop is the existing code: a
   transparent vertex increments `depth` (keep the original `for (int depth ...)` form there by branching on the mode
   outside the arithmetic, so the smallpaint arithmetic is textually unchanged).
4. Doctests (`test_transparent_depth.cpp`): `bounce = smallpaint`: a fixed table of transparent paths (a 3-sheet
   transparent stack, mixed with diffuse) is bit-identical to `main`, `k_consumed` included. `bounce = cycles`:
   with `max_depth = 2` and `transparent_max_depth = 3`, a stack of 3 transparent sheets in front of a diffuse wall still
   reaches the wall, and in smallpaint mode it does not; a 4th sheet is not passed; two stacked 50/50 sheets receive
   different `PURPOSE_CLOSURE` inputs (the hazard); the socket's default is 8.
5. Slow test: a plane of three stacked Transparent BSDF sheets (tint 0.8) in front of a diffuse wall under a constant
   world, `bounce = cycles`, Painterly `max_depth` 4 and `transparent_max_depth` 8; Cycles Max Bounces 4, Transparent 8
   (Clamp 0); keys: the wall seen through the stack, eroded; n = 8 seeds at 256 passes vs 8 Cycles seeds at 512,
   `compare_ensembles` at alpha 0.01 with the power guard. Assert no key rejected, and that `bounce = smallpaint` with
   `max_depth` 2 is rejected (it cannot reach the wall). Fix the scene first; quote runtime and ratios.
6. Mutations (scratch copies; each fails): transparent counted against `max_depth` in cycles mode; the hash taking `depth`
   alone in cycles mode; `transparent_max_depth` ignored; scratch sized `max_depth` only; the smallpaint branch changed.
7. `make.sh check test-blender blender-it vendor-check audit`.

## Acceptance

1. All targets exit 0; oracle, T5.4 and goldens unchanged. 2. Doctests pass; mutants fail.
3. The slow test passes. 4. The socket "Transparent Max Depth" appears in the Painterly panel with default 8; `types.h`
changes by that field only. 5. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §6` (S2-1, S6-1), `steward: SPEC §8` (S8-1). Order hint: after V1X-LIGHTPATH if both are ready (they edit
`path.h`'s loop), and before V1X-VOLUMEPASS's slow check.

## Commit

`V1X-TRANSPDEPTH: transparent bounces counted separately from max_depth (SPEC §6, D5)`.

## Follow-up V1X-TRANSPDEPTH-b: the transparent budget ends a path where the code now ends it

Open question (b) of the V1X-TRANSPDEPTH landing (Opus's ruling): with `transparent_max_depth = 0` in `bounce = cycles`,
the old check returned 0 before intersecting, so no path ever shaded an opaque surface. The code now checks the budget at
the transparent continuation, after the hit is intersected.

Implemented rule (`src/painterly/kernel/integrator/path.h`, `case LOBE_TRANSPARENT`): in `bounce = cycles`, a hit whose
selected lobe is `transparent` ends the path at that hit, with the hit's emission and no continuation, when
`transparent_depth >= transparent_max_depth` (that is, when the continuation would be transparent bounce
`transparent_max_depth + 1`). Otherwise the continuation is taken as before. The walk no longer returns 0 before
intersecting for the transparent budget; `depth >= max_depth` still returns 0 before intersecting, and smallpaint mode is
unchanged. Scratch sizing max_depth + transparent_max_depth is still exact: the final VERTEX_END is recorded only while
depth < max_depth, and transparent vertices number at most transparent_max_depth.

Consequences the reviewer should weigh (see the open question below): a transparent sheet beyond the budget is not
crossed, and the path ends at that sheet.

### Proposed SPEC amendment (for the steward; docs/spec.md not edited by this worker)

Replace the sentence in docs/spec.md §6 "Termination and hits" that begins "The path ends with 0 when either budget is
exhausted before intersecting." (docs/spec.md:233-234) with:

> The walk returns 0 before intersecting when `depth ≥ max_depth`. In `bounce = cycles`, a hit whose lobe is
> `transparent` ends the path at that hit, after its emission and without continuing, when `transparent_depth ≥
> transparent_max_depth`; otherwise the transparent continuation is taken and counts against `transparent_max_depth`.

### Open question for Opus: Cycles' rule differs from this one past the budget

Cycles does not end the path at the transparent surface that exceeds the budget. `path_state_next` sets
`PATH_RAY_TERMINATE_ON_NEXT_SURFACE` on the continuation whose `transparent_bounce` reaches `transparent_max_bounce`
(`intern/cycles/kernel/integrator/path_state.h:121-130`, the FIXME there notes that 0 is reachable). That flag makes the
next surface that is not transparent shade its emission and then end the path (`shade_surface.h:654`, and
`integrate_surface_terminate`). A transparent surface does not end the path on the flag. So in Cycles, with
`transparent_max_bounces = 0`, a sheet in front of an emitting wall passes through and the wall's emission is added,
where this rule ends the path at the sheet and gives 0. Matching Cycles exactly needs the transparent crossings past the
budget to stay unbounded (they are not counted against the scratch), which the fixed scratch of max_depth +
transparent_max_depth vertices cannot hold without a different accumulation of tint vertices. This branch implements the
rule as the ruling states it, and the doctests encode that rule.
