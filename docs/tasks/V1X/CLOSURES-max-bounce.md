# V1X-MAXBOUNCE: max_depth ends a path as Cycles' max_bounce, in bounce = cycles

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 2 hours, about 50 lines of code and 170 of tests. Standing rules:
`.tmp/haiku/burst-brief.md` and CLAUDE.md. Follows `CLOSURES-transparent-termination.md` (V1X-TRANSPDEPTH-c), which edits the
same loop.

## Goal

In `bounce = cycles`, stop returning 0 before intersecting at `depth >= max_depth`. Instead the next hit is the path's last
non-transparent one, as in Cycles (`docs/proposals/spec-max-bounce.md`: read it first, it has the evidence and the SPEC text,
amendment S6-1c). At that hit: add the emission; select no lobe; if the hit has transparent lobes, continue straight through
them with weight the sum of their weights (no division by a selection probability), counted as a transparent vertex; else end.
A miss adds the background. `bounce = smallpaint` is unchanged: it still returns 0 before intersecting.

## Read first

- The proposal above; `src/painterly/kernel/integrator/path.h` (the loop header `if (depth >= p.max_depth) break;`, the
  miss, the emitter check, `painterly_select_lobe`, `case LOBE_TRANSPARENT`, the header comment on scratch);
  `src/painterly/kernel/closure/lobe.h` (`painterly_select_lobe`: lobe weights are raw there, divided by `p` only on return);
  `src/painterly/integrator/path_trace.{h,cpp}` (scratch size); `src/test/test_transparent_depth.cpp` (the
  `SheetStackScene` helper and its exact comparisons).
- Cycles: `path_state.h:119-146`, `intersect_closest.h:29-100` and `:255-262`, `surface_shader.h:1262-1267`,
  `bsdf_transparent.h:30-46`, `shade_surface.h:~818-829` and `:497-499`.

## Create / Modify

- Modify `src/painterly/kernel/integrator/path.h` (the `transpterm` card's version is the base):
  1. Loop header: `if (!cycles_bounce && depth >= p.max_depth) break;`. In cycles mode nothing breaks here.
  2. Per hit, `last_bounce = cycles_bounce && depth >= p.max_depth`. After the emitter check and after the existing
     `terminate_next` test, and before `painterly_select_lobe`: when `last_bounce`, sum the weights of the lobes with
     `kind == LOBE_TRANSPARENT` (in lobe order). If there is none, record `VERTEX_END` with `e_term` and break. Otherwise
     record `VERTEX_TINT` with `e_term` and that summed weight, leave `ray.d` unchanged (straight continuation), do
     `transparent_depth++` and continue the loop (skip `painterly_select_lobe`, no hash draw, no K draw). The transparent
     budget (`terminate_next`) is tested first and still ends the path at the next hit.
  3. `depth` is not incremented by that continuation (it is a transparent vertex), so the next hit also has `last_bounce`.
  4. The miss branch is unchanged and now also runs at `depth >= max_depth` in cycles mode.
  5. Header comments: scratch holds `max_depth + 1 + max(transparent_max_depth, 1)` vertices in cycles mode (non-transparent
     vertices number at most `max_depth` plus the single last hit; transparent ones at most `max(T, 1)`), and
     `max_depth + 0` in smallpaint mode as before.
- Modify `src/painterly/integrator/path_trace.cpp` (and the comments in `path_trace.h`): scratch size
  `max_depth + 1 + max(transparent_max_depth, 1)`.
- Modify `src/test/test_transparent_depth.cpp` or add `src/test/test_max_bounce.cpp` (register it as the other tests are; copy
  the `SheetStackScene` helper idea; give the wall a diffuse lobe of weight 1 where a case must tell "emission only" from
  "shaded in full"). Do not touch `docs/spec.md`, `types.h`, `third_party/`.

Cases whose expectations change are the `transpterm` cases that assumed `max_depth` returns 0 before intersecting in cycles
mode; update them and say which in the commit message.

## Steps

1. Preconditions (quote): the loop header and `case LOBE_TRANSPARENT` in `path.h`; the scratch `resize` in `path_trace.cpp`.
   Confirm the `transpterm` card has landed (`terminate_next` exists); if not, stop and report `blocked`.
2. Implement as above. Format with `.clang-format`.
3. Doctests, `bounce = cycles`, all exact (==), emission 1, `emission_gain` 2 (a wall emits 2). Reach `depth == max_depth`
   either with `max_depth = 0` (the first hit is already past the last bounce) or with `max_depth = 1` after one
   non-transparent vertex (a glass plane with ior 1 if `painterly_glass_bounce` leaves `ray.d` unchanged for ior 1, else a
   diffuse or mirror vertex that sends the ray on to the stack; choose whichever is exact and say which):
   a. Transparent sheet (tint 0.8) in front of an emitting wall, at `max_depth` 0: radiance `2 * 0.8` (the wall's emission
      times the tint). Scratch `[0]` TINT, `[1]` END, `[2]` unrecorded. Old rule: 0.
   b. Same, wall with a diffuse lobe of weight 1 and emission 1: radiance still `2 * 0.8` and `k_consumed == 0` (the wall's
      diffuse lobe is not used).
   c. Same without the sheet: the first hit is a non-transparent hit past the last bounce: radiance is its emission only
      (`2`), `k_consumed == 0`, one VERTEX_END. A non-emitting such hit: radiance 0.
   d. A miss past the last bounce adds the background (use the fixture's background; compare with the emission-gain-scaled
      background, as the miss case of an existing test does), also behind one sheet (background times the tint).
   e. A mixed sheet (transparent weight 0.8 and diffuse weight 1) at `max_depth` 0 in front of the wall: radiance
      `2 * 0.8` exactly, not `2 * 0.8 / p` (the weight is the raw sum, no selection division), `k_consumed == 0`.
   f. Two transparent lobes on one sheet (0.5 and 0.25): the tint is `0.75` (sum), radiance `2 * 0.75`.
   g. Interaction with the transparent budget: `max_depth` 0, `transparent_max_depth` 2, three sheets then the wall: the
      wall is not reached (END at the third sheet, radiance 0), as in the `transpterm` rule.
   h. Overflow: the scratch vector sized exactly `max_depth + 1 + max(T, 1)` with a guard element after it set to a sentinel;
      unchanged after paths that use the whole bound (for example `max_depth` 1, T 8, nine sheets after one non-transparent
      vertex; and T = 0).
   i. `bounce = smallpaint`: at `depth >= max_depth` the path returns 0 before intersecting (the existing cases pass
      unedited), `k_consumed` and the vertex tables bit-identical; scratch size there stays `max_depth`.
   j. Below the budget (`max_depth` 20, depth never reaches it) the radiance and scratch of every existing cycles case are
      unchanged. Run the oracle and T5.4 (smallpaint, reference scene): unchanged.
4. Mutants (scratch copy, or apply and revert in one shell command; each must fail a named case): the loop header left as
   `if (depth >= p.max_depth) break;` for cycles (a, b, c fail); `last_bounce` selecting a lobe (b, e fail); the tint using the
   selection-divided weight (e fails); summing only the first transparent lobe (f fails); a miss at `last_bounce` returning 0
   (d fails); `last_bounce` also applied in smallpaint (i fails); the continuation incrementing `depth` (g or h fails);
   scratch sized `max_depth + max(T, 1)` (h fails with the sentinel).
5. `make.sh build lint`, then the doctest binary on the new cases and on `transparent depth*`.

## Acceptance

1. Lint and build exit 0; the doctests pass; every mutant fails. 2. Oracle, T5.4 and goldens unchanged (the coordinator's
gate; a cycles-mode golden that relied on the old return-0 rule is reported in a "Golden gaps" table, not widened).
3. `docs/spec.md` untouched by the worker. 4. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §6 max bounce` (Opus applies `docs/proposals/spec-max-bounce.md`, amendment S6-1c) and `transpterm`
(`CLOSURES-transparent-termination.md`) landed: both edit the termination of `path.h`.

## Commit

`V1X-MAXBOUNCE: max_depth ends a path as Cycles' max_bounce in bounce = cycles`.
