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

## Probe result (2026-11-17, Haiku worker, base `f120c34`): stopped at step 1, no code

Numbers are grep counts and line citations at this base; nothing was built or rendered for this probe.

- **Preconditions.** `grep -c 'shader_nodes_cpp/[a-z_]*/AmbientOcclusion[".]' third_party/cycles/VENDORED.toml` is 0, and the
  same for `Bevel` is 0. `src/cycles/svm_nodes.toml` has no `NODE_AMBIENT_OCCLUSION` or `NODE_BEVEL` case.
- **(a) Object-local intersection: missing for both nodes.** `painterly_embree_intersect_closest`
  (`src/painterly/bvh/embree.cpp:498-544`) is closest-hit only (`rtcIntersect1`, `:544`) with one accept-all filter
  (`closest_hit_arguments`, `:488-493`, `painterly_accept_hit`). It has no object filter and no multi-hit query.
  Cycles' Bevel calls `scene_intersect_local(..., LOCAL_MAX_HITS)` (`kernel/bvh/bvh.h:292`, `kernel/types.h:42`, `LOCAL_MAX_HITS` 4),
  which collects up to four hits of one object. AO with `only_local` needs a one-object occlusion query; without it,
  `scene_intersect_shadow` maps to `painterly_scene_intersect(kg, ray, &isect, t_max)` (`src/painterly/kernel/bvh/bvh.h`),
  which is closest-hit and therefore usable as an occlusion test.
- **(b) Path state carries no RNG: fails for AO.** Cycles' AO reads `path_state_rng_load(state, &rng_state)`
  (`kernel/integrator/path_state.h:335-341`: `rng_pixel`, `rng_offset`, `sample`) before `path_branched_rng_2D`. Painterly's
  `PainterlyPathState` (`src/painterly/kernel/integrator/path_state.h:41-52`) has none of those fields, and the SVM gets only
  that state (`svm_eval.h`). Bevel does not need an RNG: it draws from `sd->lcg_state`, which Painterly sets to 0
  (`src/painterly/kernel/svm/shader_data.h:114`), so its hit selection is deterministic.
- **(c) Random sequence: fails for AO.** Without `rng_pixel`, `rng_offset` and `sample`, the AO samples cannot be Cycles'
  sequence in `bounce = cycles`. A fixed hash is possible only in `bounce = smallpaint`, which the card's Monte-Carlo
  doctest would then have to match by an analytic bound, not exactly.
- **Mask.** `painterly_svm_surface_feature_mask` excludes `KERNEL_FEATURE_NODE_RAYTRACE` on purpose
  (`src/painterly/kernel/svm/collect.h:40`), and the test support does the same
  (`src/test/cycles_svm_test_support.h:359`). Step 2 of this card changes that mask.

### Verdict

- **Bevel: blocked by one missing query.** It needs a multi-hit, one-object intersection of up to `LOCAL_MAX_HITS` hits
  (a new `painterly_embree_*` function with an object-id filter and a hit buffer), plus the mask change in step 2. Its RNG
  precondition holds.
- **AO: blocked by two missing pieces.** It needs the same one-object occlusion query (or a filter on the closest-hit
  query), and per-sample RNG state (`rng_pixel`, `rng_offset`, `sample`) in `PainterlyPathState`, fed from the camera
  sample index. The second is a kernel-state change, not a vendoring step, and the card cannot yet say which sample index
  the path reports.

### Proposal (for Opus; not a SPEC or CONTRACT change)

1. Add `painterly_embree_intersect_local(bvh, ray, tnear, tfar, object, max_hits, hits)` to `src/painterly/bvh/embree.h`,
   implemented with `rtcIntersect1` and a filter that accepts hits whose instance id maps to `object`
   (`embree.cpp:99-102` already has the `FILTER_IN_ARGUMENTS` pattern). Bevel's card then needs no more than this and the
   step-2 mask change.
2. Decide whether AO's sample index belongs in `PainterlyPathState` (a kernel-only field) or in the sampler's `seed`
   (`src/painterly/kernel/sample/sampler.h`). Until that is decided, AO stays on the unknown-node fallback, and the
   Raycast card (31) also waits on this decision.
3. Re-run this probe after item 1 lands; Bevel's card can then start at step 1 of this file.
