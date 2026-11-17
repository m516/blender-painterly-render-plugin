# V1X-EXACT-09: the artist guide section (docs)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 1 hour, about 80 lines of docs.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Create / Modify
- Modify: `docs/install.md` (new section "Recreate the test render in Blender", after the preset text at :70-91).
- Do not touch: SPEC, code.

## Steps
1. Write the nine steps of proposal §4 "Artist guide" with the value table copied from `reference.REFERENCE_SCENE` (ids 0..9: object kind,
   location, radius, normal and offset, material, `cl`), the preset name, the Shader Editor steps for the three material forms, and a
   short note that the result is bit-equal to the oracle at `--halton exact` and statistically equal to the PPM.
2. Every property name and panel label in the text must exist: grep `ui.py` and `properties.py` for each and list the greps in the report.
3. Mutant: a wrong panel label must be caught by the worker's own grep step (report it was run).

## Acceptance
`make.sh check` exit 0 (docs lint if present); gate green.

## Prerequisites
EXACT-02, 03, 04, 05, 06 landed (labels exist). Commit: `V1X-EXACT-09: artist guide for the exact reference scene`.
