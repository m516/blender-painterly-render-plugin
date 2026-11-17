# V1X-EXACT-07: material probe, Blender nodes reach the core with the reference weights (G6, G7)

Planned 2026-11-17 by Sonnet for a Haiku worker. Estimate: 3 hours, about 200 lines of test. This is a probe: if it finds a
difference it STOPS with a report; it does not fix the sync.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Acceptance for every card: `bash .tmp/haiku/make.sh check test-blender vendor-check audit` (plus `blender-it` where stated), mutation tests in scratch copies, and the deterministic gate `bash .tmp/haiku/gate.sh <worktree> <targets>` with its JSON pasted into the report. Source: `docs/proposals/exact-reference-in-blender.md`.

## Goal
Prove, bit for bit, that the node forms in the authoring rule (proposal §3) give the lobes of `reference.material_of`.

## Create / Modify
- Create: `tests/blender/test_exact_reference_materials.py`.
- Do not touch: any source.

## Steps
1. For each case, build a material with `bpy.data.materials.new`, `use_nodes`, a Material Output and: (a) Glossy BSDF GGX
   Roughness 0 Color (1,1,1); (b) Principled Metallic 1 Base Color white Roughness 0 (report both); (c) Glass BSDF GGX Roughness 0
   Color white IOR 1.5; (d) Principled Transmission Weight 1 white IOR 1.5 (report); (e) Diffuse BSDF Color (4,4,12), (6,6,6), (10,2,2), (2,10,2).
2. Run it through `MaterialTable` (`sync/material.py`) with the colour rows set as `sync_content` sets them under the default
   working space, and read the lobes back from the core (the hook `test_sync_lights_materials.py` uses). Assert equality with
   `reference.material_of` lobes: mirror `(1,1,1)`, glass `((1,1,1), 1.5)`, diffuse colour `cl` as float32 products of the
   float32 channels, emission of the lamp `(120,120,120)` for a 120 W point light radius 0.5 in units smallpaint, exposure 0,
   emission_scale 1.
3. Also assert the colour rows of the default working space are the exact identity (else report their values).
4. Each assertion that fails is recorded as `xfail` with its measured values and listed in the report; the worker does not edit
   sources. Cases (a), (c), (e) must pass for the proposal to hold; (b) and (d) are informational.
5. Mutants: a test case with Color (0.99,1,1) must fail; roughness 0.05 must fail.

## Acceptance
Targets exit 0; the report lists pass/xfail per case with numbers.

## Prerequisites
None. Commit: `V1X-EXACT-07: probe of node materials against the reference lobes`.
