# V1X-NODES batch 31: Raycast

Planned 2026-11-17 by Sonnet for a Haiku worker, from `NODES-inventory-2026-11-17.md` (which holds the status table and
"Common steps every card carries": preconditions, vendoring, rows, tests, goldens, mutations, acceptance; read it first).
Standing rules: `.tmp/haiku/burst-brief.md` and CLAUDE.md. Cycles paths are under `$MAIN/.cache/vendor/blender-v5.2.2/intern/cycles/`.
Base `6a1a221`. Estimate: 3 hours, about 220 lines.

## Scope

`ShaderNodeRaycast` (`RaycastNode`, `scene/shader_nodes.cpp:8206-8340`).

## Prerequisite

Card 30's `scene_intersect_local` and the ray-trace feature flag.

## What Cycles does

- `blender/shader.cpp:1186-1191`: `only_local = custom1`, and `raycast_add_output_attribute_sockets` (the node's
  Attribute outputs). Inputs `Position` (default: P), `Direction` (N), `Length` (1); outputs `Is Hit`, `Self Hit`,
  `Hit Distance`, `Hit Position`, `Hit Normal`, plus one output per attribute the user adds.
- `svm_node_raycast` (`kernel/svm/raycast.h:109-`) traces one ray with `scene_intersect_local` (`:72`) or `scene_intersect`
  (`:82`) and reads attributes at the hit (`NODE_ATTR`-like lookup in `:24-`).

## Steps

1. Preconditions; the Attribute outputs need `meshattr`'s named attributes and an attribute map entry at the hit
   object: do the five fixed outputs first, and warn "Raycast attribute outputs are not synced" for the rest.
2. Vendor `raycast.h`, `NODE_RAYCAST`, the `node_define` and `compile`.
3. Row: the three inputs and five fixed outputs; `only_local` getter; the per-attribute sockets are the
   same Blender sockets as the Attribute node's and out of scope here.

## Tests, goldens, mutations

- Export: row; `only_local`; a Raycast with attribute sockets warns once.
- Doctest: Is Hit, Self Hit, Hit Distance, Hit Position, Hit Normal on two scenes (a plane in front, a miss).
- Goldens: `raycast_hit_distance` (Hit Distance of a ray down onto a ground plane, through a ramp, `Length` 5): the
  result is a smooth function; Is Hit through a Mix. Compare under the band.
- Mutations: swap `only_local`; return `Is Hit` for `Self Hit`; skip the `Length` limit.
