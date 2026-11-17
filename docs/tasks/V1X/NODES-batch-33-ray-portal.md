# V1X-NODES batch 33: Ray Portal BSDF

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 4 hours; step 0 needs Opus and a SPEC step.

## Scope

`ShaderNodeBsdfRayPortal`, Cycles `RayPortalBsdfNode` (`ray_portal_bsdf`, `scene/shader_nodes.cpp:2957-2990`).

## What Cycles does

- `blender/shader.cpp:758-760`: no parameter. Inputs `Color`, `Position`, `Direction`; output `BSDF`.
- The closure carries a new ray origin and direction. `integrate_surface_ray_portal` (`kernel/integrator/shade_surface.h:158-`,
  `:196` `LABEL_TRANSMIT | LABEL_RAY_PORTAL`) restarts the ray from `Position` along `Direction`, multiplies the
  throughput by `Color`, and counts a portal bounce (`portal_bounce`, `:268`); Light Path's Portal Depth reads it.
- Painterly: `cycles_sampled.h:209` already switches on `CLOSURE_BSDF_RAY_PORTAL_ID` for eval, and the Light Path row says
  "Painterly has no portals" (Portal Depth is 0). No path code re-traces a portal.

## Step 0: a ruling and a SPEC step (Opus)

SPEC §6 has no portal bounce. **Proposed ruling**: a portal is a ray-restart event that is not a lobe: the bounce loop
treats a selected portal closure as a deterministic "transmission without scattering" to `(Position, Direction)`,
weight `Color`, counting `portal_bounce` toward `max_depth` as Cycles does (`path_state.h`), and Light Path's Portal Depth
reports it. In `bounce = smallpaint` mode the same, since a portal needs no stroke claim. Alternatively (cheaper, less
faithful) the node warns and is treated as Transparent; Opus picks one, and the worker implements only that.

## Steps (after the ruling)

1. Vendor the `RayPortalBsdfNode` `node_define`, ctor, `compile` and the closure's SVM case data; `collect.h` stores `Position` and
   `Direction` in the closure's params (probe `closure.h` for `bsdf_ray_portal_setup`).
2. Path code: `path.h` / `hit_material.h`, handled as the ruling says (the order hint of `NETWORK.md` for these files
   applies: land after `lightpath`, `glossy`, `transmission`).
3. Row: inputs `Color`, `Position`, `Direction`, output `BSDF`.

## Tests, goldens, mutations

- Export: the row; the closure exports.
- Core test: a portal on a plane re-emits the ray at `Position` (a ray continues from a second plane); Portal Depth is 1.
- Goldens: a two-plane scene where the front plane's portal sends rays to a sphere behind it (both modes); compare under
  the band, with the radiance under 0.9921875.
- Mutations: ignore `Direction`; skip the throughput multiply; do not count `portal_bounce`.
