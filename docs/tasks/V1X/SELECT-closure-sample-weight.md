# V1X-SELECT: closure selection by Cycles' sample weight in `bounce = cycles` (R5)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 2 hours, about 120 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` R5;
`docs/tasks/V1X/COLOUR-working-space-and-image-spaces.md` ("Proposed SPEC §6 amendment").

## Goal

`painterly_select_lobe` picks a lobe with probability proportional to the Rec.709 luma of its weight. In
`bounce = cycles` it picks with Cycles' closure sample weight, the channel mean `(max(w_r,0) + max(w_g,0) + max(w_b,0)) / 3`
(`kernel/closure/alloc.h:55-62`), in every working space. `bounce = smallpaint` keeps the luma (v1.0, bit-identical). The
expectation is the same under any positive weighting; only noise and stroke pattern change (selection never touches K).

## Read first

- SPEC §6 "Materials are lobe mixtures" and the proposed replacement (S6-2).
- `src/painterly/kernel/closure/lobe.h` (`painterly_luminance`, `painterly_select_lobe`, lines 20-100), its callers:
  `src/painterly/kernel/integrator/path.h:126`, `src/test/test_path.cpp:526-545`, `src/test/test_triangle_diagnostics.cpp:362`,
  `src/test/bench_render.cpp:675`.
- The COLOUR card's table of p(red) for two lobes (0.2292 luma, 0.5 channel mean).

## Create / Modify

- Modify: `src/painterly/kernel/closure/lobe.h` (a `painterly_lobe_sample_weight(p, w)` helper, and the selection reading
  `kg->data->integrator.bounce`), `src/test/test_path.cpp` (selection doctests), `src/painterly/kernel/types.h` only if
  `bounce` is not yet readable there (it is: `KernelPainterlyIntegrator::bounce`; do not edit `types.h`).
- Create: `tests/blender_it/test_cycles_select.py` (slow).
- Do not touch: `_painterly.pyi`, `types.h`, `third_party/`, the oracle, `docs/spec.md`.

## Steps

1. Preconditions (quote): `painterly_select_lobe`'s signature and the existing selection doctests' names.
2. Implement. In `bounce = smallpaint` the code path must be the existing arithmetic, untouched (`painterly_luminance`
   per lobe, same summation order). In `bounce = cycles` use `s(w) = (max(w.x,0) + max(w.y,0) + max(w.z,0)) / 3.0` in
   double, the same cumulative-sum search, the same uniform choice when the total is 0, and `p = s(chosen) / total`. Keep
   `chosen.weight = chosen.weight / p`. Name the constant 3.0 (`PAINTERLY_CHANNEL_COUNT`) and cite `alloc.h:55-62`.
3. Doctests: smallpaint mode bit-identical to `main` for a stored table of (weights, u) inputs; cycles mode: two lobes
   (1,0,0) and (0,1,0) are chosen with p = 0.5 each (check the returned weight is 2x), a negative channel is clamped to 0,
   three equal lobes give p = 1/3, all-zero weights choose uniformly, a one-lobe material is untouched.
4. Slow test: a furnace sphere with a Principled BSDF whose Base Color is saturated red, Metallic 0 and Specular 0.5
   (two lobes, diffuse and specular with very different luma and channel mean), `bounce = cycles`, n = 8 seeds at 256
   passes against Cycles 8 seeds at 512 (Clamp 0), key = the sphere's eroded mask mean, `compare_ensembles` at alpha 0.01
   (power guard). Assert no rejection. Also report the variance ratio of Painterly's per-seed means against the luma
   rule (run both; report only, no assertion). Quote the runtime.
5. Mutations (scratch copy; each fails): luma used in cycles mode; negative channels not clamped; the mean divided by
   2; the smallpaint branch uses the mean.
6. `make.sh check test-blender blender-it vendor-check audit`.

## Acceptance

1. All targets exit 0; oracle and T5.4 parity unchanged; every mutant fails a test.
2. The slow test passes. 3. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §6` (S6-2). Order hint: before V1X-GLOSSY (which returns the choice's index and `p_k`).

## Commit

`V1X-SELECT: closure selection by Cycles' sample weight in bounce = cycles (SPEC §6, R5)`.
