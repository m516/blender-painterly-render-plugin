# V1X-NODES batch 30: Ambient Occlusion and Bevel

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 4 hours, about 300 lines; step 1 is a feasibility probe.

## Scope

`ShaderNodeAmbientOcclusion` (`AmbientOcclusionNode`, `scene/shader_nodes.cpp:3215-3270`) and `ShaderNodeBevel` (`BevelNode`,
`:7987-8020`).

## What Cycles does

- AO: `blender/shader.cpp:776-781`: `samples = custom1`, `inside` and `only_local` from `custom2` bits. Inputs `Color`,
  `Distance` (1), `Normal`; outputs `Color`, `AO`. `svm_node_ao` (`kernel/svm/ao.h:102-`) shoots `samples` cosine rays from
  `sd->P` (`:25-100`, `svm_ao`), with `scene_intersect_local` (`:84`) when `only_local`, otherwise the whole-scene
  `scene_intersect`, and uses the integrator's random state (`path_state_rng_*` through `ConstIntegratorGenericState`).
- Bevel: `:1164-1168`: `samples = custom1`. Inputs `Radius`, `Normal`; output `Normal`. `svm_node_bevel`
  (`kernel/svm/bevel.h:297-`; `:208` `scene_intersect_local`, `LOCAL_MAX_HITS`) sends rays along the surface to find the
  bevelled normal of the object's own geometry.
- Both are compiled only when `KERNEL_FEATURE_NODE_RAYTRACE` (`collect.h:51` clears it today).

## Step 1: probe (the card's go/no-go)

Both need the ray state (`path_state`, an RNG) and a local, object-only intersection (`scene_intersect_local`) that the
Painterly BVH (`painterly_scene_intersect`, `bvh.h:28-`, Embree) does not offer today. The worker decides, with the quotes,
whether: (a) `painterly_scene_intersect` plus a "same object only" filter suffices (an Embree intersection filter on
`sd->object`'s instance id); (b) the SVM context has `ConstIntegratorGenericState` (`collect.h`'s state type; the
LIGHTPATH card gave the SVM a path state); (c) the random numbers for `samples` rays can be Cycles' sequence
(`path_state_rng_2D`) in `bounce = cycles` and a fixed hash in `bounce = smallpaint`. If a precondition fails, the card stops after
writing what is missing as a proposal; the nodes then keep the unknown-node fallback.

## Steps (when the probe passes)

1. Vendor `kernel/svm/ao.h`, `bevel.h`, cases `NODE_AMBIENT_OCCLUSION`, `NODE_BEVEL`, the two `node_define`s, ctors and `compile`s.
2. Painterly's `scene_intersect_local` in the kernel (`kernel/bvh/` shim) and `collect.h` clears nothing for
   `KERNEL_FEATURE_NODE_RAYTRACE`.
3. Rows with `samples`, `inside`, `only_local` getters (`custom2` bit masks `SHD_AO_INSIDE`, `SHD_AO_LOCAL`).

## Tests, goldens, mutations

- Export: rows; `inside` and `only_local` bits; `samples`.
- Doctests: AO of a flat plane is 1; on a corner of two quads at distance 0.1 against an analytic cosine-weighted value
  within the Monte-Carlo error of the vendored function run on the same random sequence (exact: same inputs, same
  outputs); Bevel of a flat plane returns the input normal.
- Goldens: `ao_corner` (a box on a plane, `only_local` off, `samples` 16). These are Monte-Carlo and need Cycles' RNG
  sequence to match: record the band units; a miss is a gap, not a red test.
- Mutations: swap `inside` and `only_local`; skip the `Distance` scale; return N from Bevel.
