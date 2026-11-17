# V1X-EXACT-11: the chain `smallpaint_gui` (the 2017 GUI build's OpenMP schedule)

Written 2026-11-17 by Opus after experiments 024-027 (branches task/restart024, task/dynamic025, task/random026,
task/robust027). For a Haiku worker. Estimate: 5 hours, about 400 lines. Micah's bar: "both render engines should converge
to a nearly byte-identical render after enough cycles". With this chain the oracle's per-region floors against
`tests/data/reference/smallpaint_painterly.ppm` drop to b ≈ 1.2 (interior) and ≈ 10.3 (top 40 rows) on three seeds, against
1.47 and 48.0 for `image`.

## Contract and SPEC (already done by Opus in the commit that carries this card; do not edit them)
- `src/painterly/kernel/types.h`: `PURPOSE_GUI_TIMING = 6`, `CHAIN_SMALLPAINT_GUI = 3`, `KernelPainterlyIntegrator::gui_threads`
  and `::gui_timing_noise`.
- `docs/spec.md` §2 (the purpose), §3 (the chain, normative: read it first), §8 (the preset), §9 (T1 now against the oracle's
  `--chain omp-dynamic:8 --dyn-cost k --dyn-noise 4`).

## Create / Modify
- `src/painterly/scene/integrator.{h,cpp}`: the enum value `smallpaint_gui` in `chain`; sockets `gui_threads` (int, min 1,
  default 8, group Sampling, ui_name "GUI Threads") and `gui_timing_noise` (float, min 0, default 4, group Sampling, ui_name
  "GUI Timing Noise"), each with a description citing SPEC §3 and experiments 024 and 027; copy them into the kernel struct.
- The pass driver (where chains start: `painterly_chain_start`, `src/painterly/integrator/path_trace.cpp` and its lane/row
  dispatch): for `CHAIN_SMALLPAINT_GUI`, trace one pass's rows in dispatch order exactly as SPEC §3 says. Port the oracle's
  `omp-dynamic` scheduler (src/app/smallpaint_oracle.cpp, the `ChainKind::omp_dynamic` branch with `--dyn-cost k` and
  `--dyn-noise E`) expression for expression: the per-thread K and clock, the argmin with ties to the lowest id, the cost
  `k_row * (1 + E * u)`, u from `PURPOSE_GUI_TIMING` with (row, 0, pass). Passes are independent (every thread restarts K at 0
  each pass), so different passes may run on different worker threads; rows within a pass run in dispatch order.
- `src/app/smallpaint_oracle_hash.h` and `src/app/CHANGES.md`: the oracle's `PURPOSE_DYN_NOISE` becomes 6 (it was 5, which the
  core uses for `PURPOSE_BOUNCE_SHIFT`); name it `PURPOSE_GUI_TIMING` with a comment pointing to SPEC §2. This changes only the
  noise realisation of experiments 026-027; the coordinator re-checks their seed-0 floors.
- `src/blender/addon/ui.py` (draw the two knobs under Sampling when chain is `smallpaint_gui`, as `lane_length` is drawn for
  `lane`), and the preset `src/blender/addon/presets/painterly/render/Smallpaint_Reference.py` (chain `smallpaint_gui`,
  `gui_threads` 8, `gui_timing_noise` 4).
- `tests/blender_it/test_exact_reference_blend.py` (EXACT-08): the oracle side of the fast and preset exact tests uses
  `--chain omp-dynamic:8 --dyn-cost k --dyn-noise 4` (plus `--halton exact` as before); the convergence report also prints the
  floors for this chain.
- New tests: a core-vs-oracle test (the pattern of `tests/core/test_oracle_parity.py`) at 64 px, 4 passes, for
  (T, E) in (1, 0), (2, 0), (8, 0), (8, 4), (3, 1.5): Combined, `k_consumed` and object ids bit-identical; socket tests for the
  two knobs (defaults, ranges, reflection in `integrator_sockets()`); UI and preset tests.

## Mutants (scratch copies; each must fail a test; restore with a fresh mtime)
1. Ties go to the highest thread id. 2. The noise multiplies the clock instead of the row's cost. 3. K is not restarted at
the start of a pass. 4. u uses purpose 5. 5. The preset keeps chain `image`.

## Acceptance
`bash .tmp/haiku/make.sh check test-blender vendor-check audit`; the new core-vs-oracle test; `tests/core/test_oracle_parity.py`
and `tests/oracle/test_oracle_contract.py` unchanged and passing; with BLENDER set,
`tests/blender_it/test_exact_reference_blend.py` (fast and preset; the ensemble and convergence parts are slow: run them in the
background only if you wait for them in the same session, else report their timing); goldens unchanged.

Commit: `V1X-EXACT-11: the chain smallpaint_gui (the 2017 GUI build's OpenMP schedule; SPEC §3)`.
