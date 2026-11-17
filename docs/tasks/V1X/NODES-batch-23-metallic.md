# V1X-NODES batch 23: Metallic BSDF

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 3 hours, about 250 lines.

## Scope

`ShaderNodeBsdfMetallic`, Cycles `MetallicBsdfNode` (`metallic_bsdf`, `scene/shader_nodes.cpp:2223-2330`).

## What Cycles does

- Blender to Cycles: `blender/shader.cpp:620-646`: `distribution` from `custom1` (Beckmann, GGX, Multi-scatter GGX),
  `fresnel_type` from `custom2` (`CLOSURE_BSDF_PHYSICAL_CONDUCTOR` or `CLOSURE_BSDF_F82_CONDUCTOR`). Inputs: Base Color,
  Edge Tint, IOR, Extinction, Roughness, Anisotropy, Rotation, Thin Film Thickness, Thin Film IOR, Normal, Tangent
  (`MetallicBsdfNode::compile`, `shader_nodes.cpp:2293-2316`: physical conductor reads IOR and Extinction, F82 reads
  Base Color and Edge Tint). `attributes` (`:2274`) requests the tangent attribute for an anisotropic lobe;
  `simplify_settings` (`:2285`) switches off thin film.
- The kernel half exists: `collect.h:139-140` already maps the two Fresnel kinds (F82_TINT and CONDUCTOR) for Principled
  and "Metallic BSDF", and `cycles_sampled.h:30` lists metallic in the cycles-sampled set. The node has no row, so
  every material that uses it takes the constant fallback.

## Steps

1. Preconditions (inventory step 1), plus: `kernel/svm/closure.h`'s `NODE_CLOSURE_BSDF` case handles
   `CLOSURE_BSDF_PHYSICAL_CONDUCTOR` and `CLOSURE_BSDF_F82_CONDUCTOR` with `SVMNodeMetallicBsdfData`, and `collect.h`
   reads it (quote the lines). If one half is missing, stop that half and write it as a proposal in this doc.
2. Vendoring: `tools/vendor_sync.py add-fragment scene/shader_nodes.cpp node_define MetallicBsdfNode` and
   `member MetallicBsdfNode::MetallicBsdfNode`, `::attributes`, `::simplify_settings`, `::compile --params SVMCompiler`
   (and `OSLCompiler` only if the build needs it); then `make.sh vendor-check`.
3. Row `ShaderNodeBsdfMetallic` in `node_table.py`: inputs in Cycles' order, output `BSDF`, a getter for `distribution`
   and `fresnel_type` (bpy identifiers probed in step 1; add an alias only where the lowercase does not match the
   `NodeEnum`, with a citation; extend the batch-11 guard that pins BSDF identifiers). Note that the Blender node
   shows only the sockets of the active Fresnel type; unlinked hidden sockets keep their defaults.
4. Make sure the v2 deferred-closure messages (`export.py:591`) do not mention it.

## Tests

- Export tests: the row against the vendored definition; each distribution and each Fresnel type exports its enum;
  a non-default Tangent and Anisotropy export.
- Doctest `src/test/test_cycles_svm_batch_23.cpp`: the node's closure in a shader graph yields the closure type and
  `SVMNodeMetallicBsdfData` fields the vendored `compile` writes, and `collect` gives f0 at normal incidence for F82
  (`bsdf_util.h:178-184`) and `fresnel_conductor` for the physical type.
- Goldens (`golden_batch_23_scenes.py`): follow `CLOSURES-glossy.md`'s golden scenes (the lit plane, `bounce = cycles`):
  F82 GGX, physical conductor (gold IOR and Extinction), Beckmann, and Multi-GGX at roughness 0.5. A scene that misses
  the band is a "Golden gaps" entry.

## Mutations

Swap `distribution` and `fresnel_type` in the getter; map F82 to PHYSICAL; rename `Edge Tint`; drop the row's Tangent
input; each names its failing test.
