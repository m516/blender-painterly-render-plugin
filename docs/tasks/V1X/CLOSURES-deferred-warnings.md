# V1X-V2WARN: hair, subsurface and volume closures warn (D10, M2)

Planned 2026-11-16 by Sonnet for a Haiku worker. Estimate: 2 hours, about 150 lines changed.
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Source: `docs/decisions/V1X-rulings-2026-11-16.md` D10 and M2
("hair, subsurface and true volumes are deferred to v2, with today's fallbacks and a warning").

## Goal

Hair, subsurface and true volumes keep today's fallbacks: a hair closure maps as `collect.h` maps it, a BSSRDF becomes its
diffuse limit (`collect.h`, the policy comment), and volume closures on a surface are ignored (as Cycles ignores them,
`kernel/svm/closure.h:1311-1312`). After this card the sync warns once per material that uses one of them, naming the
material, the node and the fallback. (A volume-only material is V1X-VOLUMEPASS's.)

## Read first

- SPEC §6 "Blender extras" as amended (S6-4, the v2 bullet).
- `src/painterly/kernel/svm/collect.h` (`painterly_svm_lobe_kind`, `num_dropped`), `src/blender/addon/sync/shader/export.py`
  (the existing warning functions: `unprovided_output_messages`, the Bump messages), `src/blender/addon/sync/material.py`
  (`MaterialTable._record`, the once-per-material rule), `src/blender/addon/sync/shader/node_table.py` (rows of the Principled
  BSDF, Subsurface-using BSDFs, Hair BSDFs, Volume nodes), `tests/blender/test_sync_node_materials.py` (message style).

## Amendment (Opus rulings, 2026-11-16, V1X-V2WARN-b)

1. The rules fire for any use in the graph: a closure that the Material Output reaches through any input (behind Add
   Shader or Mix Shader, or inside a node group after flattening), once per (material, rule), naming the first such node.
   A volume-only material is still V1X-VOLUMEPASS's (D6).
2. The volume rule covers all four volume nodes: Volume Scatter, Volume Absorption, Volume Coefficients
   (`ShaderNodeVolumeCoefficients`, `intern/cycles/blender/shader.cpp:807`) and Principled Volume (`ShaderNodeVolumePrincipled`).
3. The messages say what happens. A Principled BSDF with Subsurface Weight keeps the node path and "renders its Subsurface
   Weight as its diffuse limit". Hair BSDFs, the Subsurface Scattering node and the volume nodes have no node-table row, so
   the whole material takes the constant fallback, and the message says the closure is not rendered in v1.x and the
   material uses constant values. A Principled in such a material gets the fallback wording, not the diffuse-limit one.
4. Idname: `ShaderNodeVolumePrincipled`.

## Create / Modify

- Modify: `src/blender/addon/sync/shader/export.py` (a `deferred_closure_messages(tree)` returning one message per
  (node, reason)), `src/blender/addon/sync/material.py` (record them like `tiled_image_messages`),
  `src/blender/addon/sync/world.py` only if the world can use a volume node (it ignores them: say so in the commit).
- Create: `tests/blender/test_sync_deferred_closures.py`.
- Do not touch: kernel, `_painterly.pyi`, `third_party/`, `docs/spec.md`.

## Steps

1. Preconditions (quote): the bpy identifiers of the nodes involved: `ShaderNodeBsdfHair`, `ShaderNodeBsdfHairPrincipled`,
   `ShaderNodeSubsurfaceScattering`, `ShaderNodeVolumeScatter`, `ShaderNodeVolumeAbsorption`, `ShaderNodeVolumePrincipled`,
   and Principled BSDF's `Subsurface Weight` input; which of them have rows in `node_table.py`.
2. Rules. Hair nodes (any hair BSDF in the surface graph): "hair is not rendered; it uses the fallback lobe". Subsurface
   Scattering node, or Principled with a linked or non-zero `Subsurface Weight`: "subsurface is not rendered; it renders as
   its diffuse limit". A Volume Scatter, Volume Absorption or Principled Volume node linked to a Volume input of a material
   whose Surface is linked: "the volume is not rendered". Each message once per material.
3. Tests: one per rule, one for none of them (a plain Principled warns nothing new), once per material for two such nodes.
4. Mutations (scratch copies; each fails): Subsurface Weight 0 still warning; the hair rule removed; two messages for one
   node; the message missing the material name.
5. `make.sh check test-blender vendor-check audit`.

## Acceptance

1. All targets exit 0; no render changes. 2. Tests pass; mutants fail. 3. Gate green for the committed HEAD.

## Prerequisites

`steward: SPEC §6` (S6-4).

## Commit

`V1X-V2WARN: hair, subsurface and volume closures warn once per material (SPEC §6, D10)`.
