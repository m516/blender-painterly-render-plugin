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

## Results (2026-11-17, Haiku worker)

**Ruling applied (Opus).** Implemented as Cycles does: a deterministic restart at the closure's Position along its
Direction (zero Direction means -wi, `kernel/closure/bsdf_ray_portal.h:22-47`), throughput times Color, counted as a
transparent bounce against `transparent_max_depth`, not `max_depth`. No warning-only fallback.

**Where it landed.** `LOBE_RAY_PORTAL = 5` (`src/painterly/kernel/types.h`); the collector maps the portal closure to it
(`collect.h`, `painterly_svm_lobe_kind`); `path.h` restarts the ray in the switch and counts the vertex in
`transparent_depth` in bounce = cycles; `path_state.h` counts `portal_bounce`, which Light Path's Portal Depth reads.
A portal in last-bounce position ends the path, as Cycles drops the portal closure under PATH_RAY_TERMINATE.

**Deviation for Opus (needs a ruling).** In bounce = smallpaint there is no transparent budget (SPEC §6), so the
restart counts against `max_depth` there, as every vertex does. Otherwise two portals in a row never terminate. The
golden scene `ray_portal` therefore sets max_depth 2 (`render_golden.py`, SCENE_KNOB_OVERRIDES).

**Proposed SPEC amendment (§6, not applied; Opus owns `docs/spec.md`).**
- In "Termination and hits" (line 236-237): after "a ray portal", add: "A ray portal's restart (a Ray Portal BSDF) is a
  transparent vertex: it restarts the ray at the closure's Position along its Direction, multiplies the throughput by
  the closure's Color, and counts against transparent_max_depth (Cycles' integrate_surface_ray_portal, shade_surface.h:158).
  In bounce = smallpaint, where transparent_max_depth is unused, it counts against max_depth."
- Line 323: replace "Is Volume Scatter Ray and Ray Portal Depth are always 0" with "Is Volume Scatter Ray is always 0; Ray
  Portal Depth counts the portal restarts of the path."

**Verified (worktree, committed tree).**
- `make.sh build lint`: exit 0 (lint: ruff, ruff format, clang-format all clean).
- `make.sh vendor-check`: 190 files, 573 fragments match.
- `painterly_tests -tc "*portal*"`: 4 cases, 29 assertions, pass. `"*holdout*,*transparent*,*light*"`: 16702 assertions
  pass (the full doctest run is the coordinator's).
- `pytest tests/blender/test_sync_shader_batch_33.py tests/blender/test_sync_shader_node_table.py`: 9 passed.
- `make.sh extension reference-blend`: exit 0.
- `pytest tests/blender_it/test_golden_batch_33.py`: 2 passed (7.5 s and 2.5 s on the two runs; a direct measurement
  printed max |P - C| = 0.0 for both scenes under golden_rule.py, Cycles radiance max 0.373046875, 374 distinct values).

**Golden gaps.** None.

**Mutants (card step 7), each run once in the worktree by apply, build, doctest and restore (mutant file restored and
touched; the clean tree was rebuilt and the portal, holdout, transparent and light filters pass again):**

| mutant | where | result |
|---|---|---|
| M1 ignore Direction | `path.h`, drop `ray.d = portal_D` | fails 3 CHECKs in "the restart follows the Direction" (test_ray_portal.cpp:125-127) |
| M2 skip the throughput multiply | `path.h`, weight 1 for the restart | fails 2 CHECKs (test_ray_portal.cpp:125-126) |
| M3 do not count portal_bounce | `path_state.h`, drop `portal_bounce++` | fails 4 CHECKs (test_ray_portal.cpp:177-188) |
| M4 Portal Depth getter returns 0 | `path_state.h`, `integrator_state_portal_bounce` | fails 1 CHECK (test_ray_portal.cpp:180) |
| socket-name mutant (Python) | `node_table.py`, "Direction" becomes "Dir" | 3 failed in test_sync_shader_batch_33.py |

Not run: an enum mutant (the row has no enum) and a golden-level mutant (not on the card).
