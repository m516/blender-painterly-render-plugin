# V1X-TRANSPDEPTH-c: the transparent budget terminates on the next surface, as Cycles

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 2 hours, about 60 lines of code and 150 of tests. Standing rules:
`.tmp/haiku/burst-brief.md` and CLAUDE.md. Follows `CLOSURES-transparent-depth.md` (V1X-TRANSPDEPTH and -b, base `53ee6b4`).

## Goal

In `bounce = cycles`, make the transparent budget end a path where Cycles does (`docs/proposals/spec-transparent-termination.md`,
which has the evidence and the SPEC text; read it first). After a transparent vertex brings the path's transparent count to
`max(transparent_max_depth, 1)` or more, the next hit of any kind adds its emission and ends the path: no lobe selection, no K
draw. `bounce = smallpaint` and everything with no transparent vertex are unchanged.

## Read first

- The proposal above; `src/painterly/kernel/integrator/path.h` (the loop, `case LOBE_TRANSPARENT`, the header comment on
  scratch); `src/painterly/integrator/path_trace.{h,cpp}` (the scratch size, three comments);
  `src/test/test_transparent_depth.cpp` (7 cases, the `SheetStackScene` helper, every comparison exact).
- Cycles: `path_state.h:120-130`, `shade_surface.h:651-660` and its call at `:827`.

## Why no running tint product is needed (the exactness argument)

The task's first idea was that crossings past the budget stay unbounded and need a running product applied at the
terminating surface. Cycles has no such crossings: the flag set by the budget-th crossing ends the path at the very next
surface, transparent or not (`integrate_surface_terminate` tests the flag, not the closure). So the path has at most
`max(T, 1)` transparent vertices, all recorded as `VERTEX_TINT` in the scratch, plus one `VERTEX_END` for the terminating hit. The
backward evaluation then computes `e_end * w_1 * ... * w_n + sum_k (e_k * w_1 * ... * w_(k-1))`, which is Cycles'
accumulation (each surface adds emission times the throughput so far; the throughput is the product of the crossings'
weights). It is exact up to the order of floating-point operations, which is the same order as any other tint chain here.
The terminating hit's own lobes are never used, as in Cycles where emission is written before the flag test and everything
else follows it. Do not add an accumulator: it would hold state Cycles does not have.

## Create / Modify

- Modify `src/painterly/kernel/integrator/path.h`:
  1. Keep `transparent_depth`. Add `const int transparent_budget = p.transparent_max_depth > 1 ? p.transparent_max_depth : 1;`
     and the per-path condition `terminate_next = cycles_bounce && transparent_depth >= transparent_budget`. It is true only
     after a crossing (the count is >= 1) and stays true (the count only grows, and the next hit ends the path anyway).
  2. After the emitter check and before `painterly_select_lobe`: `if (terminate_next) { scratch[n++] = VERTEX_END with e_term;
     break; }`. This replaces the budget test in `case LOBE_TRANSPARENT`: delete that test, so `LOBE_TRANSPARENT` always records
     `VERTEX_TINT` and the loop's `transparent_depth++` follows.
  3. Update the header comments (scratch holds `max_depth + max(transparent_max_depth, 1)` vertices, and why: non-transparent
     vertices, including the one END, number at most `max_depth` because the loop breaks at `depth >= max_depth` before every
     intersection; transparent vertices number at most `max(T, 1)` because the count reaching that value ends the path at the
     next hit).
- Modify `src/painterly/integrator/path_trace.cpp` (and the comments in `path_trace.h`): scratch size
  `max_depth + max(transparent_max_depth, 1)`. This matters for T = 0: the old size `max_depth + 0` is overrun by one crossing.
- Modify `src/test/test_transparent_depth.cpp` (below). Do not touch `docs/spec.md`, `types.h`, `third_party/`.

## Steps

1. Preconditions (quote): the loop header and the `LOBE_TRANSPARENT` case in `path.h`; the scratch `resize` in `path_trace.cpp`.
2. Implement as above. Format with `.clang-format`.
3. Doctests. The existing helper's wall has a diffuse lobe of weight 0, which cannot tell "emission only" from "shaded in
   full". Give the helper a wall-diffuse-weight argument (0 for the old cases, 1 for the new ones) and keep the old cases'
   values. Cases, all exact (==), `bounce = cycles`:
   a. T = 0, one sheet (tint 0.8) in front of an emitting wall (emission 1, gain 2): radiance `2 * 0.8` (Cycles adds the wall's
      emission times the sheet's tint). Scratch: `[0]` TINT, `[1]` END. Replaces the -b case that expected radiance 0.
   b. T = 0, two sheets: radiance 0; `[0]` TINT, `[1]` END (the second sheet ends the path), `[2]` unrecorded.
   c. T = 0, no sheet, wall with a diffuse lobe of weight 1: the wall is shaded in full (k_consumed 1; the radiance differs from the
      emission-only value).
   d. T = 3, three sheets, wall with diffuse weight 1: radiance `2 * 0.8^3` and `k_consumed == 0` (the wall's lobe is not used);
      the old rule shaded it in full. Same with T = 8 and 8 sheets.
   e. T = 3, four sheets: ends at the fourth sheet (END at index 3), radiance 0 (unchanged from -b).
   f. Overflow: `max_depth` 1, T = 8, nine sheets, and the scratch vector sized exactly `max_depth + max(T,1)` with a guard
      element after it set to a sentinel; the sentinel is unchanged after the call. Also T = 0, `max_depth` 1, two sheets, scratch
      sized 2. (A vector sized below the bound would overrun under the mutants.)
   g. `bounce = smallpaint`: the transparent-stack table and `k_consumed` are bit-identical to the -b cases (unchanged tests
      must still pass without edits). `PainterlyPathTrace`'s scratch size is `max_depth + max(T,1)` (add a check on
      `scratch_[0].size()` if a test accessor exists, otherwise skip).
   h. Oracle and T5.4 parity: no change; run them (below).
4. Mutants (scratch copy or apply-and-revert in one shell command; each must fail a named case): the terminate test left
   inside `LOBE_TRANSPARENT` as before (a, d fail); `transparent_budget` without the `max(.,1)` (a, b fail); the terminating hit
   selecting its lobe (d fails by k_consumed); scratch sized `max_depth + T` (f fails with the sentinel or SIGABRT at T = 0);
   the terminate test applied in smallpaint mode (g fails); the count compared `>` instead of `>=` (d, e fail).
5. `make.sh build lint`, then the doctest binary on `transparent depth*`.

## Acceptance

1. Lint and build exit 0; the doctests pass; every mutant fails. 2. Oracle, T5.4 and goldens unchanged (the coordinator's gate).
3. `docs/spec.md` untouched by the worker. 4. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §6 transparent termination` (Opus applies `docs/proposals/spec-transparent-termination.md`, amendment S6-1b) and
`transpdepthb` landed (`53ee6b4`; this card edits the same code).

## Commit

`V1X-TRANSPDEPTH-c: the transparent budget terminates on the next surface, as Cycles`.
