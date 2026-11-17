# V1X-EXACT-01: decimal reading of float32 Blender values (G3)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 1 hour, about 60 lines.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
A helper `decimal_value(x: float) -> float` returning `float(str(np.float32(x)))`, and a vector form, so later cards read a
typed 1.45 as the double 1.45.

## Create / Modify
- Create: `src/blender/addon/sync/decimal.py`, `tests/blender/test_sync_decimal.py`.
- Do not touch: any other file, SPEC, CONTRACT files.

## Steps
1. `decimal_value(x)`: `float(str(np.float32(x)))`; `decimal_vector(v)` maps it over three channels and returns a tuple.
2. Tests: `decimal_value(np.float32(1.45)) == 1.45`, same for -1.9, -4.4, 0.6, 1.05, 2.05, 1.95, 0.75, 2.75, 5.5; a float32 with
   no short name (e.g. `np.float32(1/3)`) returns `float(np.float32(1/3))`; 0.0, -0.0 sign kept; inf and nan pass through
   unchanged (no exception).
3. Mutants (each must fail): use `float(x)` only; use `round(x, 3)`; drop the float32 cast.

## Acceptance
`make.sh check test-blender vendor-check audit` exit 0; mutants fail; gate green.

## Prerequisites
None. Commit: `V1X-EXACT-01: decimal reading of float32 values (SPEC §6 proposed)`.
